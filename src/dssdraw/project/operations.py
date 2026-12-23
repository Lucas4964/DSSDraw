"""Graphical editing operations -> intents (no Qt).

Each operation returns intents for :meth:`ProjectSession.apply`, plus layout
positions where new buses appear.  A drawn connection is literally a bus
specification of a terminal (``bus`` or ``bus.n1.n2...``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..schema import curated
from ..schema import model as sm
from . import references
from .connection import bus_props
from .planner import Create, Delete, PlanError, SetProperty
from .provenance import CIRCUIT
from .session import ProjectSession, same_value
from .writers import TOKEN

# Classes drawn as shunts at one bus even though they have a bus2 (bus2
# defaults to the neutral/ground of bus1).
SHUNT_CLASSES = {"capacitor", "reactor", "fault", "vsource", "isource"}
# What the menus offer besides the classes: name -> its class, the first properties of a new one
VARIANTS = {"Switch": ("Line", (("switch", "yes"),))}


def bus_name(spec: str) -> str:
    return spec.split(".", 1)[0]


def node_suffix(spec: str) -> str:
    dot = spec.find(".")
    return spec[dot:] if dot >= 0 else ""


def terminal_count(schema, cls: str) -> int:
    """Buses to click when placing ``cls`` (0: attach to an element / no terminal)."""
    ci = schema.cls(cls)
    if ci is None or not ci.is_circuit_element or ci.category in (sm.CONTROL, sm.METER) or attaches(schema, cls):
        return 0
    if ci.name.lower() in SHUNT_CLASSES:
        return 1
    names = {p.name.lower() for p in ci.properties}
    if "buses" in names:
        return 2
    return 2 if "bus2" in names else 1


def _any_element(ci: sm.ClassInfo) -> str | None:
    """The first property that names an element of any class."""
    return next((p.name for p in ci.properties if references.classes_named(ci, p) == ()), None)


def attaches(schema, cls: str) -> bool:
    """Whether it is placed on an element: a control, a meter, a GIC source."""
    ci = schema.cls(cls)
    return ci is not None and bool(ci.properties) and (
        ci.name.lower() in curated.attach() or ci.category in (sm.CONTROL, sm.METER) and _any_element(ci) is not None)


def attach_props(schema, cls: str, element: str) -> tuple[tuple[str, str], ...]:
    """What a new ``cls`` placed on ``element`` ("Class.name") has to say of it."""
    ci = schema.cls(cls)
    el_cls, el_name = element.split(".", 1)
    rule = curated.attach().get(ci.name.lower(), {})
    if el_cls.lower() in (c.lower() for c in rule.get("on", ())):
        return tuple((p, v.format(name=el_name, full=element)) for p, v in rule["props"])
    if rule.get("only"):
        raise PlanError(f"{ci.name} goes on one of these: {', '.join(rule['on'])}")
    prop = _any_element(ci)
    if prop is None:
        raise PlanError(f"{ci.name} has no property that names an element")
    return ((prop, element),)


@dataclass(frozen=True)
class Copied:
    """An object as it was when it was copied."""
    cls: str
    name: str
    tokens: tuple[tuple[str, str], ...]          # what the script says of it, in that order
    names: tuple[str, ...]                       # every property and its value in the engine
    values: tuple[str, ...]


@dataclass(frozen=True)
class Clip:
    """Copied objects, in the order in which the script defines them."""
    items: tuple[Copied, ...]
    places: dict = field(default_factory=dict)   # key (bus, "class.name") -> its position, as in the layout


@dataclass
class Pasted:
    """What a paste created: old "class.name" -> new "Class.name", old bus -> new bus (small letters first)."""
    objects: dict[str, str]
    buses: dict[str, str]


class Operations:
    def __init__(self, session: ProjectSession):
        self.s = session

    # ------------------------------------------------------------- naming
    def unique_name(self, cls: str, base: str | None = None, word: str | None = None) -> str:
        """``base`` if it is free, or it with a number; without it, the class (or ``word``) with a number."""
        taken = {n.lower() for n in self.s.objects.get(self.s.schema.cls(cls).name, [])}
        if base is not None and base.lower() not in taken:
            return base.lower()
        base, k = (base or word or cls).lower(), 1
        while f"{base}{k}" in taken:
            k += 1
        return f"{base}{k}"

    @staticmethod
    def _copy_name(name: str, taken: set[str]) -> str:
        """The same name if it is free (after a Cut); else 671_c, 671_c1...  Adds it to ``taken``."""
        new, k = name, 0
        base = re.sub(r"_c\d*$", "", name, flags=re.I) + "_c"
        while new.lower() in taken:
            new, k = f"{base}{k or ''}", k + 1
        taken.add(new.lower())
        return new

    def unique_bus(self, taken: set[str], base: str = "bus_") -> str:
        known = self.s.bus_names() | set(self.s.layout) | taken
        k = 1
        while f"{base}{k}" in known:
            k += 1
        return f"{base}{k}"

    # ---------------------------------------------------------- terminals
    def terminal_count(self, cls: str) -> int:
        return terminal_count(self.s.schema, cls)

    def create_element(self, cls: str, buses: list[str], name: str | None = None,
                       phases: int | None = None, extra: tuple = ()) -> tuple[Create, str]:
        ci = self.s.schema.cls(cls)
        name = name or self.unique_name(ci.name)
        props: list[tuple[str, str]] = []
        if phases is not None:
            props.append(("phases", str(phases)))
        if ci.resolve("buses") is not None and len(buses) > 1:
            props.append(("buses", "[" + " ".join(buses) + "]"))
        else:
            props += zip(bus_props(ci), buses)
        return Create(ci.name, name, tuple(props) + tuple(extra) + self._rated_kv(ci, buses, phases, extra)), name

    def _rated_kv(self, ci, buses: list[str], phases: int | None, extra: tuple = ()) -> tuple:
        """The kV of a new element is the one of its bus, not the 12.47 of OpenDSS.
        Nothing where the bus has no voltage base."""
        names = {p.name.lower(): p.name for p in ci.properties}
        if "kv" not in names or not buses:
            return ()
        n = phases or int(float(ci.resolve("phases").default or 3))
        conn = dict(extra).get("conn", "")
        volts = [f"{v:.6g}" if v > 0 else None for v in self.s.engine.call("bus_kv", [(b, n, conn) for b in buses[:2]])]
        if ci.name.lower() in curated.per_winding():
            return tuple(p for k, v in enumerate(volts, 1) if v for p in (("wdg", str(k)), (names["kv"], v)))
        return ((names["kv"], volts[0]),) if volts[0] else ()

    def attach_control(self, cls: str, element: str, name: str | None = None) -> tuple[Create, str]:
        """Controls/meters are attached to an element ("Class.name"), not to a bus."""
        ci = self.s.schema.cls(cls)
        if curated.attach().get(ci.name.lower(), {}).get("same_name"):
            name = element.split(".", 1)[1]
        name = name or self.unique_name(ci.name)
        return Create(ci.name, name, attach_props(self.s.schema, ci.name, element)), name

    # ---------------------------------------------------------------- copy
    def _tokens(self, objs: set[str]) -> dict[str, list[tuple[int, int, str]]]:
        """(statement, token, property) of what the script says of each object ("class.name")."""
        out: dict[str, list] = {o: [] for o in objs}
        for (o, pn, _w), ws in self.s.built.writers.by_key.items():
            if o in out:
                out[o] += [(w.stmt, w.tok, pn) for w in ws if w.kind == TOKEN]
        return {o: sorted(t) for o, t in out.items()}

    def _written(self, cls: str, tokens: list[tuple[int, int, str]]) -> tuple[tuple[str, str], ...]:
        ci, doc = self.s.schema.cls(cls), self.s.doc
        return tuple((ci.resolve(pn).name, doc.tokens(doc.statements[stmt])[tok].value) for stmt, tok, pn in tokens)

    def explicit_tokens(self, cls: str, name: str) -> list[tuple[str, str]]:
        """(property, value) written by the object's own tokens, in execution order."""
        obj = f"{cls}.{name}".lower()
        return list(self._written(cls, self._tokens({obj})[obj]))

    def clip(self, objects: list[tuple[str, str]], places: dict | None = None) -> Clip:
        """Copy objects (class, name) as they are now, with their positions and the ones of their buses."""
        objs = {f"{c}.{n}".lower(): (self.s.schema.cls(c).name, n) for c, n in objects}
        tokens, items = self._tokens(set(objs)), []
        for o in sorted(objs, key=lambda o: min(self.s.prov.by_object.get(o, ()), default=-1)):
            cls, name = objs[o]
            r = self.s.engine.call("object_properties", cls, name) or {"names": (), "values": ()}
            written, ends = self._written(cls, tokens[o]), [p.lower() for p in bus_props(self.s.schema.cls(cls))]
            if ends and self.s.schema.cls(cls).category not in (sm.CONTROL, sm.METER) and \
                    not any(p.lower() in ends for p, _v in written):         # (the source, with the bus it has by default)
                first = "buses" if "buses" in ends else ends[0]
                written = tuple((n, v.strip()) for n, v in zip(r["names"], r["values"]) if n.lower() == first) + written
            items.append(Copied(cls, name, written, tuple(r["names"]), tuple(r["values"])))
        return Clip(tuple(items), places or {})

    def paste(self, clip: Clip, step: float = 0.0, times: int = 1) -> tuple[list[Create], dict, Pasted]:
        """Create the objects of a clip under new names, on new buses, ``times`` steps to the right and below.
        0 brings them back after a Cut: to the same place and the same buses, also the ones that are still there."""
        buses, layout = {}, {}
        here = self.s.bus_names()
        known = here | {k for k in self.s.layout if "." not in k}
        for it in clip.items:
            ci = self.s.schema.cls(it.cls)
            for prop, value in it.tokens:
                p = ci.resolve(prop)
                if ci.category not in (sm.CONTROL, sm.METER) and references.names_bus(ci, p):
                    for b in references.bus_names(value):
                        if b.lower() not in buses:
                            buses[b.lower()] = self._copy_name(b, known) if times else b
        names, taken = {}, {}
        for it in clip.items:
            own = taken.setdefault(it.cls, {n.lower() for n in self.s.objects.get(it.cls, ())})
            names[f"{it.cls}.{it.name}".lower()] = self._copy_name(it.name, own)
        off = step * times
        for key, (x, y, *angle) in clip.places.items():
            if key in buses:
                if times or key not in here:
                    layout[buses[key]] = (x + off, y - off)
            elif key in names:
                layout[f"{key.partition('.')[0]}.{names[key]}"] = (x + off, y - off, *angle)
        intents = []
        for it in clip.items:
            ci = self.s.schema.cls(it.cls)
            props = tuple((prop, references.rename(ci, ci.resolve(prop), value, buses, names))
                          for prop, value in it.tokens if prop.lower() != "like")
            intents.append(Create(it.cls, names[f"{it.cls}.{it.name}".lower()], props))
        return intents, layout, Pasted({k: f"{it.cls}.{n}" for (k, n), it in zip(names.items(), clip.items)}, buses)

    def repair(self, clip: Clip, made: Pasted) -> list[SetProperty]:
        """What the copies have different from the originals (properties that these had from a BatchEdit or a
        Like=, for instance), except the terminals."""
        fixes = []
        names = {old: new.partition(".")[2] for old, new in made.objects.items()}
        for it in clip.items:
            ci = self.s.schema.cls(it.cls)
            dst = names[f"{it.cls}.{it.name}".lower()]
            now = self.s.engine.call("object_properties", it.cls, dst)
            if not now:
                continue
            pw = curated.per_winding().get(it.cls.lower(), {"names": set()})
            terminals = {n.lower() for n in bus_props(ci)}
            for n, was, got in zip(it.names, it.values, now["values"]):
                low, p = n.lower(), ci.resolve(n)
                if low in terminals or low == "like" or low in pw["names"] or was.strip() == "----" or \
                        p is None or p.kind == sm.K_ACTION or p.read_fault:
                    continue
                want = references.rename(ci, p, was.strip(), made.buses, names)
                if not same_value(want, got):
                    fixes.append(SetProperty(it.cls, dst, n, want, force=True))
        return fixes

    # --------------------------------------------------------------- split
    def split_line(self, name: str, new_bus: str) -> list:
        props = dict((n.lower(), v) for n, v in zip(*self._props("Line", name)))
        length = float(props.get("length", "1") or 1)
        bus2 = props["bus2"]
        half = f"{length / 2:.10g}"
        new_name = self.unique_name("Line", f"{name}_b")
        tokens = [(p, v) for p, v in self.explicit_tokens("Line", name) if p.lower() not in ("bus1", "bus2", "length", "like")]
        tokens += [("bus1", new_bus + node_suffix(bus2)), ("bus2", bus2), ("length", half)]
        return [SetProperty("Line", name, "bus2", new_bus + node_suffix(bus2)),
                SetProperty("Line", name, "length", half, force=True),
                Create("Line", new_name, tuple(tokens))]

    def _props(self, cls: str, name: str) -> tuple[list[str], list[str]]:
        r = self.s.engine.call("object_properties", cls, name)
        return r["names"], r["values"]

    # -------------------------------------------------------------- delete
    def deletion(self, objects: list[tuple[str, str]]) -> tuple[list[str], list[str], list[str]]:
        """"class.name" of the objects that can go, of the others that go with them because they name
        them, and of the ones that stay: the source that New Circuit creates."""
        planner = self.s.planner()
        asked = [f"{c}.{n}".lower() for c, n in objects]
        stay = [o for o in asked if any(self.s.prov.resolutions[i].role == CIRCUIT for i in self.s.prov.by_object.get(o, ()))]
        gone = [o for o in asked if o not in stay]
        others = set().union(*(planner.dependency_closure(*o.split(".", 1)) for o in gone)) - set(gone)
        return gone, sorted(others), stay

    def delete(self, objs: list[str]) -> list[Delete]:
        """Delete all of these ("class.name") in one edit."""
        together = frozenset(objs)
        return [Delete(self.s.schema.cls(o.split(".", 1)[0]).name, o.split(".", 1)[1], also=together) for o in objs]

    # -------------------------------------------------------------- layout
    @staticmethod
    def align(positions: dict[str, tuple[float, float]], axis: str) -> dict[str, tuple[float, float]]:
        """Align buses on a common y ('h') or x ('v'), at the first bus's value."""
        if not positions:
            return {}
        first = next(iter(positions.values()))
        if axis == "h":
            return {b: (x, first[1]) for b, (x, y) in positions.items()}
        return {b: (first[0], y) for b, (x, y) in positions.items()}
