# protocol-to-sysml

Protocols, modelled as SysML v2 state machines, checked by `sysmlpy`.

Two sources go in, one kind of model comes out:

- an **EFSM** built by [scribble-py](https://github.com/mycr0ft/scribble-py) from a Scribble
  local protocol, which is what a role of a multiparty protocol must do;
- a **Concordat-style agent protocol**, which is a finite state machine whose transitions
  are tool calls, and which the runtime enforces by offering the model only the actions
  legal in the current state.

Both become `state def`s in SysML v2 textual notation, because a SysML state machine is
already an extended finite-state machine: transitions carry triggers, guards and effects,
and the "extended" data lives in attributes of the owning part. What SysML adds is the
systems-engineering frame around it: the machine belongs to a part, the part carries
budgets, and the model can be reviewed, allocated, simulated and traced in the same
notation as the rest of the system model.

## Mapping

| Protocol idea | SysML v2 construct |
| --- | --- |
| state | `state <name>;` inside a `state def` |
| accepting / final state | `state <name> { doc /* final */ }` |
| receive message `m` | `transition t first S accept msg_m then T;` |
| send message `m` to `p` | `transition t first S do action send_m_to_p then T;` |
| internal move (tau) | `transition t first S then T;` |
| subprotocol call | `transition t first S do action call_P then T;` |
| decision on a result | two transitions, `if true` / `if false` |
| decision by the role | one guarded transition per option, `if <label>_chosen` |
| budget | `attribute tokens = 50000;` on the owning `part def` |
| role as a party | `part def Seller { state conversation : Negotiation__Seller; }` |
| a claim about the protocol | `requirement def NoRefundBeforeIdentity { doc /* … */ }` |
| how that claim is discharged | `verification def … { subject agent : RefundAgent; objective { verify …; } }` |

Names are sanitised where the grammar owns a word: the negotiation protocol's first reply is
literally `accept`, which is the trigger keyword of a SysML transition and fails to parse as
a declared name, so it is emitted as `msg_accept`.

## Run it

`gate.py` needs two interpreters, because the emitter imports `scribble` and the validator
imports `sysmlpy`, and pretending otherwise would mean a single environment with both
projects installed editable:

```
~/proj/scribble-py/.venv/bin/python gate.py
```

```
requirements: 2 checked over 3 path(s) of RefundAgentProtocol
emitted out/refund_agent.sysml: 1 machine(s), 5 states, 5 transitions, 2 requirement(s)
emitted out/scribble_roles.sysml: 6 machine(s), 30 states, 30 transitions, 0 requirement(s)
OK: 2 models, 7 machines, 35 states, 35 transitions, 2 requirements verified in the model,
    initial states and all fields equal, semantic analysis clean, dumps idempotent
OK: RefundAgentProtocol ran start -> verified -> awaiting_approval -> refunded
OK: Negotiation__Buyer ran s_buyer_Round -> s_buyer_5 -> s_buyer_8
```

Exit status is 1 on any disagreement. The gate is not "the file parses": for every machine it
compares the state set, the final states, and every transition's source, target, trigger,
guard and effect against the machine the emitter built, then requires
`dump -> parse -> dump` to be idempotent so nothing vanishes on re-emission.

Two of those fields have to be read from the re-emitted text rather than from sysmlpy's
public model: `Transition` does not expose `effect` and `State` does not expose `doc`,
although both survive parsing and re-emission. The text that is read is sysmlpy's own
normalised dump, which is why the idempotence check is part of the gate.

The last two lines are not parsing: they are `sysmlpy.sim` executing the generated model,
one trigger at a time, and the states it visits are compared with the expected path. A model
that only parses is a diagram; a model that runs is behaviour.

## Requirements are decided, not decorated

A requirement in this repository is a trace property over a state machine, and it is decided
before the file is written. `proto2sysml/requirements.py` states one property shape:

```
whenever a state in `trigger` is visited, every state in `prior` has already been visited
    on the same path, from the initial state
```

That shape covers the claims a protocol review actually makes. From `examples/refund.py`:

| requirement | statement | decided over |
| --- | --- | --- |
| `NoRefundBeforeIdentity` | a refund is proposed only after identity was verified | `awaiting_approval` requires `verified` |
| `ApprovalBeforeRefund` | money moves only after a human approved it | `refunded` requires `awaiting_approval` |

`requirements.check` enumerates every simple path from the initial state (a state is taken at
most once per path, which is what makes a looping protocol terminate) and returns a
counterexample with the offending path if any visit breaks the property. The gate runs that
first, so a violated requirement stops the build before `sysmlpy` is involved at all.

The same requirement is then emitted twice over: once as a `requirement def` whose `doc`
carries the statement, and once as a `verification def` whose objective names it and whose
subject is the owning part. So the claim is readable in the model, traceable to its
verification case, and provable by the gate; the three cannot drift apart because they are
generated from one `Obligation`.

The verifier re-reads both halves after parsing: the requirement's name and statement come
back off `Model.requirements`, and the verification link comes off `Model.verifications` and
`VerificationCase.verified_requirements` (bound since sysmlpy 0.106.21). The re-emitted
text is matched as a second check; dump idempotence is what makes it trustworthy.

Six mutations show the check is not vacuous: two in `tests/test_requirements.py` rewire the
protocol machine (propose before identity, pay without approval), and a sweep over the
emitted file edits a statement, points a case at the wrong requirement, renames the case, and
changes the subject type. Each one fails the gate with a message naming the requirement and
the offending path or line.

## Two findings worth knowing

- **A decision must be a guard.** Emitting the buyer's `accept` and `counter` as two
  unguarded effect transitions makes them nondeterministic, and `sysmlpy.sim` resolves that
  by picking one. The emitter now writes `if accept_chosen` / `if counter_chosen` and
  declares those booleans inside the state def, so selecting a branch is an explicit act:
  `StateSimulator(model, focus="Negotiation__Buyer", values={"accept_chosen": True})`.
- **`StateSimulator.step()` fires trigger transitions.** A run-to-completion step should
  only fire transitions with no trigger, but a step taken at a state that is waiting for a
  message will fire that transition as if the message had arrived. Minimal reproducer: a
  machine with `state waiting;` and `transition t first waiting accept msg_x then done;`
  returns `True` from `step()` and moves to `done`. The gate therefore drives scenarios with
  explicit triggers, and the Buyer scenario above deliberately sends nothing it has not
  declared.

## Tests

```
~/proj/scribble-py/.venv/bin/python -m pytest tests -q
```

Covers the three checks Concordat's design document names (no undefined states, no
unreachable states, every state can reach a final state), the reserved-word sanitiser, the
guard on a decision, the effect rendering for sends, and the requirement checker: path
enumeration, termination on a cycle, both obligations holding on the refund machine, two
rewired machines that must fail with a named counterexample, and a mistyped state or machine
name being reported instead of skipped.

## What this does not do

- It does not run agents and does not vendor Concordat. `examples/refund.py` is the refund
  protocol transcribed from Concordat's design document onto the same decorator shape, and
  the tool bodies raise `NotImplementedError`.
- It does not model payload types on EFSM edges yet; `scribble.efsm` carries the message
  node, and deciding how to name a typed message on a transition is an open question.
- It does not check the properties that make a protocol *correct* in the session-type sense.
  Determinism and projection soundness belong to `scribble-py`; SysML has nothing to say
  about them, which is the reason to generate models from a checked protocol rather than to
  write them by hand.
- It does not check properties beyond the one shape in `requirements.py`. Bounded or liveness
  claims (every path eventually refunds), and claims about data ("the refunded amount equals
  the approved amount"), need either a model checker over the emitted SysML or a richer
  property language; the current shape is a safety property over state names only.
- `do` calls are one opaque edge per call, not an inlined callee machine.

## What is next

`FUTURE.md` lists the open items with enough context to pick up cold: the sysmlpy `step()`
defect, payload types on EFSM edges, inlining `do` calls, requirement and verification
enumeration in sysmlpy, item flows, CI, and the 0.2.0 release question.

## Licence

MPL-2.0, file-level copyleft: embed it in a proprietary model pipeline if that is useful, and
share changes to these files if you ship them.
