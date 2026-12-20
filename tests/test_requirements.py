"""Requirements are trace properties, so the tests must show them both ways.

A checker that only ever returns "holds" is indistinguishable from one that returns nothing
at all. Each requirement below is therefore run against the refund machine, where it holds,
and against a machine with one transition rewired, where it must fail with a counterexample
that names the offending path.
"""

from __future__ import annotations

from examples import refund
from proto2sysml import requirements
from proto2sysml.requirements import Obligation
from proto2sysml.sysml_text import Machine, Transition

REFUND = Machine(
    name="RefundAgentProtocol",
    states=("start", "verified", "awaiting_approval", "refunded", "denied"),
    finals=frozenset({"refunded", "denied"}),
    transitions=(
        Transition("t_verify", "start", "verified", trigger="msg_verify_identity"),
        Transition("t_propose", "verified", "awaiting_approval", trigger="msg_propose_refund"),
        Transition("t_approve", "awaiting_approval", "refunded", trigger="msg_approve_refund"),
        Transition("t_reject", "awaiting_approval", "denied", trigger="msg_reject_refund"),
        Transition("t_fail", "start", "denied", trigger="msg_verify_identity", guard="failed"),
    ),
    initial="start",
    owner="RefundAgent",
)


def test_every_path_is_enumerated() -> None:
    assert set(requirements.paths(REFUND)) == {
        ("start", "verified", "awaiting_approval", "refunded"),
        ("start", "verified", "awaiting_approval", "denied"),
        ("start", "denied"),
    }


def test_paths_terminate_on_a_cycle() -> None:
    looping = Machine(
        name="Loop",
        states=("a", "b"),
        finals=frozenset(),
        transitions=(
            Transition("t_ab", "a", "b"),
            Transition("t_ba", "b", "a"),
        ),
        initial="a",
    )
    # Each path takes a state at most once, so the cycle contributes no infinite enumeration.
    assert list(requirements.paths(looping)) == [("a", "b")]


def test_the_refund_requirements_hold() -> None:
    assert requirements.check([REFUND], refund.obligations()) == []


def test_a_refund_proposed_before_identity_is_a_counterexample() -> None:
    # The identity check is bypassed: start goes straight to the approval gate.
    rewired = Machine(
        name="RefundAgentProtocol",
        states=REFUND.states,
        finals=REFUND.finals,
        transitions=tuple(
            Transition(t.name, "start", t.target, trigger=t.trigger, guard=t.guard)
            if t.name == "t_propose"
            else t
            for t in REFUND.transitions
        ),
        initial="start",
        owner="RefundAgent",
    )
    problems = requirements.check([rewired], refund.obligations())
    # Both ways out of the approval gate are counterexamples: approve and reject alike.
    assert len(problems) == 2
    for problem in problems:
        assert problem.startswith("NoRefundBeforeIdentity")
        assert "'awaiting_approval' is reached without 'verified'" in problem
        assert "path: start -> awaiting_approval ->" in problem


def test_a_refund_paid_without_approval_is_a_counterexample() -> None:
    # Money moves straight off the identity check, skipping the human.
    rewired = Machine(
        name="RefundAgentProtocol",
        states=REFUND.states,
        finals=REFUND.finals,
        transitions=tuple(
            Transition(t.name, "verified", t.target, trigger=t.trigger, guard=t.guard)
            if t.name == "t_approve"
            else t
            for t in REFUND.transitions
        ),
        initial="start",
        owner="RefundAgent",
    )
    problems = requirements.check([rewired], refund.obligations())
    assert len(problems) == 1
    assert problems[0].startswith("ApprovalBeforeRefund")
    assert "'refunded' is reached without 'awaiting_approval'" in problems[0]


def test_a_mistyped_state_is_reported_not_ignored() -> None:
    typo = (
        Obligation(
            name="Typo",
            text="never reached",
            machine="RefundAgentProtocol",
            subject="RefundAgent",
            trigger="refundd",
            prior=("verified",),
        ),
    )
    problems = requirements.check([REFUND], typo)
    assert problems == ["Typo: unknown state(s) ['refundd']"]


def test_a_mistyped_machine_is_reported_not_ignored() -> None:
    wrong = (
        Obligation(
            name="WrongMachine",
            text="never reached",
            machine="Other",
            subject="RefundAgent",
            trigger="refunded",
            prior=("awaiting_approval",),
        ),
    )
    assert requirements.check([REFUND], wrong) == ["WrongMachine: no machine named 'Other'"]


def test_emitted_declarations_carry_the_claim() -> None:
    text = requirements.emit(refund.obligations())
    assert "requirement def NoRefundBeforeIdentity {" in text
    assert "doc /* A refund is proposed only after identity has been verified. */" in text
    assert "verification def ApprovalBeforeRefundVerification {" in text
    assert "subject agent : RefundAgent;" in text
    assert "verify ApprovalBeforeRefund;" in text
    # Braces balance, which is what the emitter's own parse check relies on.
    assert text.count("{") == text.count("}")
