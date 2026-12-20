"""Checks on the Concordat-style protocol model."""

from __future__ import annotations

from typing import ClassVar

from proto2sysml import concordat


class BadUnreachable(concordat.Agent):
    final: ClassVar[set[str]] = {"done"}

    @concordat.tool(when="start", then="done")
    def go(self) -> None:
        raise NotImplementedError

    @concordat.tool(when="island", then="done")
    def stranded(self) -> None:
        raise NotImplementedError


class BadDeadEnd(concordat.Agent):
    final: ClassVar[set[str]] = {"done"}

    @concordat.tool(when="start", then="stuck")
    def go(self) -> None:
        raise NotImplementedError

    @concordat.tool(when="stuck", then="stuck")
    def loop(self) -> None:
        raise NotImplementedError


class Decides(concordat.Agent):
    final: ClassVar[set[str]] = {"yes", "no"}

    @concordat.tool(when="start", then={True: "yes", False: "no"})
    def check(self) -> bool:
        raise NotImplementedError


def test_refund_protocol_is_well_formed() -> None:
    from examples.refund import RefundAgent

    protocol = concordat.from_class(RefundAgent)
    assert protocol.problems() == []
    assert protocol.states() == (
        "start",
        "verified",
        "denied",
        "awaiting_approval",
        "refunded",
    )
    assert set(protocol.final) == {"refunded", "denied"}
    assert protocol.budgets == {"tokens": 50_000, "tool_calls": 10}


def test_unreachable_state_is_reported() -> None:
    protocol = concordat.from_class(BadUnreachable)
    assert protocol.unreachable() == ["island"]
    assert any("is unreachable" in problem for problem in protocol.problems())


def test_state_that_cannot_reach_a_final_state_is_reported() -> None:
    protocol = concordat.from_class(BadDeadEnd)
    # Both states are dead ends: stuck loops on itself and start can only reach stuck.
    assert protocol.dead_ends() == ["start", "stuck"]
    assert any("cannot reach a final state" in problem for problem in protocol.problems())


def test_mapping_valued_then_records_both_outcomes() -> None:
    protocol = concordat.from_class(Decides)
    (action,) = protocol.actions
    assert action.then == {True: "yes", False: "no"}
    assert protocol.targets("start") == ["yes", "no"]
    assert protocol.problems() == []
