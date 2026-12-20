"""Requirements and verification cases for the machines this repository emits.

A requirement here is not a comment: it is a trace property over a state machine, and
``check`` decides it by walking every path of that machine. The same text is emitted into
the SysML package as a ``requirement def`` with a ``doc`` body and a ``verification def``
whose objective names it, so a reviewer sees the claim in the model and the gate proves it.

The property shape is deliberately narrow. Protocol requirements are almost always of the
form "this never happens unless that happened first", and a narrow shape is a property a
reader can check by eye against the emitted ``doc`` text:

    whenever a state in ``trigger`` is visited, every state in ``prior`` has already been
    visited on the same path

Two examples from the refund protocol: money does not move unless a human approved it, and
nothing is proposed unless identity was verified.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from proto2sysml.sysml_text import INDENT, Machine


@dataclass(frozen=True)
class Obligation:
    """A trace property, and the SysML declarations that carry it into the model."""

    name: str
    text: str
    machine: str
    subject: str
    trigger: str
    prior: tuple[str, ...]

    def holds(self, path: tuple[str, ...]) -> bool:
        """True when no visit to ``trigger`` happens before ``prior`` is complete."""
        for index, state in enumerate(path):
            if state != self.trigger:
                continue
            visited = path[:index]
            if not all(state_name in visited for state_name in self.prior):
                return False
        return True

    def counterexample(self, path: tuple[str, ...]) -> str:
        return (
            f"{self.name}: {self.trigger!r} is reached without "
            f"{' and '.join(repr(name) for name in self.prior)}\n"
            f"    path: {' -> '.join(path)}"
        )


def paths(machine: Machine, limit: int = 4096) -> Iterator[tuple[str, ...]]:
    """Every simple path from the initial state to a place with nothing left to take.

    A state is not revisited on a path, which is what makes this terminate: a protocol
    machine that loops is explored as its loop-free unfoldings, and the properties here are
    safety properties, so a state repeated on a path adds nothing a shorter prefix did not
    already show.
    """
    outgoing: dict[str, list[str]] = {}
    for transition in machine.transitions:
        outgoing.setdefault(transition.source, []).append(transition.target)
    stack: list[tuple[str, ...]] = [(machine.initial,)]
    found = 0
    while stack:
        path = stack.pop()
        onward = [target for target in outgoing.get(path[-1], ()) if target not in path]
        if not onward:
            found += 1
            if found > limit:
                raise RuntimeError(f"{machine.name}: more than {limit} paths; raise the limit")
            yield path
            continue
        stack.extend(path + (target,) for target in onward)


def check(machines: list[Machine], obligations: tuple[Obligation, ...]) -> list[str]:
    """Every counterexample to every obligation, as printable problems."""
    by_name = {machine.name: machine for machine in machines}
    problems: list[str] = []
    for obligation in obligations:
        machine = by_name.get(obligation.machine)
        if machine is None:
            problems.append(f"{obligation.name}: no machine named {obligation.machine!r}")
            continue
        unknown = {obligation.trigger, *obligation.prior} - set(machine.states)
        if unknown:
            problems.append(f"{obligation.name}: unknown state(s) {sorted(unknown)}")
            continue
        for path in paths(machine):
            if not obligation.holds(path):
                problems.append(obligation.counterexample(path))
    return problems


def emit(obligations: tuple[Obligation, ...]) -> str:
    """The ``requirement def`` and ``verification def`` block for the package body."""
    lines: list[str] = []
    for obligation in obligations:
        lines.append(f"{INDENT}requirement def {obligation.name} {{")
        lines.append(f"{INDENT * 2}doc /* {obligation.text} */")
        lines.append(f"{INDENT}}}")
        lines.append("")
        lines.append(f"{INDENT}verification def {obligation.name}Verification {{")
        lines.append(f"{INDENT * 2}subject agent : {obligation.subject};")
        lines.append(f"{INDENT * 2}objective {{")
        lines.append(f"{INDENT * 3}verify {obligation.name};")
        lines.append(f"{INDENT * 2}}}")
        lines.append(f"{INDENT}}}")
        lines.append("")
    return "\n".join(lines).rstrip("\n")
