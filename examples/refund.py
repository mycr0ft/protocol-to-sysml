"""The refund protocol from Concordat's design document, as a decorated class.

Transcribed from the ``RefundAgent`` example in ``docs/design.md`` of the Concordat
repository (v0.1): identity is verified before anything else, a refund is proposed only
after verification, a human approves or rejects it, and the two final states are
``refunded`` and ``denied``. The tool bodies are stubs: this repository models protocols,
it does not run agents.
"""

from __future__ import annotations

from typing import ClassVar

from proto2sysml.concordat import Agent, human, tool


class Budget:
    tokens = 50_000
    tool_calls = 10


class RefundAgent(Agent):
    final: ClassVar[set[str]] = {"refunded", "denied"}
    budget = Budget

    @tool(when="start", then={True: "verified", False: "denied"})
    def verify_identity(self, user_id: str) -> bool:
        raise NotImplementedError

    @tool(when="verified", then="awaiting_approval")
    def propose_refund(self, amount: float) -> str:
        raise NotImplementedError

    @human(when="awaiting_approval", approve="refunded", reject="denied")
    def approve_refund(self, proposal: str) -> str:
        raise NotImplementedError
