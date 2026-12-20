"""Drive an emitted state machine through a scenario, using sysmlpy's simulator.

A model that parses and analyses clean is still only a diagram. This script executes it:
the same `state def` that was generated from a protocol is run by ``sysmlpy.sim`` and the
states it visits are compared with the expected path. That is the claim worth making about
a systems-engineering model, namely that the behaviour survives the round trip from protocol
to model to execution.

Reads a JSON job from stdin:

    {"file": "...", "machine": "...", "actions": ["msg_quote", ".", "msg_done"],
     "expect": ["s0", "s1", "s2", "s3"]}

An action is either a trigger name, which is *sent* to the machine, or ``"."``, which takes a
run-to-completion step (what a SysML machine does after any transition with an effect). Both
kinds append the state that results, so the expected list is the path, starting with the
initial state.
"""

from __future__ import annotations

import json
import sys
from typing import Any


def run(job: dict[str, Any]) -> list[str]:
    import sysmlpy
    from sysmlpy.sim import StateSimulator

    with open(job["file"], encoding="utf-8") as handle:
        model = sysmlpy.loads(handle.read())
    sim = StateSimulator(model, focus=job["machine"], values=job.get("values"))
    visited = [sim.state.strip()]
    for action in job["actions"]:
        accepted = sim.step() if action == "." else sim.send(action)
        if not accepted:
            raise SystemExit(
                f"{action!r} was refused in state {sim.state.strip()!r}; visited so far {visited}"
            )
        visited.append(sim.state.strip())
    return visited


def main() -> int:
    job = json.load(sys.stdin)
    visited = run(job)
    expected = job["expect"]
    if visited != expected:
        print("FAILED")
        print(f"  visited  {visited}")
        print(f"  expected {expected}")
        return 1
    print(f"OK: {job['machine']} ran {' -> '.join(visited)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
