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

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from proto2sysml import concordat, sysml_text  # noqa: E402
from examples import refund, scribble_roles  # noqa: E402

OUT = HERE / "out"
SYSMLPY_PYTHON = Path.home() / "proj" / "sysmlpy" / ".venv" / "bin" / "python"


def machines_from_concordat() -> list[sysml_text.Machine]:
    protocol = concordat.from_class(refund.RefundAgent)
    problems = protocol.problems()
    if problems:
        raise SystemExit("Concordat protocol is not well formed:\n  " + "\n  ".join(problems))
    return [sysml_text.concordat_machine(protocol)]


def machines_from_scribble() -> list[sysml_text.Machine]:
    return [
        sysml_text.efsm_machine(efsm)
        for efsm in scribble_roles.all_efsms()
    ]


def spec_for(machine: sysml_text.Machine) -> dict:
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


def emit() -> dict:
    OUT.mkdir(exist_ok=True)
    jobs = []
    for stem, machines in (
        ("refund_agent", machines_from_concordat()),
        ("scribble_roles", machines_from_scribble()),
    ):
        path = OUT / f"{stem}.sysml"
        path.write_text(sysml_text.package(machines), encoding="utf-8")
        jobs.append({"file": str(path), "machines": [spec_for(m) for m in machines]})
        print(
            f"emitted {path.relative_to(HERE)}: {len(machines)} machine(s), "
            f"{sum(len(m.states) for m in machines)} states, "
            f"{sum(len(m.transitions) for m in machines)} transitions"
        )
    return {"models": jobs}


def validate(job: dict) -> int:
    if not SYSMLPY_PYTHON.exists():
        raise SystemExit(f"no sysmlpy interpreter at {SYSMLPY_PYTHON}")
    result = subprocess.run(
        [str(SYSMLPY_PYTHON), str(HERE / "proto2sysml" / "verify.py")],
        input=json.dumps(job),
        text=True,
        capture_output=True,
        cwd=str(HERE),
    )
    print(result.stdout.strip())
    if result.returncode != 0:
        if result.stderr.strip():
            print(result.stderr.strip(), file=sys.stderr)
        return result.returncode
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    job = {"models": []} if args.check_only else emit()
    if not job["models"]:
        raise SystemExit("nothing to check: run without --check-only first")
    return validate(job)


if __name__ == "__main__":
    sys.exit(main())
