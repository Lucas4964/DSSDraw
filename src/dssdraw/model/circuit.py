"""Client-side mirror of the engine's circuit topology (structure of arrays).

Built from one ``topology`` RPC.  Purely a *view* of engine data: bus names,
coordinates, kV bases, element terminals.  A "branch" is an element whose
terminals sit on two different buses; a "shunt" is one whose terminals sit on
a single bus (classification by actual connections, not by class name).

For the diagram every element also has a *role*: lines are drawn from bus to
bus; everything else has a symbol of its own, wired to its buses (``SERIES``,
``SHUNT``) or placed at the element it acts on (``ATTACHED``: controls, meters).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


NO_ROLE, LINE, SERIES, SHUNT, ATTACHED = 0, 1, 2, 3, 4


def bus_of(spec: str) -> str:
    """'bus.1.2.3' -> 'bus' (lower case), as the engine identifies buses."""
    dot = spec.find(".")
    return (spec[:dot] if dot >= 0 else spec).lower()


PHASE_LETTERS = {1: "A", 2: "B", 3: "C", 4: "N"}


def nodes_of(spec: str, phases: int) -> list[str]:
    """The nodes of a terminal.  Without them OpenDSS takes 1, 2, 3... as many as the phases
    (and the ground for the neutral, also in a single-phase delta)."""
    return [n.strip() for n in spec.split(".")[1:] if n.strip()] or [str(k) for k in range(1, phases + 1)]


def phase_names(spec: str, phases: int) -> str:
    """The phases a connection uses: "646.2.3" -> "B C"."""
    if not spec.strip():
        return ""
    nodes = [int(n) for n in nodes_of(spec, phases) if n.isdigit()]
    letters = PHASE_LETTERS if phases <= 4 and max(nodes, default=0) <= 4 else {}
    return " ".join(dict.fromkeys("gnd" if n == 0 else letters.get(n, str(n)) for n in nodes))


@dataclass
class CircuitModel:
    bus_names: list[str]
    bus_x: np.ndarray              # engine coordinates
    bus_y: np.ndarray
    bus_defined: np.ndarray        # engine CoordDefined
    bus_kvbase: np.ndarray         # to neutral, as in the engine
    bus_nodes: list[tuple[int, ...]]
    elem_names: list[str]          # full names "Class.name" as the engine reports them
    elem_specs: list[tuple[str, ...]]   # terminal bus specs (with node lists)
    elem_phases: np.ndarray
    elem_enabled: np.ndarray
    elem_open: list[tuple[int, ...]]
    bus_index: dict[str, int] = field(default_factory=dict)
    elem_index: dict[str, int] = field(default_factory=dict)
    elem_class: list[str] = field(default_factory=list)
    elem_buses: list[tuple[int, ...]] = field(default_factory=list)   # bus index per terminal (-1 = virtual)
    branch_elem: np.ndarray = field(default_factory=lambda: np.empty(0, np.int64))
    branch_b1: np.ndarray = field(default_factory=lambda: np.empty(0, np.int64))
    branch_b2: np.ndarray = field(default_factory=lambda: np.empty(0, np.int64))
    shunt_elem: np.ndarray = field(default_factory=lambda: np.empty(0, np.int64))
    shunt_bus: np.ndarray = field(default_factory=lambda: np.empty(0, np.int64))
    virtual_buses: list[str] = field(default_factory=list)  # referenced only by disabled elements
    elem_role: np.ndarray = field(default_factory=lambda: np.empty(0, np.int8))
    elem_ends: np.ndarray = field(default_factory=lambda: np.empty((0, 3), np.int64))  # distinct buses, last repeated
    elem_nbus: np.ndarray = field(default_factory=lambda: np.empty(0, np.int64))       # number of distinct buses
    elem_switch: np.ndarray = field(default_factory=lambda: np.empty(0, bool))         # Line with switch=yes
    elem_target: dict[int, int] = field(default_factory=dict)                          # control/meter -> element
    elem_conns: dict[int, tuple[str, ...]] = field(default_factory=dict)               # wye/delta of windings

    @classmethod
    def from_topology(cls, t: dict) -> "CircuitModel":
        elems = t.get("elements", [])
        m = cls(
            list(t.get("bus_names", [])), np.asarray(t.get("bus_x", [])), np.asarray(t.get("bus_y", [])),
            np.asarray(t.get("bus_defined", []), dtype=np.int8), np.asarray(t.get("bus_kvbase", [])),
            list(t.get("bus_nodes", [])),
            [e[0] for e in elems], [tuple(e[1]) for e in elems],
            np.array([e[2] for e in elems], dtype=np.int32), np.array([e[3] for e in elems], dtype=np.int8),
            [tuple(e[4]) for e in elems],
        )
        m._index()
        m.elem_switch = np.zeros(len(elems), bool)
        m.elem_switch[t.get("switches", [])] = True
        m.elem_conns = dict(t.get("conns", {}))
        for i, name in t.get("targets", []):
            j = m.elem_index.get(name.lower())
            if j is not None and j != i:
                m.elem_target[i] = j
                m.elem_role[i] = ATTACHED
        return m

    def _index(self) -> None:
        self.bus_index = {b.lower(): i for i, b in enumerate(self.bus_names)}
        self.bus_kv = np.asarray(self.bus_kvbase, float) * 3 ** 0.5             # between lines, as in ``Set VoltageBases``
        self.elem_index = {e.lower(): i for i, e in enumerate(self.elem_names)}
        self.elem_class = [e.split(".", 1)[0] for e in self.elem_names]
        virtual: dict[str, int] = {}
        be, b1, b2, se, sb = [], [], [], [], []
        self.elem_buses = []
        role, ends, nbus = [], [], []
        for i, specs in enumerate(self.elem_specs):
            idx = []
            for s in specs:
                name = bus_of(s)
                j = self.bus_index.get(name, -1)
                if j < 0 and name:
                    virtual.setdefault(name, len(virtual))
                idx.append(j)
            self.elem_buses.append(tuple(idx))
            distinct = [j for j in dict.fromkeys(idx) if j >= 0]
            nbus.append(len(distinct))
            if len(distinct) >= 2:
                role.append(LINE if self.elem_class[i].lower() == "line" else SERIES)
                ends.append((distinct[0], distinct[1], distinct[2] if len(distinct) > 2 else distinct[1]))
                for j in distinct[1:]:       # N-terminal elements: one edge per extra terminal bus
                    be.append(i), b1.append(distinct[0]), b2.append(j)
            elif len(distinct) == 1:
                role.append(SHUNT)
                ends.append((distinct[0],) * 3)
                se.append(i), sb.append(distinct[0])
            else:
                role.append(NO_ROLE)
                ends.append((-1, -1, -1))
        self.branch_elem, self.branch_b1, self.branch_b2 = (np.array(a, dtype=np.int64) for a in (be, b1, b2))
        self.shunt_elem, self.shunt_bus = np.array(se, dtype=np.int64), np.array(sb, dtype=np.int64)
        self.virtual_buses = list(virtual)
        self.elem_role = np.array(role, dtype=np.int8)
        self.elem_ends = np.array(ends, dtype=np.int64).reshape(-1, 3)
        self.elem_nbus = np.array(nbus, dtype=np.int64)
        self.elem_switch = np.zeros(len(role), bool)

    @property
    def n_buses(self) -> int:
        return len(self.bus_names)

    def source_buses(self) -> list[int]:
        out = []
        for i, c in enumerate(self.elem_class):
            if c.lower() in ("vsource", "isource") and self.elem_buses[i] and self.elem_buses[i][0] >= 0:
                out.append(self.elem_buses[i][0])
        return out

    def elements_at_bus(self, bus: int) -> list[int]:
        return [i for i, bs in enumerate(self.elem_buses) if bus in bs]
