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
    #: Attributes declared inside the state def. A guard can only see these, not the
    #: attributes of the part that owns the machine, which is a namespace boundary rather
    #: than a scoping nuisance.
    locals: tuple[tuple[str, str], ...] = ()

    def emit(self) -> str:
        out: list[str] = []
        out.append(f"{INDENT}state def {self.name} {{")
        # SysML v2 semantics want an explicit initial state; without it the first declared
        # state is assumed, which is an accident waiting to become a behaviour change.
        if self.initial:
            out.append(f"{INDENT * 2}entry; then {self.initial};")
        for key, value in self.locals:
            out.append(f"{INDENT * 2}attribute {key} = {value};")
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
    """Translate an EFSM into the neutral form, keeping names readable.

    Two translation decisions are worth stating.

    The EFSM begins with a synthetic state whose only edge is a tau to the first real state.
    SysML has a construct for exactly that, so the pair is folded into ``entry; then <first>``
    rather than modelled as a state every consumer would have to special-case.

    A state with two outgoing sends is the role choosing. Emitted as two unguarded
    transitions it is nondeterminism, and a simulator may resolve it by picking either; so
    each send is guarded by a boolean named after its label, and the booleans are declared on
    the party. Choosing a branch then means setting one of them, which is what the protocol
    actually leaves to the application.
    """
    prefix = f"{efsm.protocol}__{efsm.role}_"

    def short(name: str) -> str:
        return identifier(name.replace(prefix, f"s_{efsm.role.lower()}_"))

    outgoing = efsm.outgoing(efsm.initial)
    dropped: set[str] = set()
    initial = efsm.initial
    if len(outgoing) == 1 and outgoing[0].kind == "tau":
        initial = outgoing[0].target
        dropped.add(efsm.initial)
    rename = {state.name: short(state.name) for state in efsm.states if state.name not in dropped}
    decisions = set(efsm.decisions())
    choices: list[tuple[str, str]] = []
    transitions: list[Transition] = []
    for index, edge in enumerate(efsm.transitions):
        if edge.source not in rename or edge.target not in rename:
            continue
        trigger = guard = effect = ""
        if edge.kind == "recv":
            trigger = identifier(f"msg_{edge.label}")
        elif edge.kind == "send":
            effect = identifier(f"send_{edge.label}_to_{edge.peer}")
            if edge.source in decisions:
                guard = identifier(f"{edge.label}_chosen")
                if (guard, "false") not in choices:
                    choices.append((guard, "false"))
        elif edge.kind == "call":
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
        states=tuple(rename.values()),
        finals=frozenset(rename[name] for name in efsm.accepting() if name in rename),
        transitions=tuple(transitions),
        # The party is the part that owns the protocol as its behaviour; naming it after
        # both the protocol and the role keeps two protocols with one role name apart.
        owner=identifier(f"{efsm.protocol}_{efsm.role}_Party"),
        locals=tuple(choices),
        initial=rename[initial],
    )


def concordat_machine(protocol: object) -> Machine:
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


def package(machines: list[Machine], name: str = "ProtocolModels", preface: str = "") -> str:
    """Wrap machines in a package with the definitions they refer to.

    Nested package headers are emitted as nested bodies because a dotted header is a syntax
    error in the textual notation. ``preface`` is an already-rendered block (requirements and
    verification cases, in practice) placed after the shared declarations and before the
    machines, so a reader meets the claims before the behaviour they are about.
    """

    declarations: list[str] = []
    for machine in machines:
        for line in machine.declarations():
            if line not in declarations:
                declarations.append(line)
    body: list[str] = [f"package {name} {{"]
    body.extend(declarations)
    body.append("")
    if preface:
        body.append(preface)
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
