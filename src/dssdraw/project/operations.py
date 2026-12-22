"""Graphical editing operations -> intents (no Qt).

Each operation returns intents for :meth:`ProjectSession.apply`, plus layout
positions where new buses appear.  A drawn connection is literally a bus
specification of a terminal (``bus`` or ``bus.n1.n2...``).
"""

from __future__ import annotations

import re

from ..schema import curated
from ..schema import model as sm
from .planner import Create, Delete, SetProperty
from .session import ProjectSession, same_value
from .writers import TOKEN

# Classes drawn as shunts at one bus even though they have a bus2 (bus2
# defaults to the neutral/ground of bus1).
SHUNT_CLASSES = {"capacitor", "reactor", "fault", "vsource", "isource", "gicsource"}
_TERMINAL_PROPS = {"bus1", "bus2", "bus", "buses"}


def bus_name(spec: str) -> str:
    return spec.split(".", 1)[0]


def node_suffix(spec: str) -> str:
    dot = spec.find(".")
    return spec[dot:] if dot >= 0 else ""


def terminal_count(schema, cls: str) -> int:
    """Buses to click when placing ``cls`` (0: attach to an element / no terminal)."""
    ci = schema.cls(cls)
    if ci is None or not ci.is_circuit_element or ci.category in (sm.CONTROL, sm.METER):
        return 0
    if ci.name.lower() in SHUNT_CLASSES:
        return 1
    names = {p.name.lower() for p in ci.properties}
    if "buses" in names:
        return 2
    return 2 if "bus2" in names else 1


def split_array(value: str) -> list[str]:
    return [x for x in re.split(r"[\s,]+", value.strip().strip("[](){}\"'")) if x]


class Operations:
    def __init__(self, session: ProjectSession):
        self.s = session

    # ------------------------------------------------------------- naming
    def unique_name(self, cls: str, base: str | None = None) -> str:
        taken = {n.lower() for n in self.s.objects.get(self.s.schema.cls(cls).name, [])}
        base = (base or cls).lower()
        if base not in taken and base != cls.lower():
            return base
        k = 1
        while f"{base}{k}" in taken:
            k += 1
        return f"{base}{k}"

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
        names = {p.name.lower() for p in ci.properties}
        if "buses" in names and len(buses) > 1:
            props.append(("buses", "[" + " ".join(buses) + "]"))
        else:
            for k, b in enumerate(buses[:2]):
                props.append((f"bus{k + 1}", b))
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
        name = name or self.unique_name(ci.name)
        target = None
        for p in ci.properties:
            if p.kind == sm.K_REF and (not p.ref_classes or element.split(".", 1)[0].lower() in
                                       (c.lower() for c in p.ref_classes)):
                target = p.name
                break
        if target is None:
            raise ValueError(f"{ci.name} has no property referencing an element")
        el_cls, el_name = element.split(".", 1)
        value = el_name if (ci.resolve(target).ref_classes) else element
        return Create(ci.name, name, ((target, value),)), name

    # ---------------------------------------------------------------- copy
    def explicit_tokens(self, cls: str, name: str) -> list[tuple[str, str]]:
        """(property, value) written by the object's own tokens, in execution order."""
        obj = f"{cls}.{name}".lower()
        entries = []
        for (o, pn, _w), ws in self.s.built.writers.by_key.items():
            if o != obj:
                continue
            for w in ws:
                if w.kind == TOKEN:
                    entries.append((w.stmt, w.tok, pn))
        entries.sort()
        ci = self.s.schema.cls(cls)
        out = []
        for stmt, tok, pn in entries:
            value = self.s.doc.tokens(self.s.doc.statements[stmt])[tok].value
            out.append((ci.resolve(pn).name, value))
        return out

    def copy(self, cls: str, name: str, bus_map: dict[str, str], new_name: str | None = None) -> tuple[Create, str]:
        ci = self.s.schema.cls(cls)
        new_name = new_name or self.unique_name(ci.name, f"{name}_c")
        props = []
        for prop, value in self.explicit_tokens(ci.name, name):
            low = prop.lower()
            if low == "like":
                continue
            if low in ("bus1", "bus2", "bus"):
                value = bus_map.get(bus_name(value).lower(), bus_name(value)) + node_suffix(value)
            elif low == "buses":
                value = "[" + " ".join(bus_map.get(bus_name(v).lower(), bus_name(v)) + node_suffix(v)
                                       for v in split_array(value)) + "]"
            props.append((prop, value))
        return Create(ci.name, new_name, tuple(props)), new_name

    def repair_copy(self, cls: str, src: str, dst: str) -> list[SetProperty]:
        """Properties of the copy that differ from the source (except terminals)."""
        ci = self.s.schema.cls(cls)
        a = self.s.engine.call("object_properties", ci.name, src)
        b = self.s.engine.call("object_properties", ci.name, dst)
        if not a or not b:
            return []
        pw = curated.per_winding().get(ci.name.lower(), {"names": set()})
        fixes = []
        for n, va, vb in zip(a["names"], a["values"], b["values"]):
            low = n.lower()
            if (low in _TERMINAL_PROPS or low == "like" or low in pw["names"] or va.strip() == "----"
                    or same_value(va, vb)):
                continue
            p = ci.resolve(n)
            if p is None or p.kind == sm.K_ACTION or p.read_fault:
                continue
            fixes.append(SetProperty(ci.name, dst, n, va.strip(), force=True))
        return fixes

    # --------------------------------------------------------------- split
    def split_line(self, name: str, new_bus: str) -> list:
        props = dict((n.lower(), v) for n, v in zip(*self._props("Line", name)))
        length = float(props.get("length", "1") or 1)
        bus2 = props["bus2"]
        half = f"{length / 2:.10g}"
        copy, new_name = self.copy("Line", name, {}, self.unique_name("Line", f"{name}_b"))
        tokens = [(p, v) for p, v in copy.props if p.lower() not in ("bus1", "bus2", "length")]
        tokens += [("bus1", new_bus + node_suffix(bus2)), ("bus2", bus2), ("length", half)]
        return [SetProperty("Line", name, "bus2", new_bus + node_suffix(bus2)),
                SetProperty("Line", name, "length", half, force=True),
                Create("Line", new_name, tuple(tokens))]

    def _props(self, cls: str, name: str) -> tuple[list[str], list[str]]:
        r = self.s.engine.call("object_properties", cls, name)
        return r["names"], r["values"]

    # -------------------------------------------------------------- delete
    def delete(self, cls: str, name: str, cascade: bool = False) -> Delete:
        return Delete(self.s.schema.cls(cls).name, name, cascade)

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
