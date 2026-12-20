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
  protocol model, SysML v2 emitters, and `gate.py`, which decides the protocol's requirements
  over every path, emits, validates against the source machines, runs `sysmlpy.analyze` and
  `sysmlpy.sim`, and checks dump idempotence. 19 tests, `ruff` and `mypy` strict clean
  locally; there is no CI yet.
- The gate needs two interpreters on purpose:
  `~/proj/scribble-py/.venv/bin/python gate.py` (emitter, imports `scribble`) and
  `~/proj/sysmlpy/.venv/bin/python` (validator, imports `sysmlpy`).
- Current gate output: 2 requirements decided over 3 paths, 2 models, 7 machines, 35 states,
  35 transitions, 2 requirements verified in the model, semantic analysis clean, dumps
  idempotent, plus two simulated scenarios (refund agent and negotiation buyer).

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
sim.step()  # True
sim.state  # 'done'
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

## 4. Requirements and verification cases in the model — **BUILT, two things left open**

**In `~/proj/protocol-to-sysml`.** This was the half of "an actual systems engineering
framework" that the first round did not touch: the behaviour model existed, the engineering
frame around it did not.

**How it was built.** `proto2sysml/requirements.py` holds one property shape — *whenever a
state in `trigger` is visited, every state in `prior` was already visited on the same path* —
and decides it by enumerating every simple path from the initial state. `examples/refund.py`
declares two `Obligation`s, `NoRefundBeforeIdentity` and `ApprovalBeforeRefund`, one per
Concordat claim. `gate.py` decides them before emitting anything, then emits each as a
`requirement def` whose `doc` carries the statement plus a `verification def` whose
`subject agent : RefundAgent;` and `objective { verify …; }` name it. The emitted
preface sits after the shared declarations and before the machines, so the claims are met
before the behaviour they constrain. `proto2sysml/verify.py` re-reads the requirement names
and statements off the parsed model (`Model.requirements`) and the verification link through
`Model.verifications` / `VerificationCase.verified_requirements`, matching the re-emitted
text a second time.

One fact discovered on the way, upstream (item 7): sysmlpy 0.106.21 fixed
`Model.requirements` / `Model.verifications` / `verified_requirements` (#125, #123, #124)
and `Transition.effect` / `doc` binding (#121, #122), so the verifier reads both halves
straight off the model and only cross-checks the re-emitted text.

```
$ ~/proj/scribble-py/.venv/bin/python gate.py
requirements: 2 checked over 3 path(s) of RefundAgentProtocol
emitted out/refund_agent.sysml: 1 machine(s), 5 states, 5 transitions, 2 requirement(s)
...
OK: 2 models, 7 machines, 35 states, 35 transitions, 2 requirements verified in the model, ...
```

Still open here:

- **The simulator does not discharge the requirement.** The claim is decided by path
  enumeration, not by the simulated walk, so a requirement can be "verified" by the gate and
  never exercised by the single scenario that runs. Extending `check` to accept a scenario
  and to state "this trace satisfies these requirements" would join the two.
- **Only one property shape.** Liveness ("every path eventually refunds"), reachability
  ("`denied` is reachable"), and data properties ("the refunded amount equals the approved
  amount") need a richer language; see the README's "What this does not do".
- **Requirements are hand-written.** They live in `examples/refund.py`, not in the protocol.
  Once payload types (item 2) exist, some of them could be derived from the Scribble source
  plus a short annotation.

Done when: the remaining three bullets are closed, and `sysmlpy.analyze` stays at zero errors
(it does — 4 `UNRESOLVED_TRIGGER_PAYLOAD` warnings in scratch probes came from hand-written
probes that never defined their messages; the emitted package defines every `attribute def
msg_*` it accepts).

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

## 7. Expose `effect`, `doc`, and requirement links in sysmlpy's public model — **FIXED in sysmlpy 0.106.21, shipped 2026-12-20**

**Upstream gap, in `~/proj/sysmlpy`.** Three fields were parsed and dumped but never bound
into the object model, so anything downstream had to scrape text. Measured against
**0.106.20** on 2026-12-20 (probe fixtures), re-measured against **0.106.21**
with `/tmp/probe_item7.py`:

- **`Transition.effect`** now binds: `t1` reads back `effect == 'act_go'`. FIXED (#121).
- **`doc`** now binds for `state def`, `state` usage and `action def`: the probe reads
  `M.doc == 'state doc'`, `act_go.doc == 'action doc'`. FIXED (#122).
- **`Model.requirements` and `Model.verifications`** now bind on a loaded model
  (`['R1']` / `['VC']`). FIXED (#125).
- **`verify X;` in a case objective** now resolves through `analyze()` (no diagnostics)
  and `verified_requirements == ['R1']`. FIXED (#123). Both spellings now fill
  `verified_requirements` (`verify X;` and `verify requirement X;` both give `['R1']` on
  0.106.24, probe re-run this session), so the bridge writes `verify X;`, the form
  sysmlpy's own examples use.

The bridge's `proto2sysml/verify.py` now reads the requirement link from
`Model.verifications` / `verified_requirements` instead of scraping text; the re-emitted
text is matched as a second check.

Filed upstream on 2026-12-20 against `mycr0ft/sysmlpy` (all reproduced on 0.106.20, each with a
runnable fixture in the body):

- **#121** `Transition.effect` always `None` (`_extract_effect` guard)
- **#122** `doc` dropped for state/action definitions and usages
- **#123** `verify` in a case objective is never resolved (`_check_verify_targets` skips
  non-`Requirement` elements; typo'd targets pass `analyze()` silently)
- **#124** `verified_requirements` empty for the `verify requirement X;` spelling (fix or
  document; this repo should emit `verify X;` regardless)
- **#125** every `Model` kind accessor is empty for a loaded model, no `verifications`
  accessor
- **#126** search/traversal warts: `find_one(type=)` rejected, `traverse` needs two
  arguments, `Transition` invisible to `find_all`, `.children` scalar-or-list
- **#127** `frame concern` dropped from `dump()`

Two more that belong to the same silent-drop family and are *not* filed, because they need a
repro against the normative grammar first: `concern c { subject s; }` loses its body on
round-trip, and issue #120 (already open) is the `individual` member dropping the same way.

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
