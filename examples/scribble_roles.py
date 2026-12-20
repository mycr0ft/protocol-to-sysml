"""EFSMs for every role of a Scribble protocol, to show what one global protocol becomes."""

from __future__ import annotations

from pathlib import Path

import scribble
from scribble.efsm import Efsm, from_module

EXAMPLES = Path.home() / "proj" / "scribble-py" / "examples"


def efsms(protocol: str, source: Path) -> list[Efsm]:
    module = scribble.parse_file(source)
    out: list[Efsm] = []
    for declared in module.protocols:
        if declared.name != protocol:
            continue
        for role in declared.header.role_names:
            out.append(from_module(module, protocol, role))
    return out


def all_efsms() -> list[Efsm]:
    """Two protocols with different shapes: a loop with a decision, and a delegation."""
    return efsms("Negotiation", EXAMPLES / "negotiation.scr") + efsms(
        "Broadcast", EXAMPLES / "multicast.scr"
    )
