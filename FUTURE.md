# Future work

Open items from the first round of "protocols as SysML v2 state machines", ordered by what
unblocks the most. Each item says what to build, why it is worth it, where it goes, and how
to know it is done. Everything below is unbuilt unless it says otherwise.

## Where things stand

Two repositories, one pipeline:

```
Scribble source  ->  scribble-py            ->  EFSM  ->  protocol-to-sysml  ->  SysML v2 text  ->  sysmlpy
                      parse, check, project             emit + gate                              parse, analyse, simulate
```

- `~/proj/scribble-py` (`mycr0ft/scribble-py`, MPL-2.0, version 0.1.0): parser, checks,
  projection, `scribble.efsm`, docs site at <https://mycr0ft.github.io/scribble-py/>.
  Gate: 105 tests, `ruff check`, `ruff format --check`, `mypy` strict, `mkdocs build --strict`.
- `~/proj/protocol-to-sysml` (`mycr0ft/protocol-to-sysml`, MPL-2.0, 0.1.0): Concordat-style
  protocol model, SysML v2 emitters, and `gate.py`, which emits, validates against the
  source machines, runs `sysmlpy.analyze` and `sysmlpy.sim`, and checks dump idempotence.
  11 tests, `ruff` and `mypy` strict clean locally; there is no CI yet.
- The gate needs two interpreters on purpose:
  `~/proj/scribble-py/.venv/bin/python gate.py` (emitter, imports `scribble`) and
  `~/proj/sysmlpy/.venv/bin/python` (validator, imports `sysmlpy`).
- Current gate output: 2 models, 7 machines, 35 states, 35 transitions, semantic analysis
  clean, dumps idempotent, plus two simulated scenarios (refund agent and negotiation buyer).

## 1. `StateSimulator.step()` fires trigger transitions — **FIXED in sysmlpy 0.106.18**

**Defect, in `~/proj/sysmlpy`.** A run-to-completion step should fire only completion
transitions, but a step taken in a state that is waiting for a message fires the message
transition as though the message had arrived, then cascades.

```sysml
package P {
    attribute def msg_x;
    state def M {
        entry; then waiting;
        state waiting;
        state done;
        transition t first waiting accept msg_x then done;
    }
}
```

```python
sim = StateSimulator(sysmlpy.loads(open("step.sysml").read()), focus="M")
sim.step()          # True
sim.state           # 'done'
```

`sim.log` names it: `'waiting' --msg_x[None]--> 'done'`. It matters beyond aesthetics: a
protocol model that silently invents message arrivals will "verify" behaviour that never
happened, and the bridge currently avoids `step()` except where a completion is expected.

Done when: `step()` refuses to fire a transition with a trigger, a regression test pins the
reproducer above (and the legit cases, since completion cascades must still work), and the
full sysmlpy gate is green. Check whether `send()` has the mirror-image bug (firing a
completion transition when no trigger matches) before writing the test.

**How it was fixed (sysmlpy 0.106.18, PR mycr0ft/sysmlpy#116).** A step now offers only
locally generated events: completion transitions first, then time triggers (`accept after
30 [s]`, `accept at t > 5`) — the clock produces those, the caller does not. A signal
trigger never fires on a step, guard or no guard; `send()` stays the only path, and a refused
step logs the trigger and points at `send()` (`'msg_x' is a signal trigger from 'waiting';
deliver it with send()`). `send()` had no mirror-image bug: it matches by trigger name and
already refuses completion transitions, so it only gained a pinning test. Time triggers were
mis-extracted besides, surfacing as a signal named `s` (the unit name) instead of
`after 30[s]`; that is fixed in the same change.

The reproducer above now gives `step() -> False`, `state == 'waiting'`, then
`send("msg_x") -> True` and `'done'`. The bridge's `gate.py` still runs both scenarios
(`RefundAgentProtocol` and `Negotiation__Buyer`) to their expected end states.

## 2. Payload types on EFSM edges

**In `~/proj/scribble-py`, `src/scribble/efsm.py`.** `EfsmTransition` carries a label but not
the message's payload, so a code generator cannot produce a typed send. The information is
already there: `ast.Message` holds a `SigLit` with `PayElem`s, and `ast.DataDecl` gives the
types.

Decide first how a typed message is *named* on an edge (this is the open question, not the
plumbing): `req` is not unique when two signatures share an operator with different
payloads. A workable answer is `label` plus an optional `payload: tuple[tuple[str, str], ...]`
of `(element, type)` pairs, rendered as `req : (Int, String)` in DOT and as
`attribute def req; attribute req_0 : Int;` in SysML.

Done when: the Buyer machine's `quote` edge carries the same payload as the global protocol
after projection, tested; `to_dot` shows it; the docs page's "Limits" list drops the caveat.

## 3. Inline `do` calls

**In `~/proj/scribble-py` and the bridge.** A `do` is currently one opaque edge labelled with
the callee's name, so a delegated login shows as `call Login` and nothing else. Inlining
means composing the callee's machine into the caller's at that point, with role renaming:
product construction over `(caller state, callee state)`, callee accepting states continuing
into the caller's successor.

Why: delegation is the one place where a per-role machine is not self-contained, and a
monitor cannot check a call it cannot see into.

Done when: `Delegating__Server` expands to include `Login`'s client-side steps inlined with
the role substitution, recursion in the callee is either handled or rejected with a
diagnostic, and the state count is asserted rather than eyeballed.

## 4. Requirements and verification cases in the model

**In `~/proj/protocol-to-sysml`.** This is the half of "an actual systems engineering
framework" that the current work does not touch. The behaviour model exists; the
engineering frame around it does not.

```sysml
requirement def NoRefundBeforeIdentity {
    doc /* A refund is proposed only after identity is verified. */
}
verification def ProtocolTrace {
    subject agent : RefundAgent;
    objective {
        verify requirement NoRefundBeforeIdentity;
    }
}
```

That exact snippet parses and analyses with zero errors under sysmlpy 0.106.16, so the
construct exists and the work is what goes inside it. The useful version is stronger than a
`satisfy` link: a verification case whose objective is a *trace property* over the machine,
discharged by the simulator walk the gate already runs (every visited state after
`propose_refund` was entered from `verified`). That makes the model's claims checkable
instead of decorative.

Done when: two requirements are declared on the refund protocol, a trace check for each is
executed by `gate.py`, and `sysmlpy.analyze` stays at zero errors. Confirm along the way
which requirement/verification constructs sysmlpy actually resolves, and record anything it
drops.

## 5. Item flows for message payloads

**In `~/proj/protocol-to-sysml`.** Payloads are `attribute def`s today, which says nothing
about where a value goes. With typed payloads (item 2) they can be `item def`s carried on
`flow`s or as parameters of the send action, so a reviewer can see the data, not just the
order.

Done when: an `item def` per payload type is emitted, the send action takes it, and the gate
compares item names as well as transition fields. Watch for name merging: two payloads with
one name in one package merge silently, so disambiguate at emit time.

## 6. Choice determinism as a constraint in the model

**In `~/proj/protocol-to-sysml`.** `scribble.efsm` reports nondeterministic states, but the
emitted SysML says nothing about the property. A `constraint def` plus an `assert` (or the
sysmlpy equivalent that actually resolves) would carry the claim into the model, where a
reviewer meets it.

Done when: a nondeterministic machine is rejected by the model-level check, not only by the
emitter, and the check is tested both ways.

## 7. Expose `effect` and `doc` in sysmlpy's public model

**Upstream gap, in `~/proj/sysmlpy`.** `Transition.effect` is always `None` and `State.doc`
is always `None`, although parsing and `dump()` both preserve them; the bridge's verifier
therefore reads those two fields out of the re-emitted text. Fixing the public model removes
that workaround and is the kind of defect the repo's own layer walk is designed for
(`references/parser-and-emitter.md`: `__init__`, `dump()`, `get_definition()`).

Done when: `effect` and `doc` read back from the model, the text fallback in
`proto2sysml/verify.py` is deleted, and dump → parse → dump still holds.

## 8. CI for the bridge

**In `~/proj/protocol-to-sysml`.** There is no workflow. The awkward part is real: the gate
needs `scribble-py` and `sysmlpy` in two interpreters.

Done when a workflow runs, on push: a venv with `scribble-py` from PyPI or from git, a
second venv with `sysmlpy` (pinned git ref), `pytest`, `ruff`, `mypy`, then `gate.py`. Keep
the two-interpreter shape; do not "simplify" it into one environment and lose the property
that the validator does not import the emitter.

## 9. Diagrams from the same machines

**In `~/proj/scribble-py`.** `Efsm.to_dot()` exists; nothing renders it in the docs. Wiring
it through diagramboxes would put a picture of the machine next to the rule that built it,
and would test the claim in the docs page against a real render.

Done when: the Negotiation page shows both roles' machines, generated at build time, and
the docs build stays `--strict` clean.

## 10. Concordat fidelity: handoffs and child budgets

**In `~/proj/protocol-to-sysml`.** The model covers states, actions and budgets, not
handoffs: Concordat's `Session.split()` carves a child budget out of the parent and runs a
child protocol on another agent. That is structurally the same shape as a `do` call (item 3)
plus a budget attribute, so it should be modelled as one, with the linearity of the budget
(budget spent twice) stated as a constraint.

Done when: the refund protocol gains a handoff variant whose child session is a second
machine, the emitted model links the two, and the trace check covers the parent waiting
state.

## 11. Release 0.2.0 of scribble-py, and PyPI

**In `~/proj/scribble-py`.** The EFSM and `py.typed` are on `main` but not released; the
last tag and GitHub release are `v0.1.0`. A minor bump is right: new public module, no
removals. PyPI still has no trusted publisher configured.

One packaging question to settle first: the distribution name `scribble-py` is free
(checked 2026-12-20), but the *import* name `scribble` is taken on PyPI by an unrelated
package, `scribble` 1.0.1 (mikemalinowski, published 2026-12-06, persistent dictionary
storage). Installing both into one environment collides on `import scribble`. Either accept
it and document the conflict, or rename the module on a major bump; do not leave it
undecided until a user hits it.

Done when: version stamps (pyproject, `__init__`, docs), CHANGELOG entry, annotated tag,
wheel verified by reading `License:` and `Version:` out of `METADATA`, and either a PyPI
publish verified with `curl https://pypi.org/pypi/scribble-py/0.2.0/json` or a note saying
plainly that the publisher was never configured.

## Deliberately not on this list

- Code generation from the EFSM. It is a large piece of its own and nothing in the SysML
  work needs it yet.
- A general SysML-to-protocol direction. Round-tripping a hand-drawn state machine back into
  Scribble is attractive and has no consumer; the checker's value is upstream of the model.
- Replacing the two-interpreter gate with a monorepo. The separation is the check.
