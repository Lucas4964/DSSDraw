"""How an element is connected: the bus, the phases and wye or delta of each terminal.

For OpenDSS it is only a bus specification (``bus.1.2.3``): nodes 1 to 3 are the phases A, B
and C, node 4 is the neutral conductor and node 0 the ground.  What the nodes mean depends
on the element:

* ``ALONG``: a line and the like, one node for each phase at both ends;
* ``IN_BUS``: loads, generators, windings, and capacitors in delta: the return is one more
  node of the same terminal, so two phases without the neutral are one phase between them;
* ``TWO_ENDS``: sources, faults, and capacitors in wye: the return is the second terminal,
  the ground if nothing says otherwise.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from ..engine.queries import to_ground
from ..model.circuit import PHASE_LETTERS, nodes_of
from ..schema import curated
from .planner import PlanError, SetProperty
from .references import bus_props
from .session import ProjectSession
from .writers import written_props

ALONG, IN_BUS, TWO_ENDS = "along", "in bus", "two ends"
NODES = {letter: str(node) for node, letter in PHASE_LETTERS.items()}
SQRT3 = 3 ** 0.5
_LINES = ("line", "upfc", "gicline")
_RETURN_IN_BUS2 = ("capacitor", "reactor")      # classes with ``conn`` whose wye has a second terminal


def kind_of(cls: str, has_conn: bool, conn: str, buses: list[str]) -> str:
    c = cls.lower()
    if c in _LINES:
        return ALONG
    if has_conn and (c not in _RETURN_IN_BUS2 or is_delta(conn)):
        return IN_BUS
    if c != "gictransformer" and (len(buses) < 2 or buses[0].lower() != buses[1].lower()):
        return ALONG                                       # one node for each phase, wherever it goes to
    return TWO_ENDS


def is_delta(conn: str | None) -> bool:
    return (conn or "")[:1].lower() == "d" or (conn or "").lower() == "ll"


def phases_for(letters: str, kind: str) -> int:
    """Number of phases of an element connected to these conductors."""
    n = sum(c in "ABC" for c in letters)
    if kind == IN_BUS:
        return 1 if n == 2 and "N" not in letters else max(n, 1)
    return len(letters)


def for_new(ci, letters: str, buses: list[str]) -> tuple[int | None, list[str], tuple]:
    """Phases, bus specifications and other properties of a new element on these conductors.
    A, B and C are what OpenDSS does by itself."""
    if letters == "ABC":
        return None, buses, ()
    alone = len(bus_props(ci)) < 2                         # no second terminal to return through: a node for each conductor
    kind = kind_of(ci.name, ci.resolve("conn") is not None, "", buses if len(buses) > 1 or alone else buses * 2)
    spec = ".".join(NODES[c] for c in letters)
    if kind != TWO_ENDS:
        return phases_for(letters, kind), [f"{b}.{spec}" for b in buses], ()
    abc, bus = letters.strip("N"), buses[0]
    if letters == abc and len(abc) == 2:                   # between two phases
        if ci.resolve("conn") is not None:
            return 1, [f"{bus}.{spec}"], (("conn", "delta"),)
        return 1, [f"{bus}.{NODES[c]}" for c in abc], ()
    first = f"{bus}." + ".".join(NODES[c] for c in abc)
    return len(abc), [first] + ["%s%s" % (bus, ".4" * len(abc))] * ("N" in letters), ()


def letters_of(nodes: list[str]) -> str | None:
    """The conductors of a terminal, in its order; None if it uses other nodes."""
    if len(nodes) > 1 and len(set(nodes)) == 1:            # one return for all the phases
        nodes = nodes[:1]
    while nodes and nodes[-1] == "0":                      # the ground
        nodes = nodes[:-1]
    text = "".join(PHASE_LETTERS.get(int(n), "?") if n.isdigit() else "?" for n in nodes)
    return None if "?" in text or len(set(text)) < len(text) else text


@dataclass(frozen=True)
class End:
    """One terminal, or one winding of a transformer."""
    label: str
    prop: str
    winding: int | None
    bus: str
    nodes: tuple[str, ...] = ()            # as written; () is what OpenDSS does by itself: 1, 2, 3...
    conn: str | None = None                # None: the class has no such thing, or it is not of this end
    kv: str | None = None
    given: bool = True                     # False: the script does not write it, it follows the first one

    @property
    def spec(self) -> str:
        return ".".join([self.bus, *self.nodes])


@dataclass(frozen=True)
class Connection:
    cls: str
    name: str
    phases: int
    ends: tuple[End, ...]
    conns: tuple[str, ...] = ()            # what ``conn`` may be
    code: str = ""                         # the LineCode of a line: it is for so many phases
    switch: bool = False

    @property
    def kind(self) -> str:
        return kind_of(self.cls, bool(self.conns), self.ends[0].conn or "", [e.bus for e in self.ends])

    def used(self, k: int) -> bool:
        """In delta a capacitor has no second terminal."""
        return k == 0 or self.ends[k].winding is not None or self.kind != IN_BUS

    def letters(self, k: int) -> str | None:
        return letters_of(nodes_of(self.ends[k].spec, self.phases))

    def to_ground(self, k: int) -> bool:
        """Whether the kV of this end is from phase to ground."""
        back = self.ends[1].nodes if self.kind == TWO_ENDS and k == 0 else ()
        return to_ground(self.ends[k].spec, self.phases, self.ends[k].conn or "") and not set(back) & {"1", "2", "3"}

    def with_letters(self, k: int, letters: str) -> "Connection":
        """End ``k`` on these conductors.  The other ends that were like it go along, and a kV
        between phases becomes one to ground, or the other way round, where that changes."""
        kind, was = self.kind, self.letters(k)
        nodes = tuple(NODES[c] for c in letters)
        if kind == TWO_ENDS and k:                         # only where the return goes
            return self.with_end(k, nodes=nodes * self.phases if len(nodes) == 1 else nodes)
        phases = phases_for(letters, kind)
        if nodes == tuple(str(n) for n in range(1, phases + 1)):
            nodes = ()
        ends = list(self.ends)
        for i, e in enumerate(ends):
            if i == k or kind != TWO_ENDS and self.letters(i) == was:
                ends[i] = replace(e, nodes=nodes)
            elif kind == TWO_ENDS and len(set(e.nodes)) == 1:
                ends[i] = replace(e, nodes=e.nodes[:1] * phases)
        return replace(self, phases=phases, ends=tuple(ends))._convert(self)

    def with_end(self, k: int, **values) -> "Connection":
        ends = list(self.ends)
        ends[k] = replace(ends[k], **values)
        if k == 0 and "bus" in values and self.kind == TWO_ENDS:       # the return stays at the same bus
            ends[1:] = [replace(e, bus=ends[0].bus) if e.bus.lower() == self.ends[0].bus.lower() else e
                        for e in ends[1:]]
        new = replace(self, ends=tuple(ends))
        return new if "kv" in values else new._convert(self)

    def with_phases(self, phases: int) -> "Connection":
        ends = tuple(replace(e, nodes=e.nodes[:1] * phases) if self.kind == TWO_ENDS and i and len(set(e.nodes)) == 1
                     else e for i, e in enumerate(self.ends))
        return replace(self, phases=phases, ends=ends)._convert(self)

    def moved(self, old_bus: str, new_bus: str) -> "Connection":
        """The ends that are on ``old_bus`` to ``new_bus``, on the same nodes."""
        return replace(self, ends=tuple(replace(e, bus=new_bus) if e.bus.lower() == old_bus.lower() else e
                                        for e in self.ends))

    def _convert(self, old: "Connection") -> "Connection":
        ends = []
        for k, e in enumerate(self.ends):
            was, now = old.to_ground(k), self.to_ground(k)
            if e.kv and was != now:
                e = replace(e, kv="%.6g" % (float(e.kv) / SQRT3 if now else float(e.kv) * SQRT3))
            ends.append(e)
        return replace(self, ends=tuple(ends))


def has_buses(ci) -> bool:
    return bool(bus_props(ci)) and ci.is_circuit_element and ci.category not in ("Control", "Meter")


def read(session: ProjectSession, cls: str, name: str) -> Connection:
    """The connection of an element of the circuit (session thread)."""
    ci = session.schema.cls(cls)
    if ci is None or not has_buses(ci):
        raise PlanError(f"{cls}.{name} has no terminals")
    pw = ci.name.lower() in curated.per_winding()
    r = session.engine.call("object_properties", ci.name, name, ("bus", "conn", "kv") if pw else ())
    if not r:
        raise PlanError(f"{cls}.{name} does not exist")
    got = {n.lower(): v.strip() for n, v in zip(r["names"], r["values"])}

    def end(label, prop, winding, spec, conn=None, kv=None, given=True) -> End:
        bus, *nodes = spec.split(".")
        return End(label, prop, winding, bus.strip(), tuple(n.strip() for n in nodes), conn and conn.strip(),
                   kv and kv.strip(), given)

    if pw:
        w = r["windings"]
        ends = [end(str(k), "bus", k, *v) for k, v in enumerate(zip(w["bus"], w["conn"], w["kv"]), 1)]
    else:
        props = [p for p in bus_props(ci) if got.get(p.lower())]
        written = written_props(session.doc, session.prov, session.schema, ci.name, name)
        ends = [end(p[3:], p, None, got[p.lower()], got.get("conn") if k == 0 else None, got.get("kv") if k == 0 else None,
                    k == 0 or p.lower() in written)
                for k, p in enumerate(props)]
    if not ends:
        raise PlanError(f"{cls}.{name} has no terminals")
    conn, line = ci.resolve("conn"), ci.name.lower() == "line"
    return Connection(ci.name, name, int(float(got.get("phases") or 3)), tuple(ends),
                      tuple(conn.enum) if conn is not None else (), got.get("linecode", "") if line else "",
                      line and got.get("switch", "")[:1].lower() in ("y", "t"))


def changes(old: Connection, new: Connection) -> list[SetProperty]:
    """Intents from ``old`` to ``new``: the phases first, since they set the number of conductors."""
    out = []
    if new.phases != old.phases:
        out.append(SetProperty(new.cls, new.name, "phases", str(new.phases)))
    for k, (a, b) in enumerate(zip(old.ends, new.ends)):
        if not new.used(k):
            continue
        follows = not b.given and set(b.nodes) == set(a.nodes) and b.bus.lower() in (a.bus.lower(), new.ends[0].bus.lower())
        for prop, was, now in (("conn", a.conn, b.conn), (b.prop, a.spec, a.spec if follows else b.spec), ("kV", a.kv, b.kv)):
            if now is not None and now.lower() != (was or "").lower():
                out.append(SetProperty(new.cls, new.name, prop, now, winding=b.winding))
    return out


def reconnect(session: ProjectSession, cls: str, name: str, old_bus: str, new_bus: str) -> list[SetProperty]:
    """Move the terminals (or windings) that are on ``old_bus`` to ``new_bus``, on the same nodes."""
    c = read(session, cls, name)
    out = changes(c, c.moved(old_bus, new_bus))
    if not out:
        raise PlanError(f"{cls}.{name} has no terminal at {old_bus}")
    return out
