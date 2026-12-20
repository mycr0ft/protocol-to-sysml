"""Emission tests: the mapping from protocol ideas to SysML v2 constructs."""

from __future__ import annotations

from proto2sysml import concordat, sysml_text
from proto2sysml.sysml_text import identifier


def test_reserved_words_are_prefixed() -> None:
    """`accept` is the trigger keyword of a transition, so it cannot be a declared name."""
    assert identifier("accept") == "msg_accept"
    assert identifier("state") == "msg_state"
    assert identifier("quote") == "quote"


def test_leading_digit_and_punctuation_are_made_safe() -> None:
    assert identifier("2phase").startswith("n_")
    assert identifier("a-b.c") == "a_b_c"


def test_concordat_machine_keeps_the_guard_on_a_decision() -> None:
    from examples.refund import RefundAgent

    machine = sysml_text.concordat_machine(concordat.from_class(RefundAgent))
    decisions = [t for t in machine.transitions if t.name.startswith("verify_identity")]
    assert len(decisions) == 2
    assert {t.guard for t in decisions} == {"true", "false"}
    assert {t.target for t in decisions} == {"verified", "denied"}
    assert machine.finals == {"refunded", "denied"}
    # The party and its protocol are separate declarations, so they cannot collide.
    assert machine.name == "RefundAgentProtocol"
    assert machine.owner == "RefundAgent"


def test_package_declares_every_trigger_and_effect() -> None:
    from examples.refund import RefundAgent

    machine = sysml_text.concordat_machine(concordat.from_class(RefundAgent))
    text = sysml_text.package([machine])
    assert text.startswith("package ProtocolModels {")
    for transition in machine.transitions:
        if transition.trigger:
            assert f"attribute def {transition.trigger};" in text
        if transition.effect:
            assert f"action def {transition.effect};" in text


def test_efsm_machine_marks_finals_and_renders_sends_as_effects() -> None:
    from examples.scribble_roles import efsms

    seller = efsms("Negotiation", __import__("pathlib").Path.home() / "proj" / "scribble-py" / "examples" / "negotiation.scr")
    machine = sysml_text.efsm_machine(seller[1])
    assert machine.name == "Negotiation__Seller"
    assert len(machine.finals) == 1
    effects = [t.effect for t in machine.transitions if t.effect]
    assert "send_quote_to_Buyer" in effects
    text = machine.emit()
    assert "accept msg_accept" in text
    assert "do action send_quote_to_Buyer" in text
