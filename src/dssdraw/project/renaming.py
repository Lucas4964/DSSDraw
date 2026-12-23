"""Another name for a bus, an element or a data object, everywhere the script says it.

What the script says of the objects comes from the index of the writers, which has every token that
names something; the rest comes from the options and commands that take names.  Reports (Show, Export,
Plot...) do not make the circuit: they stay as they are, and are listed.

After that the circuit must be the same one with another name.  :func:`differences` compares all that
the engine has before and after: a BatchEdit that chooses elements by their name, or a name written in
a variable, would change it.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from ..dsl.params import resolve_name
from ..engine.protocol import ACTIVE_POINTER_OPTIONS, StateDump
from ..schema import curated
from ..schema.model import CONTROL, METER, Schema
from . import references
from .edits import TextEdit
from .planner import EditPlanner, Plan, PlanError, SetProperty, valid_name
from .provenance import ASSIGN, CIRCUIT, DEFINE, EDIT, SELECT, STATE, ProvenanceIndex, parse_obj_name
from .writers import UNKNOWN_WINDING, batch_targets

_POINTERS = ACTIVE_POINTER_OPTIONS | {"type", "bus", "terminal"}      # where the engine is, not what it has
_NAMING = {"object", "element", "bus", "name"}                        # parameters of a report whose number is a name
_ALSO_CALLED = {"energymeter": ("meter", "zone")}                     # what the reports call a class
SHOWN = 3                                                             # differences to tell


@dataclass(frozen=True)
class Rename:
    """An element or a data object."""
    cls: str
    name: str
    new: str


@dataclass(frozen=True)
class RenameBus:
    name: str
    new: str


def _called_like(cls: str) -> list[str]:
    """The classes whose objects have the name of one of ``cls`` (the GICsource of a line)."""
    return [c for c, rule in curated.attach().items() if rule.get("same_name") and cls.lower() in (o.lower() for o in rule["on"])]


def why_fixed(prov: ProvenanceIndex, cls: str, name: str) -> str:
    """Why this object keeps its name; "" if it can have another."""
    own = [prov.resolutions[i] for i in prov.statements_of(cls, name)]
    if not own:
        return "it comes with OpenDSS"
    if any(r.role == CIRCUIT for r in own):
        return "it comes with New Circuit, and OpenDSS names it"
    if any(r.opaque for r in own):
        return "it is not certain which of the statements edit it"
    if curated.attach().get(cls.lower(), {}).get("same_name"):
        return "it has the name of its element: rename that one"
    return ""


def check(p: EditPlanner, it: Rename | RenameBus, buses: set[str]) -> None:
    """:class:`PlanError` if this name cannot be given.  ``buses``: the ones of the circuit, in small letters."""
    old, new = it.name.lower(), it.new.lower()
    if not it.new:
        raise PlanError("a name is missing")
    if not valid_name(it.new):
        raise PlanError(f"{it.new!r} cannot be a name: OpenDSS does not take spaces, dots, commas, quotes or brackets in it")
    if p.doc.report.aborted:
        raise PlanError("the script stops at an error: correct it before renaming")
    if isinstance(it, RenameBus):
        if old not in buses:
            raise PlanError(f"bus {it.name} does not exist")
        if new != old and new in buses:
            raise PlanError(f"bus {it.new} already exists: with the same name the two would be one")
        return
    ci = p._class(it.cls)
    there = p.objects.get(ci.name.lower(), set())
    if old not in there:
        raise PlanError(f"{ci.name}.{it.name} does not exist")
    if new != old and new in there:
        raise PlanError(f"{ci.name}.{it.new} already exists")
    if why := why_fixed(p.prov, ci.name, it.name):
        raise PlanError(f"{ci.name}.{it.name} keeps its name: {why}")


class Renaming:
    """The edits that give new names.  ``state``: all that the engine has now."""

    def __init__(self, planner: EditPlanner, state: StateDump, intents):
        self.p, self.state = planner, state
        self.buses: dict[str, str] = {}                  # old (small letters) -> new
        self.names: dict[str, str] = {}                  # "class.name" (small letters) -> new name
        for it in intents:
            if isinstance(it, RenameBus):
                self.buses[it.name.lower()] = it.new
            else:
                for c in (it.cls, *_called_like(it.cls)):
                    if it.name.lower() in planner.objects.get(c.lower(), ()):
                        self.names[f"{c}.{it.name}".lower()] = it.new
        self.old = (*self.buses, *(n.partition(".")[2] for n in self.names))
        self.left: list[str] = []                        # where the old name stays
        self.variables: list[str] = []                   # ... in the value of a variable
        # OpenDSS puts a GICsource in its line with one more bus, which it calls like this
        self.made = {f"gic_{n.partition('.')[2]}": f"gic_{new}" for n, new in self.names.items() if n.startswith("gicsource.")}

    @property
    def keys(self) -> dict[str, str]:
        """What is renamed, as in the layout: "class.name" or bus -> its new key (small letters)."""
        return {**{b: new.lower() for b, new in (self.buses | self.made).items()},
                **{full: _with_class(full, new).lower() for full, new in self.names.items()}}

    def differences(self, now: StateDump) -> list[str]:
        """What is not the same in the circuit that the engine has ``now``, besides the names."""
        return differences(self.state, now, self.p.schema, self.buses | self.made, self.names)

    def plan(self) -> Plan:
        off = {s.partition(".")[0].lower() for ends, _nodes, on in self.state.elements.values() if not on for s in ends}
        if taken := [new for old, new in self.buses.items() if new.lower() != old and new.lower() in off]:
            raise PlanError(f"bus {taken[0]} already exists: a disabled element is connected to it")
        edits = [*self._heads(), *self._values(), *self._commands(), *self._unwritten()]
        files = dict.fromkeys(Path(e.path).name for e in edits)
        return Plan(edits, [f"{len(edits)} place(s) in {', '.join(files)}"] if edits else [])

    def _heads(self) -> Iterator[TextEdit]:
        """The object that each statement is about."""
        p = self.p
        for i, r in enumerate(p.prov.resolutions):
            if r.role not in (DEFINE, EDIT, ASSIGN, SELECT, STATE) or (new := self.names.get(r.target.lower())) is None:
                continue
            toks = p.doc.tokens(p.doc.statements[i])
            if r.role != ASSIGN:                          # New Load.671, Edit 671, Open Line.l 1
                yield p.replace_token(i, 1, _with_class(toks[1].value, new))
                continue
            obj, prop = parse_obj_name(toks[0].name)      # Load.671.kW=100; kW=100 says no name
            if obj:
                yield p.replace_name(i, 0, f"{_with_class(obj, new)}.{prop}")

    def _values(self) -> Iterator[TextEdit]:
        """The properties that name it."""
        p = self.p
        for i, k, cls, prop, value in p.writers.named:
            low = value.lower()
            if p.prov.resolutions[i].opaque or not any(o in low for o in self.old):
                continue
            ci = p.schema.cls(cls)
            new = references.rename(ci, ci.resolve(prop), value, self.buses, self.names)
            if new != value:
                yield p.replace_token(i, k, new)

    def _commands(self) -> Iterator[TextEdit]:
        """The options and the commands that name it; what else does is noted in ``left``."""
        p, table, kinds = self.p, curated.command_names(), curated.command_categories()
        options = [o.name.lower() for o in p.schema.options]
        for i, st in enumerate(p.doc.statements):
            cmd = st.command.lower()
            known = table.get(cmd)
            if p.prov.resolutions[i].role is not None or known is None and cmd != "var" and kinds.get(cmd) not in ("report", "ui"):
                continue
            toks = p.doc.tokens(st)
            if known is None:
                if self._says(toks[1:], cmd == "var"):
                    text = p.doc.line_bytes(st).decode("cp1252", "replace").strip()
                    self.left.append(f"{p.doc.location(st)} still has the old name: {text[:100]}")
                    self.variables += self.left[-1:] if cmd == "var" else []
                continue
            params, at = known[0] or options, 0
            for k, t in enumerate(toks[1:], 1):
                at = resolve_name(params, t.name) if t.name else at + 1
                param = params[at - 1] if 1 <= at <= len(params) else ""
                if param not in known[1]:
                    continue
                classes = known[1][param]
                new = references.rename_buses(t.value, self.buses) if classes is None else references.rename_objects(
                    t.value, classes or (st.active.partition(".")[0],), self.names)
                if new != t.value:
                    yield p.replace_token(i, k, new)

    def _says(self, toks: list, any_class: bool) -> bool:
        """Whether one of these is the old name.  An element without its class counts only beside it ("Export
        monitors m1"): often there is a bus with the same name."""
        said = [(w, t.name.lower()) for t in toks for w in references.words(t.value)]
        about = [w for w, _n in said] + [n for _w, n in said]
        bare = {n.partition(".")[2] for n in self.names if any_class or any(
            w.startswith(k) for w in about for k in (n.partition(".")[0], *_ALSO_CALLED.get(n.partition(".")[0], ())))}
        for w, param in said:
            first, _, rest = w.partition(".")
            if w.isdecimal() and param and param not in _NAMING and not any_class:
                continue                                  # Max=671 is a number
            if first in self.buses or w in bare or f"{first}.{rest.partition('.')[0]}" in self.names:
                return True
        return False

    def _unwritten(self) -> Iterator[TextEdit]:
        """The terminals that the script leaves to OpenDSS: the source on "sourcebus", others on a bus with
        the name of the element.  Now the script has to say where they are."""
        p = self.p
        for full, (ends, _nodes, _on) in self.state.elements.items():
            cls, name = full.split(".", 1)
            here = [s.partition(".")[0].lower() for s in ends]
            own = full in self.names
            if not own and not any(b in self.buses for b in here):
                continue
            ci = p.schema.cls(cls)
            if ci.category in (CONTROL, METER):           # where the element they act on is
                continue
            per = ci.name.lower() in curated.per_winding()
            props = [n for n in references.bus_props(ci) if n.lower() != "buses"]
            for k, b in enumerate(here):
                prop, w = (props[0], k + 1) if per else (props[k] if k < len(props) else "", None)
                if not prop or not (b in self.buses or own and b == f"{name}_{k + 1}") or k and b == here[0]:
                    continue                              # (the return goes with the first one)
                keys = ((prop, w), ("buses", 0), (prop, UNKNOWN_WINDING)) if per else ((prop, 0),)
                if not any(p.writers.writers(full, n, v) for n, v in keys):
                    yield from p.plan(SetProperty(ci.name, name, prop, references.rename_buses(ends[k], self.buses), w)).edits

    def refusal(self, wrong: list[str]) -> list[str]:
        """What to tell when the circuit would not be the same: its ``differences``, and in the last line
        what in the script makes them."""
        why = self._causes() or wrong[:1]
        more = [f"... and {len(wrong) - SHOWN} more"] if len(wrong) > SHOWN else []
        return [*wrong[:SHOWN], *more, *why[1:], f"undone, because the circuit would not be the same: {why[0]}"]

    def _causes(self) -> list[str]:
        out, p = [], self.p
        for i in p.prov.batches:
            cls, pattern = p.prov.resolutions[i].batch
            for old, new in self.names.items():
                own = old.partition(".")
                if own[0] == cls.lower() and bool(batch_targets([own[2]], pattern)) != bool(batch_targets([new.lower()], pattern)):
                    st = p.doc.statements[i]
                    out.append(f"{p.doc.location(st)} chooses elements by their name: {st.command} {cls}.{pattern}")
        return out + self.variables


def _with_class(full: str, new: str) -> str:
    cls, dot, _name = full.partition(".")
    return cls + dot + new if dot else new


def differences(was: StateDump, now: StateDump, schema: Schema, buses: dict[str, str], names: dict[str, str]) -> list[str]:
    """What is not the same in a circuit after its ``buses`` and ``names`` changed (as in :class:`Renaming`)."""
    def bus(spec: str) -> str:
        return references.rename_buses(spec, buses).lower()

    def key(full: str) -> str:
        return _with_class(full, names.get(full.lower(), full.partition(".")[2])).lower()

    out: list[str] = []
    for cls, objects in was.classes.items():
        ci, others = schema.cls(cls), now.classes.get(cls, {})
        props = [p.lower() for p in was.property_names.get(cls, [])]
        per = curated.per_winding().get(cls.lower())
        for name, values in objects.items():
            other = key(f"{cls}.{name}").partition(".")[2]
            got = others.get(other)
            if got is None:
                out.append(f"{cls}.{other} does not exist")
            elif got != values:
                # (the winding that was written last is not data: the lists have the values of all of them)
                k = props.index("wdg") if per else 0
                skip = per["names"] | {"wdg"} if per and got[k] != values[k] else ()
                for prop, a, b in zip(props, values, got):
                    if a != b and prop not in skip and not _same(ci, ci.resolve(prop), a, b, buses, names, now):
                        out.append(f"{cls}.{other}.{ci.resolve(prop).name if ci.resolve(prop) else prop} would be "
                                   f"{b.strip() or '(nothing)'} instead of {a.strip() or '(nothing)'}")
        known = {key(f"{cls}.{n}").partition(".")[2] for n in objects}
        out += [f"{cls}.{n} would be there too" for n in others if n not in known]
    ends = {key(k): (tuple(map(bus, e)), nodes, on) for k, (e, nodes, on) in was.elements.items()}
    for k, (e, nodes, on) in now.elements.items():
        if ends.get(k.lower()) != (tuple(s.lower() for s in e), nodes, on):
            out.append(f"{k} would be connected to {', '.join(e)}")
    for b, values in was.buses.items():
        got = now.buses.get(bus(b))
        if got is None or got != values and (b not in buses or got[3:] != values[3:]):      # (its place may be in a file)
            out.append(f"bus {bus(b)} would not be the same")
    table = curated.command_names()["set"][1]
    for name, value in was.options.items():
        low, got = name.lower(), now.options.get(name, "")
        if low in _POINTERS or got == value:
            continue
        kind = table.get(low, ())
        if (references.rename_buses(value, buses) if kind is None else references.rename_objects(value, kind, names)).lower() != got.lower():
            out.append(f"Set {name} would be {got} instead of {value}")
    return out


def _same(ci, p, was: str, got: str, buses: dict[str, str], names: dict[str, str], now: StateDump) -> bool:
    if p is None:
        return False
    if references.rename(ci, p, was, buses, names).lower() == got.lower():
        return True
    # The engine often says a name without its class.  It may be of a class that the property does not
    # take (cncable shows the WireData), or stay because an object of another class has the same.
    classes = references.classes_named(ci, p)
    if classes is None:
        return False
    any_class = references.rename_objects(was, tuple({n.partition(".")[0] for n in names}), names)
    return got.lower() == any_class.lower() or got.lower() == was.lower() and all(
        any(w in now.classes.get(c, {}) for c in classes) for w in references.words(was) if any(f"{c}.{w}".lower() in names for c in classes))
