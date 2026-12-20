"""Concordat-style agent protocols, as a finite state machine.

Concordat (Sikaroudi, 2026) describes an agent as an object whose interface is a protocol:
a finite state machine with an initial state, a set of final states, and, per state, the
actions that are legal and the states each may lead to. The runtime enforces it by offering
the model only the actions legal in the current state.

This module implements the smallest thing that lets such a protocol be *modelled* rather
than run: the same decorators, a builder that turns a decorated class into a machine, and
the three checks Concordat's design document names, so that a model which fails them is
rejected before it reaches SysML:

* no undefined states,
* no unreachable states,
* every state can still reach a final state (no dead ends).

A tool whose ``then`` is a mapping is a decision: it leads to a different state depending on
the tool's result. That is where a protocol stops being a plain FSM and becomes an EFSM, and
the mapping is preserved so the SysML emission can carry the guard.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, ClassVar

#: Attribute set on a decorated method to record the action it declares.
PROTOCOL_ACTION = "__protocol_action__"


@dataclass(frozen=True)
class Action:
    """One legal action of a state, and where it goes."""

    name: str
    when: str
    then: str | dict[Any, str]
    kind: str = "tool"
    signature: str = ""


@dataclass
class Protocol:
    """A protocol extracted from a decorated class."""

    name: str
    initial: str
    final: frozenset[str]
    actions: tuple[Action, ...] = ()
    budgets: dict[str, int] = field(default_factory=dict)

    # ---------------------------------------------------------------- queries

    def states(self) -> tuple[str, ...]:
        seen: list[str] = [self.initial]
        for action in self.actions:
            if action.when not in seen:
                seen.append(action.when)
            for target in _targets(action):
                if target not in seen:
                    seen.append(target)
        for state in sorted(self.final):
            if state not in seen:
                seen.append(state)
        return tuple(seen)

    def targets(self, state: str) -> list[str]:
        out: list[str] = []
        for action in self.actions:
            if action.when == state:
                out.extend(_targets(action))
        return out

    # ---------------------------------------------------------------- checks

    def undefined_states(self) -> list[str]:
        """Targets that are not a state the protocol ever occupies."""
        declared = set(self.states())
        bad: list[str] = []
        for action in self.actions:
            for target in _targets(action):
                if target not in declared:
                    bad.append(f"{action.name} leads to unknown state {target}")
        return bad

    def unreachable(self) -> list[str]:
        seen = {self.initial}
        frontier = [self.initial]
        while frontier:
            here = frontier.pop()
            for target in self.targets(here):
                if target not in seen:
                    seen.add(target)
                    frontier.append(target)
        return sorted(set(self.states()) - seen)

    def dead_ends(self) -> list[str]:
        """States from which no final state can be reached."""
        reverse: dict[str, set[str]] = {state: set() for state in self.states()}
        for state in self.states():
            for target in self.targets(state):
                reverse.setdefault(target, set()).add(state)
        can_finish = set(self.final)
        frontier = list(self.final)
        while frontier:
            here = frontier.pop()
            for predecessor in reverse.get(here, set()):
                if predecessor not in can_finish:
                    can_finish.add(predecessor)
                    frontier.append(predecessor)
        return sorted(set(self.states()) - can_finish)

    def problems(self) -> list[str]:
        out = self.undefined_states()
        out += [f"state {state} is unreachable" for state in self.unreachable()]
        out += [f"state {state} cannot reach a final state" for state in self.dead_ends()]
        return out


def _targets(action: Action) -> list[str]:
    if isinstance(action.then, dict):
        return list(dict.fromkeys(str(value) for value in action.then.values()))
    return [action.then]


class Agent:
    """Base class for a protocol declaration, mirroring Concordat's shape."""

    final: ClassVar[set[str]] = set()
    initial: ClassVar[str] = "start"

    def __init__(self, **budgets: int) -> None:
        self.budgets = budgets


def tool(
    when: str, then: str | dict[Any, str]
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def decorate(function: Callable[..., Any]) -> Callable[..., Any]:
        record = Action(
            name=function.__name__,
            when=when,
            then=then,
            kind="tool",
            signature=_signature(function),
        )
        setattr(function, PROTOCOL_ACTION, record)
        return function

    return decorate


def human(
    when: str, approve: str, reject: str
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def decorate(function: Callable[..., Any]) -> Callable[..., Any]:
        record = Action(
            name=function.__name__,
            when=when,
            then={True: approve, False: reject},
            kind="human",
            signature=_signature(function),
        )
        setattr(function, PROTOCOL_ACTION, record)
        return function

    return decorate


def _signature(function: Callable[..., Any]) -> str:
    names = [name for name in function.__code__.co_varnames[: function.__code__.co_argcount]]
    return ", ".join(name for name in names if name != "self")


def from_class(cls: type) -> Protocol:
    """Extract the protocol a decorated class declares, in declaration order."""
    actions: list[Action] = []
    for name, member in vars(cls).items():
        record = getattr(member, PROTOCOL_ACTION, None)
        if isinstance(record, Action):
            actions.append(record)
        if name.startswith("_"):
            continue
    budgets: dict[str, int] = {}
    budget_obj = getattr(cls, "budget", None)
    if budget_obj is not None:
        for key, value in vars(budget_obj).items():
            if not key.startswith("_") and isinstance(value, int):
                budgets[key] = value
    return Protocol(
        name=cls.__name__,
        initial=getattr(cls, "initial", "start"),
        final=frozenset(getattr(cls, "final", set())),
        actions=tuple(actions),
        budgets=budgets,
    )
