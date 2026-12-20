"""Emit SysML v2 models for both protocol sources, then validate them with sysmlpy.

Run with an interpreter that has ``scribble`` installed. The validation step needs a
different interpreter (the one with sysmlpy), so it is invoked as a subprocess:

    python gate.py                 # emit to ./out and validate
    python gate.py --check-only    # re-validate what is already in ./out
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from examples import refund, scribble_roles
from proto2sysml import concordat, requirements, sysml_text

OUT = HERE / "out"
SYSMLPY_PYTHON = Path.home() / "proj" / "sysmlpy" / ".venv" / "bin" / "python"
OBLIGATIONS = refund.obligations()


def machines_from_concordat() -> list[sysml_text.Machine]:
    protocol = concordat.from_class(refund.RefundAgent)
    problems = protocol.problems()
    if problems:
        raise SystemExit("Concordat protocol is not well formed:\n  " + "\n  ".join(problems))
    return [sysml_text.concordat_machine(protocol)]


def machines_from_scribble() -> list[sysml_text.Machine]:
    return [sysml_text.efsm_machine(efsm) for efsm in scribble_roles.all_efsms()]


def spec_for(machine: sysml_text.Machine) -> dict[str, Any]:
    return {
        "name": machine.name,
        "initial": machine.initial,
        "states": list(machine.states),
        "finals": sorted(machine.finals),
        "transitions": [
            {
                "name": t.name,
                "source": t.source,
                "target": t.target,
                "trigger": t.trigger,
                "effect": t.effect,
                "guard": t.guard,
            }
            for t in machine.transitions
        ],
    }


def plan(write: bool) -> dict[str, Any]:
    """The emitter's intent for each model, optionally writing the SysML text to ./out.

    ``write=False`` re-derives the same intent without touching the files, which is what
    makes ``--check-only`` a check of the emitted artifacts against their source rather than
    a re-run that would hide a hand edit.
    """
    if write:
        OUT.mkdir(exist_ok=True)
    jobs = []
    for stem, machines in (
        ("refund_agent", machines_from_concordat()),
        ("scribble_roles", machines_from_scribble()),
    ):
        path = OUT / f"{stem}.sysml"
        # Only the Concordat model carries requirements today: they are properties of that
        # protocol, not of a projection of a Scribble role.
        obligations = OBLIGATIONS if stem == "refund_agent" else ()
        if write:
            preface = requirements.emit(obligations) if obligations else ""
            path.write_text(sysml_text.package(machines, preface=preface), encoding="utf-8")
        job = {
            "file": str(path),
            "machines": [spec_for(m) for m in machines],
            "requirements": [
                {"name": o.name, "subject": o.subject, "doc": o.text} for o in obligations
            ],
        }
        jobs.append(job)
        if write:
            print(
                f"emitted {path.relative_to(HERE)}: {len(machines)} machine(s), "
                f"{sum(len(m.states) for m in machines)} states, "
                f"{sum(len(m.transitions) for m in machines)} transitions, "
                f"{len(obligations)} requirement(s)"
            )
    return {"models": jobs}


def check_requirements() -> int:
    """Decide each obligation over every path of its machine, before sysmlpy sees the text."""
    machines = machines_from_concordat()
    problems = requirements.check(machines, OBLIGATIONS)
    machine = machines[0]
    print(
        f"requirements: {len(OBLIGATIONS)} checked over "
        f"{sum(1 for _ in requirements.paths(machine))} path(s) of {machine.name}"
    )
    for problem in problems:
        print(f"  VIOLATED {problem}", file=sys.stderr)
    return 1 if problems else 0


def validate(job: dict[str, Any]) -> int:
    if not SYSMLPY_PYTHON.exists():
        raise SystemExit(f"no sysmlpy interpreter at {SYSMLPY_PYTHON}")
    result = subprocess.run(
        [str(SYSMLPY_PYTHON), str(HERE / "proto2sysml" / "verify.py")],
        input=json.dumps(job),
        text=True,
        capture_output=True,
        cwd=str(HERE),
        check=False,
    )
    print(result.stdout.strip())
    if result.returncode != 0:
        if result.stderr.strip():
            print(result.stderr.strip(), file=sys.stderr)
        return result.returncode
    return 0


SCENARIOS: list[dict[str, Any]] = [
    {
        "file": str(OUT / "refund_agent.sysml"),
        "machine": "RefundAgentProtocol",
        "actions": ["msg_verify_identity", "msg_propose_refund", "msg_approve_refund"],
        "expect": ["start", "verified", "awaiting_approval", "refunded"],
    },
    {
        # The buyer accepts the first quote: the decision is a guard, so it is selected by
        # setting the boolean rather than by hoping the simulator picks this branch.
        "file": str(OUT / "scribble_roles.sysml"),
        "machine": "Negotiation__Buyer",
        "actions": ["msg_quote", "msg_done"],
        "values": {"accept_chosen": True},
        "expect": ["s_buyer_Round", "s_buyer_5", "s_buyer_8"],
    },
]


def simulate(scenario: dict[str, Any]) -> int:
    """Run the same machine in sysmlpy's simulator, one trigger at a time."""
    result = subprocess.run(
        [str(SYSMLPY_PYTHON), str(HERE / "proto2sysml" / "simulate.py")],
        input=json.dumps(scenario),
        text=True,
        capture_output=True,
        cwd=str(HERE),
        check=False,
    )
    print(result.stdout.strip())
    if result.returncode != 0 and result.stderr.strip():
        print(result.stderr.strip(), file=sys.stderr)
    return result.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    status = check_requirements()
    if status != 0:
        return status
    job = plan(write=not args.check_only)
    status = validate(job)
    if status != 0:
        return status
    for scenario in SCENARIOS:
        status = simulate(scenario)
        if status != 0:
            return status
    return 0


if __name__ == "__main__":
    sys.exit(main())
