"""SysML v2 textual notation for protocol state machines.

Two sources feed this module: an EFSM built from a Scribble local protocol
(:mod:`scribble.efsm`), and a Concordat-style agent protocol, which is a finite state
machine whose transitions are tool calls. Both become SysML v2 state machines, because a
SysML state machine is already an extended finite-state machine: transitions have
triggers, guards and effects, and the "extended" part (the data a machine carries) is
expressed as attributes of the owning part.

The mapping is deliberately name-preserving so that a reviewer can read the emitted model
against the source:

===============  =====================================================
Protocol idea    SysML v2 construct
===============  =====================================================
state            ``state <name>;`` inside a ``state def``
accepting state  ``state <name> { doc /* accepting */ }``
receive m        ``transition t first S accept msg_m then T;``
send m to p      ``transition t first S do action send_m_to_p then T;``
internal move    ``transition t first S then T;``
call a protocol  ``transition t first S do action call_P then T;``
message payload  ``attribute def msg_m;`` at package level
final state      ``state <name> { doc /* final */ }``
budget           ``attribute tokens = 50000;`` on the owning part
===============  =====================================================

Message names are prefixed with ``msg_`` because the SysML v2 grammar owns a number of the
words that make natural message labels: ``accept`` is the trigger keyword of a transition
and fails to parse as a declared name, which is exactly the first message label in the
negotiation example.

Nothing in this module depends on sysmlpy. Validation is a separate process
(``proto2sysml.verify``), which is what makes it a check on the emitter rather than a
restatement of it.
"""

from __future__ import annotations

from dataclasses import dataclass

from scribble.efsm import Efsm

from .concordat import Protocol

INDENT = "    "

#: Words the SysML v2 grammar reserves in the positions we emit into. A message or state
#: whose name is one of these gets the ``msg_`` prefix rather than a parse error.
RESERVED = {
    "accept",
    "action",
    "after",
    "assign",
    "at",
    "attribute",
    "bind",
    "by",
    "change",
    "connect",
    "def",
    "do",
    "doc",
    "else",
    "entry",
    "exit",
    "false",
    "first",
    "if",
    "in",
    "include",
    "item",
    "message",
    "new",
    "null",
    "out",
    "part",
    "port",
    "ref",
    "requirement",
    "send",
    "state",
    "then",
    "to",
    "transition",
    "true",
    "via",
    "when",
    "while",
}


def identifier(name: str) -> str:
    """Make ``name`` safe in the positions this module emits into."""
    cleaned = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in name)
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"n_{cleaned}"
    if cleaned.lower() in RESERVED:
        return f"msg_{cleaned}"
    return cleaned


@dataclass(frozen=True)
class Transition:
    """One edge of the state machine, in neutral form."""

    name: str
    source: str
    target: str
    trigger: str = ""  # message label, already an identifier
    guard: str = ""
    effect: str = ""  # action name, already an identifier
    doc: str = ""


@dataclass(frozen=True)
class Machine:
    """A named state machine, ready to emit."""

    name: str
    states: tuple[str, ...]
    finals: frozenset[str]
    transitions: tuple[Transition, ...]
    initial: str = ""
    owner: str | None = None
    attributes: tuple[tuple[str, str], ...] = ()

    def emit(self) -> str:
        out: list[str] = []
        out.append(f"{INDENT}state def {self.name} {{")
        # SysML v2 semantics want an explicit initial state; without it the first declared
        # state is assumed, which is an accident waiting to become a behaviour change.
        if self.initial:
            out.append(f"{INDENT * 2}entry; then {self.initial};")
        for state in self.states:
            if state in self.finals:
                out.append(f"{INDENT * 2}state {state} {{")
                out.append(f"{INDENT * 3}doc /* final */")
                out.append(f"{INDENT * 2}}}")
            else:
                out.append(f"{INDENT * 2}state {state};")
        for transition in self.transitions:
            out.append(self._emit_transition(transition))
        out.append(f"{INDENT}}}")
        return "\n".join(out)

    def _emit_transition(self, transition: Transition) -> str:
        head = f"{INDENT * 2}transition {transition.name} first {transition.source}"
        if transition.trigger:
            head += f" accept {transition.trigger}"
        if transition.guard:
            head += f" if {transition.guard}"
        if transition.effect:
            head += f" do action {transition.effect}"
        return f"{head} then {transition.target};"

    def declarations(self) -> list[str]:
        """Definitions this machine refers to, emitted once at package level."""
        out: list[str] = []
        for transition in self.transitions:
            if transition.trigger:
                out.append(f"{INDENT}attribute def {transition.trigger};")
            if transition.effect:
                out.append(f"{INDENT}action def {transition.effect};")
        return out


def efsm_machine(efsm: Efsm) -> Machine:
    """Translate an EFSM into the neutral form, keeping names readable."""
    states = tuple(
        identifier(state.name.replace(f"{efsm.protocol}__{efsm.role}_", f"s_{efsm.role.lower()}_"))
        for state in efsm.states
    )
    rename = {
        state.name: new for state, new in zip(efsm.states, states, strict=True)
    }
    finals = frozenset(rename[name] for name in efsm.accepting())
    transitions: list[Transition] = []
    for index, edge in enumerate(efsm.transitions):
        if edge.kind == "tau":
            trigger = guard = effect = ""
        elif edge.kind == "recv":
            trigger = identifier(f"msg_{edge.label}")
            guard = effect = ""
        elif edge.kind == "send":
            trigger = ""
            effect = identifier(f"send_{edge.label}_to_{edge.peer}")
            guard = ""
        else:  # call
            trigger = guard = ""
            effect = identifier(f"call_{edge.label}")
        transitions.append(
            Transition(
                name=f"t{index}",
                source=rename[edge.source],
                target=rename[edge.target],
                trigger=trigger,
                guard=guard,
                effect=effect,
            )
        )
    return Machine(
        name=identifier(f"{efsm.protocol}__{efsm.role}"),
        states=states,
        finals=finals,
        transitions=tuple(transitions),
        # The party is the part that owns the protocol as its behaviour; naming it after
        # both the protocol and the role keeps two protocols with one role name apart.
        owner=identifier(f"{efsm.protocol}_{efsm.role}_Party"),
        initial=rename[efsm.initial],
    )


def concordat_machine(protocol: "object") -> Machine:
    """Translate a Concordat-style protocol into the neutral form.

    An action is an incoming call from the model, so it becomes a trigger; the state it
    leads to is the effect of the runtime, which SysML has nothing to say about. A mapping
    valued ``then`` becomes one transition per outcome, guarded by the outcome, which is
    the point at which an FSM needs a guard and therefore becomes an EFSM.
    """
    if not isinstance(protocol, Protocol):  # pragma: no cover - defensive
        raise TypeError("expected a Protocol")
    transitions: list[Transition] = []
    for action in protocol.actions:
        trigger = identifier(f"msg_{action.name}")
        if isinstance(action.then, dict):
            for outcome, target in action.then.items():
                transitions.append(
                    Transition(
                        name=identifier(f"{action.name}_{outcome}"),
                        source=identifier(action.when),
                        target=identifier(target),
                        trigger=trigger,
                        guard="true" if outcome else "false",
                    )
                )
        else:
            transitions.append(
                Transition(
                    name=identifier(action.name),
                    source=identifier(action.when),
                    target=identifier(action.then),
                    trigger=trigger,
                )
            )
    attributes = tuple((key, str(value)) for key, value in protocol.budgets.items())
    # The party and its protocol are different things and must not share a name: two
    # declarations with one name in one package are ambiguous to a reader and to the
    # parser alike.
    return Machine(
        name=identifier(f"{protocol.name}Protocol"),
        states=tuple(identifier(state) for state in protocol.states()),
        finals=frozenset(identifier(state) for state in protocol.final),
        transitions=tuple(transitions),
        owner=identifier(protocol.name) if attributes else None,
        attributes=attributes,
        initial=identifier(protocol.initial),
    )


def package(machines: list[Machine], name: str = "ProtocolModels") -> str:
    """Wrap machines in a package with the definitions they refer to.

    Nested package headers are emitted as nested bodies because a dotted header is a syntax
    error in the textual notation.
    """
    declarations: list[str] = []
    for machine in machines:
        for line in machine.declarations():
            if line not in declarations:
                declarations.append(line)
    body: list[str] = [f"package {name} {{"]
    body.extend(declarations)
    body.append("")
    for machine in machines:
        if machine.owner:
            body.append(f"{INDENT}part def {machine.owner} {{")
            for key, value in machine.attributes:
                body.append(f"{INDENT * 2}attribute {key} = {value};")
            body.append(f"{INDENT * 2}state conversation : {machine.name};")
            body.append(f"{INDENT}}}")
        body.append(machine.emit())
        body.append("")
    body.append("}")
    return "\n".join(body) + "\n"
