"""Validate emitted SysML v2 against the machines it came from.

This script runs under the interpreter that has sysmlpy installed, which is why it does not
import the emitter: the point is to read the text the way an outside consumer would.

It reads a JSON job from stdin:

    {"models": [{"file": "...", "machines": [{"name": ..., "states": [...],
                 "finals": [...], "transitions": [{"name","source","target",
                 "trigger","effect","guard"}]}],
                 "requirements": [{"name", "subject", "doc"}]}]}

and checks, per machine, that the model says what the emitter meant: the state set, the
final states, and every transition's source, target, trigger, guard and effect.

Two of those come from sysmlpy's public model, which is the natural way to read a state
machine: `state def` children are the states, and `transitions` carries name, source,
target, trigger and guard. Two do not: the public `Transition` does not expose `effect` and
`State` does not expose `doc`, although both survive parsing and re-emission. So the check
reads those from the re-emitted text, which is the artifact a consumer would get, and the
idempotence check below is what makes the text trustworthy.

Requirements are checked twice. `Model.requirements` returns the `requirement def` nodes
with their `doc` text, so a requirement's name and statement are read from the model, and
`Model.verifications` exposes the case whose `verified_requirements` binds the link — for the
`verify X;` spelling this bridge emits. (sysmlpy 0.106.24: the `verify requirement X;`
spelling still leaves `verified_requirements` empty upstream, issue #124, so the emitter
writes `verify X;`. The re-emitted text is still matched as a second check, and the
idempotence check below is what makes the text trustworthy.)

Exit status is 1 with a printed diff if anything disagrees. Parsing the file is not enough
on its own: sysmlpy is lenient about semantics, and two declarations with the same name in
one package are ambiguous.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

TRANSITION = re.compile(
    r"transition\s+(?P<name>\w+)(?P<body>.*?)then\s+(?P<target>\w+)\s*;",
    re.DOTALL,
)
FIRST = re.compile(r"first\s+(?P<source>[\w.]+)")
ACCEPT = re.compile(r"accept\s+(?P<trigger>\w+)")
GUARD = re.compile(r"if\s+(?P<guard>\w+)")
EFFECT = re.compile(r"do\s+action\s+(?P<effect>\w+)")
FINAL = re.compile(r"state\s+(?P<name>\w+)\s*\{\s*doc\s*/\*\s*final\s*\*/\s*\}")


def machine_block(text: str, name: str) -> str:
    """The text of one ``state def`` body, by brace matching on the re-emitted dump."""
    match = re.search(rf"state\s+def\s+{re.escape(name)}\s*\{{", text)
    if not match:
        raise LookupError(f"no state def named {name} in the re-emitted text")
    depth = 0
    for index in range(match.end() - 1, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[match.end() : index]
    raise LookupError(f"unbalanced braces in state def {name}")


def scan(block: str) -> tuple[set[str], set[str], dict[str, dict[str, str]]]:
    states = {
        match.group("name")
        for match in re.finditer(r"^\s*state\s+(?P<name>\w+)", block, re.MULTILINE)
    }
    finals = {match.group("name") for match in FINAL.finditer(block)}
    transitions: dict[str, dict[str, str]] = {}
    for match in TRANSITION.finditer(block):
        body = match.group("body")
        transitions[match.group("name")] = {
            "name": match.group("name"),
            "source": _field(FIRST, body, "source"),
            "target": match.group("target"),
            "trigger": _field(ACCEPT, body, "trigger"),
            "guard": _field(GUARD, body, "guard"),
            "effect": _field(EFFECT, body, "effect"),
        }
    return states, finals, transitions


def _field(pattern: re.Pattern[str], body: str, group: str) -> str:
    match = pattern.search(body)
    return match.group(group) if match else ""


def requirements_in(model: Any) -> dict[str, Any]:
    """Every ``requirement def`` in the model, by name, read through the public model."""
    found: dict[str, Any] = {}
    for package in model.packages:
        for requirement in package.find_all(type="requirement"):
            found[requirement.name] = requirement
    return found


def check_requirements(model_spec: dict[str, Any], model: Any, text: str) -> list[str]:
    """Each declared requirement exists with its statement, and a case verifies it."""
    problems: list[str] = []
    declared = {spec["name"]: spec for spec in model_spec.get("requirements", [])}
    if not declared:
        return problems
    found = requirements_in(model)
    for name, spec in declared.items():
        requirement = found.get(name)
        if requirement is None:
            problems.append(
                f"{model_spec['file']}: requirement {name} is not in the model "
                f"(found {sorted(found)})"
            )
            continue
        if requirement.doc != spec["doc"]:
            problems.append(
                f"{model_spec['file']}: {name} statement is {requirement.doc!r}, "
                f"expected {spec['doc']!r}"
            )
        case_name = f"{name}Verification"
        case = next((v for v in model.verifications if v.name == case_name), None)
        if case is None:
            problems.append(f"{model_spec['file']}: no verification case {case_name}")
        elif name not in case.verified_requirements:
            problems.append(
                f"{model_spec['file']}: {case_name}.verified_requirements is "
                f"{case.verified_requirements}, expected to contain {name!r}"
            )
        try:
            block = declaration_block(text, "verification", case_name)
        except LookupError as error:
            problems.append(f"{model_spec['file']}: {error}")
            continue
        if not re.search(rf"verify\s+{re.escape(name)}\s*;", block):
            problems.append(f"{model_spec['file']}: {case_name} does not verify requirement {name}")
        if not re.search(rf"subject\s+agent\s*:\s*{re.escape(spec['subject'])}\s*;", block):
            problems.append(
                f"{model_spec['file']}: {case} does not take a subject of type {spec['subject']}"
            )
    return problems


def declaration_block(text: str, keyword: str, name: str) -> str:
    """The body of one ``<keyword> def <name> { ... }``, by brace matching."""
    match = re.search(rf"{keyword}\s+def\s+{re.escape(name)}\s*\{{", text)
    if not match:
        raise LookupError(f"no {keyword} def named {name} in the re-emitted text")
    depth = 0
    for index in range(match.end() - 1, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[match.end() : index]
    raise LookupError(f"unbalanced braces in {keyword} def {name}")


def check(job: dict[str, Any]) -> list[str]:
    import sysmlpy

    problems: list[str] = []
    for model_spec in job["models"]:
        with open(model_spec["file"], encoding="utf-8") as handle:
            source = handle.read()
        model = sysmlpy.loads(source)
        if model.messages:
            problems.extend(f"{model_spec['file']}: {message}" for message in model.messages)
        analysis = sysmlpy.analyze(model, style_checks=False)
        problems.extend(
            f"{model_spec['file']}: {getattr(error, 'code', '')}: {getattr(error, 'message', error)}"
            for error in analysis.errors
        )
        text = model.dump()
        if sysmlpy.loads(text).dump() != text:
            problems.append(f"{model_spec['file']}: dump -> parse -> dump is not idempotent")
        problems.extend(check_requirements(model_spec, model, text))
        for spec in model_spec["machines"]:
            try:
                block = machine_block(text, spec["name"])
            except LookupError as error:
                problems.append(f"{model_spec['file']}: {error}")
                continue
            states, finals, transitions = scan(block)
            entry = re.search(r"entry\s*;\s*then\s+(\w+)\s*;", block)
            if entry is None or entry.group(1) != spec["initial"]:
                problems.append(
                    f"{spec['name']}: initial state is "
                    f"{entry.group(1) if entry else 'not declared'}, expected {spec['initial']!r}"
                )
            expected_states = set(spec["states"])
            if states != expected_states:
                problems.append(
                    f"{spec['name']}: states differ, model has {sorted(states)}, "
                    f"expected {sorted(expected_states)}"
                )
            expected_finals = set(spec["finals"])
            if finals != expected_finals:
                problems.append(
                    f"{spec['name']}: finals differ, model has {sorted(finals)}, "
                    f"expected {sorted(expected_finals)}"
                )
            expected = {t["name"]: t for t in spec["transitions"]}
            if set(transitions) != set(expected):
                missing = sorted(set(expected) - set(transitions))
                extra = sorted(set(transitions) - set(expected))
                problems.append(
                    f"{spec['name']}: transitions differ, missing {missing}, extra {extra}"
                )
            for name in sorted(set(transitions) & set(expected)):
                for key in ("source", "target", "trigger", "guard", "effect"):
                    if transitions[name][key] != expected[name][key]:
                        problems.append(
                            f"{spec['name']}/{name}: {key} is "
                            f"{transitions[name][key]!r}, expected {expected[name][key]!r}"
                        )
    return problems


def main() -> int:
    job = json.load(sys.stdin)
    problems = check(job)
    if problems:
        print("FAILED")
        for problem in problems:
            print("  " + problem)
        return 1
    machines = sum(len(m["machines"]) for m in job["models"])
    states = sum(len(m["states"]) for model in job["models"] for m in model["machines"])
    transitions = sum(len(m["transitions"]) for model in job["models"] for m in model["machines"])
    required = sum(len(model.get("requirements", [])) for model in job["models"])
    print(
        f"OK: {len(job['models'])} models, {machines} machines, {states} states, "
        f"{transitions} transitions, {required} requirements verified in the model, "
        f"initial states and all fields equal, semantic analysis clean, dumps idempotent"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
