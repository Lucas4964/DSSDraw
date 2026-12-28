"""How the cables of an overhead line are arranged: which cable, on which phase, and where.

OpenDSS makes the matrices of a LineCode from it.  The circuit gets the LineCode and also the LineGeometry
that it came from, which is where the program reads the arrangement again.  A CSV file takes it to other
circuits, with one row for each cable: ``name;cable;phase;x;y``, in metres.

OpenDSS says nothing if the neutral is among the first ``nphases`` conductors of a LineGeometry, and counts it
as a phase: here the phases always go first, in the order A, B, C.  Two cables in the same place, or one that
is not above the ground, give an error, and to read the matrices after it stops the engine: that is checked
before OpenDSS is asked.
"""

from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass
from typing import NamedTuple

from .cables import CLASS, Cable, capitals, rows_of, typed
from .planner import Create, valid_name
from .session import ProjectSession
from .tables import fmt, matrix, number, triangle

LETTERS = "ABCN"
EARTH = ("Carson", "FullCarson", "Deri")
METRES = {"mi": 1609.344, "miles": 1609.344, "kft": 304.8, "km": 1000.0, "m": 1.0, "meter": 1.0, "ft": 0.3048, "in": 0.0254,
          "cm": 0.01, "mm": 0.001}
SAME = 1e-4                                         # matrices this near, of their largest number, are the same ones

_WIRE = ("Rdc", "Rac", "Runits", "GMRac", "GMRunits", "radius", "radunits", "normamps", "emergamps", "Capradius")
_COLUMNS = {"name": "name", "nome": "name", "cable": "cable", "cabo": "cable", "phase": "phase", "fase": "phase", "x": "x",
            "y": "y", "reduce": "reduce"}

Matrices = tuple[list[list[str]], ...]              # R and X in ohms per km, C in nF per km; each one whole


@dataclass(frozen=True)
class Conductor:
    """What a row of the table has, "" where nothing was given; metres, with a decimal point."""
    cable: str = ""
    phase: str = ""                                 # one of LETTERS; N also for messenger and shield wires
    x: str = ""
    y: str = ""                                     # above the ground


@dataclass(frozen=True)
class Arrangement:
    name: str
    conductors: tuple[Conductor, ...]
    reduce: bool = True                             # the neutral counts, but the LineCode only has the phases
    order: str = LETTERS                            # of the phases, for a line on the nodes 3.2; the neutral is the last one

    def ordered(self) -> list[Conductor]:
        """As OpenDSS wants them."""
        return sorted(self.conductors, key=lambda c: self.order.index(c.phase))

    @property
    def phases(self) -> str:
        """The conductors of the LineCode, in its order."""
        return "".join(c.phase for c in self.ordered() if c.phase != "N" or not self.reduce)


@dataclass(frozen=True)
class Wire:
    """A cable to choose: one of the circuit, or of the file of cables."""
    name: str
    props: tuple[tuple[str, str], ...]              # as OpenDSS takes them
    here: bool                                      # the circuit has it

    def _value(self, prop: str) -> float:
        return next((float(v) for p, v in self.props if p.lower() == prop), 0.0)

    def _metres(self, *units: str) -> float:
        """The first of these units that is given; OpenDSS counts one that is not as metres."""
        return next((METRES.get(v.lower(), 1.0) for u in units for p, v in self.props if p.lower() == u), 1.0)

    @property
    def ohm_km(self) -> float:
        return (self._value("rac") or 1.02 * self._value("rdc")) * 1000 / self._metres("runits")

    @property
    def radius(self) -> float:
        """In metres."""
        size = self._value("radius") or self._value("diam") / 2
        return size * self._metres("radunits", "gmrunits") or self._value("gmrac") / 0.7788 * self._metres("gmrunits", "radunits")

    @property
    def amps(self) -> tuple[float, float]:
        """The current that it carries, and the one in an emergency; 0: nobody said it."""
        normal, emergency = self._value("normamps"), self._value("emergamps")
        return normal or emergency / 1.5, emergency or 1.5 * normal


class Problem(NamedTuple):
    row: int                                        # -1: of all of them
    column: int                                     # as in ``Conductor``
    what: str
    about: str = ""


# --------------------------------------------------------------- the circuit
class Code(NamedTuple):
    """A LineCode.  ``free``: r1, x1, r0 and x0 give it, and a line takes them for any number of phases, if it says how many
    after the LineCode.  (Of one for a single phase OpenDSS only takes r1 and x1.)"""
    name: str
    conductors: int
    unit: str
    free: bool = False


Codes = dict[str, Code]                             # those of the circuit, by name in small letters


def line_codes(s: ProjectSession) -> Codes:
    """(session thread)"""
    return {n.lower(): Code(capitals(n), int(v[0]), v[1].lower(), int(v[0]) > 1 and number(v[2]) is not None)
            for n, v in s.engine.call("class_values", "LineCode", ("nphases", "units", "r1")).items()}


@dataclass(frozen=True)
class Known:
    """What the circuit has for its lines.  The keys are names in small letters."""
    frequency: str
    wires: dict[str, Wire]
    codes: Codes
    geometries: dict[str, tuple[str, int, bool]]    # name, conductors of a line with it, can be shown in the table


def read_circuit(s: ProjectSession) -> Known:
    """(session thread)"""
    ask = s.engine.call
    wires = {}
    for name, values in ask("class_values", CLASS, _WIRE).items():
        props = tuple((p, v) for p, v in zip(_WIRE, values) if v and v != "-1")       # (-1: it was not given)
        wires[name.lower()] = Wire(capitals(name), props, True)
    geometries = {}
    for name, (total, phases, reduce, names) in ask("class_values", "LineGeometry",
                                                    ("nconds", "nphases", "reduce", "conductors")).items():
        total, phases, reduced = int(total), int(phases), reduce[:1].lower() in ("y", "t")
        used = names.strip("[] ").lower().split()
        simple = phases <= 3 and (reduced or total <= phases + 1) or phases == total == 4
        geometries[name.lower()] = (capitals(name), phases if reduced else total,
                                    simple and len(used) == total and set(used) <= set(wires))
    return Known(number(ask("command", "Get DefaultBaseFrequency").result or "") or "60", wires, line_codes(s), geometries)


class Opened(NamedTuple):
    """An arrangement of the circuit, and what its LineCode says."""
    arrangement: Arrangement
    rho: str = ""
    frequency: str = ""
    matrices: Matrices | None = None                # None: there is no LineCode with this name


def open_one(s: ProjectSession, name: str) -> Opened | None:
    """(session thread)  OpenDSS keeps the order of the phases, not which ones they are: A and C come back as A and B."""
    got = s.engine.call("line_geometry", name)
    if got is None:
        return None
    n, phases = int(got["nphases"]), min(int(got["nphases"]), 3)
    rows = [Conductor(capitals(wire), LETTERS[k] if k < phases else "N",
                      *(fmt(float(f"{float(v) * METRES.get(unit.lower(), 1.0):.6g}")) for v in (x, h)))
            for k, (wire, x, h, unit) in enumerate(got["conductors"])]
    reduced = len(rows) == phases or n < len(rows) and got["reduce"][:1].lower() in ("y", "t")
    found = Opened(Arrangement(capitals(name), tuple(rows), reduced))
    code = s.engine.call("object_properties", "LineCode", name)
    if code is None:
        return found
    said = {p.lower(): v for p, v in zip(code["names"], code["values"])}
    per_km = 1000 / METRES.get(said["units"].lower(), 1000.0)
    r, x, c = ([[fmt(float(v) * per_km) for v in row] for row in matrix(said[p])] for p in ("rmatrix", "xmatrix", "cmatrix"))
    return found._replace(rho=said["rho"], frequency=said["basefreq"], matrices=(r, x, c))


def wires_with(known: Known, found: list[Cable]) -> dict[str, Wire]:
    """The cables to choose from: those of the circuit, and then the others of a file."""
    more = {c.name.lower(): Wire(c.name, c.props, False) for c in found if not c.problem}
    return known.wires | {k: w for k, w in more.items() if k not in known.wires}


# ------------------------------------------------------------------ checking
def check(a: Arrangement, wires: dict[str, Wire]) -> Problem | None:
    """The first thing that is wrong or missing."""
    seen: list[tuple[Conductor, Wire]] = []
    for k, c in enumerate(a.conductors):
        wire = wires.get(c.cable.lower())
        if wire is None:
            return Problem(k, 0, "cable" if c.cable else "no cable", c.cable)
        if not wire.ohm_km or not wire.radius:
            return Problem(k, 0, "useless", c.cable)
        if not c.phase:
            return Problem(k, 1, "no phase")
        twice = next((r for r, (other, _w) in enumerate(seen, 1) if c.phase == other.phase != "N"), 0)
        if twice:
            return Problem(k, 1, "phase twice", str(twice))
        for column, (what, value) in enumerate((("X", c.x), ("Y", c.y)), 2):
            if not value:
                return Problem(k, column, "no place", what)
        if float(c.y) <= 0:
            return Problem(k, 3, "ground")
        for r, (other, w) in enumerate(seen, 1):
            if math.dist((float(c.x), float(c.y)), (float(other.x), float(other.y))) < wire.radius + w.radius:
                return Problem(k, 2, "same place", str(r))
        seen.append((c, wire))
    if not any(c.phase != "N" for c in a.conductors):
        return Problem(-1, 1, "no phases" if a.conductors else "nothing")
    if not a.reduce and sum(c.phase == "N" for c in a.conductors) > 1:
        return Problem(-1, 1, "neutrals")
    return None


def clash(a: Arrangement, known: Known) -> Problem | None:
    """Why it cannot have this name: none, or one of something else that the lines of the circuit use."""
    if not a.name:
        return Problem(-1, -1, "no name")
    if not valid_name(a.name):
        return Problem(-1, -1, "name", a.name)
    n, low = len(a.phases), a.name.lower()
    _name, conductors, unit, _free = known.codes.get(low, Code("", n, "km"))
    if conductors != n or known.geometries.get(low, ("", n))[1] != n:
        return Problem(-1, -1, "other phases", str(conductors if conductors != n else known.geometries[low][1]))
    if unit != "km":                                 # a line without a unit counts its length in the one of the LineCode
        return Problem(-1, -1, "other unit", unit)
    return None


# --------------------------------------------------------------- calculating
def _geometry(a: Arrangement, names: list[str]) -> tuple[tuple[str, str], ...]:
    rows = a.ordered()
    out = [("nconds", str(len(rows))), ("nphases", str(sum(c.phase != "N" for c in rows)))]
    for k, (c, name) in enumerate(zip(rows, names), 1):
        out += [("cond", str(k)), ("wire", name), ("x", c.x), ("h", c.y), ("units", "m")]
    return (*out, ("reduce", "yes" if a.reduce else "no"))


def _said(props) -> str:
    return " ".join(f"{p}={v}" for p, v in props)


def commands(a: Arrangement, wires: dict[str, Wire], frequency: str, rho: str, earth: str) -> list[str]:
    """For an OpenDSS of its own: a line of 1 km with these cables.  Its last three answers are the matrices."""
    names = [c.cable.lower() for c in a.ordered()]
    own = {n: f"w{k}" for k, n in enumerate(dict.fromkeys(names))}
    return ["clear", f"set defaultbasefrequency={frequency}", "new circuit.x", f"set earthmodel={earth}",
            *(f"new wiredata.{w} {_said(wires[n].props)}" for n, w in own.items()),
            f"new linegeometry.g {_said(_geometry(a, [own[n] for n in names]))}",
            f"new line.l bus1=sourcebus bus2=b geometry=g length=1 units=km rho={rho}",
            "solve", "? line.l.rmatrix", "? line.l.xmatrix", "? line.l.cmatrix"]


def matrices(answers: list) -> Matrices:
    """What OpenDSS answered to :func:`commands`.  ValueError: why there are none."""
    if answers[-1].error_code:
        raise ValueError(" ".join(answers[-1].error_text.split()))
    out = tuple(matrix(r.result) for r in answers[-3:])
    if None in out:
        raise ValueError(answers[-3].result)
    return out


def apart(a: Matrices, b: Matrices) -> float:
    """How far two sets of matrices are, as a part of the largest number of each."""
    if [len(m) for m in a] != [len(m) for m in b]:
        return math.inf
    out = 0.0
    for m, n in zip(a, b):
        pairs = [(float(x), float(y)) for r, q in zip(m, n) for x, y in zip(r, q)]
        out = max(out, max(abs(x - y) for x, y in pairs) / max(max(abs(x) for x, _y in pairs), 1e-12))
    return out


def amps(a: Arrangement, wires: dict[str, Wire]) -> tuple[str, str]:
    """The current of the line, and the one in an emergency: those of its weakest phase.  0, which is unknown for
    OpenDSS, if a cable does not say them."""
    found = [wires[c.cable.lower()].amps for c in a.conductors if c.phase != "N"]
    return tuple(fmt(min(f[k] for f in found)) for k in (0, 1))


# ------------------------------------------------------------- to the circuit
def intents(a: Arrangement, wires: dict[str, Wire], m: Matrices, frequency: str, rho: str, known: Known,
            geometry: bool = True) -> list[Create]:
    """What puts it in the circuit: the cables that are not there, the LineGeometry and the LineCode.
    ``geometry``: False if the circuit has it as it is here, maybe written in other units."""
    rows = a.ordered()
    used = {c.cable.lower(): wires[c.cable.lower()] for c in rows}
    normal, emergency = amps(a, wires)
    current = (("normamps", normal), ("emergamps", emergency))
    code = (("nphases", str(len(a.phases))), ("units", "km"), ("baseFreq", frequency), ("rho", rho),
            *((p, f"[{triangle(v)}]") for p, v in zip(("rmatrix", "xmatrix", "cmatrix"), m)), *current)
    low = a.name.lower()
    out = [Create(CLASS, w.name, w.props) for w in used.values() if not w.here]
    if geometry:
        out.append(Create("LineGeometry", a.name, _geometry(a, [used[c.cable.lower()].name for c in rows]) + current,
                          instead=low in known.geometries))
    return [*out, Create("LineCode", a.name, code, instead=low in known.codes)]


# ------------------------------------------------------------------ the file
def read(text: str) -> Arrangement:
    """The arrangement of a file.  ValueError(what, about, line) tells what is wrong with it."""
    rows = rows_of(text)
    heads = [_COLUMNS.get(h.lower(), "") for h in rows[0][1]] if rows else []
    missing = [c for c in ("cable", "phase", "x", "y") if c not in heads]
    if missing:
        raise ValueError("columns", ", ".join(missing), 1)
    names, out, reduce = {}, [], True
    for line, cells in rows[1:]:
        row = dict(zip(heads, cells))
        phase = row["phase"].upper() if "phase" in row else ""
        if phase and phase not in tuple(LETTERS):
            raise ValueError("phase", phase, line)
        place = []
        for c in ("x", "y"):
            value = row.get(c, "")
            place.append(number(value) if value else "")
            if place[-1] is None:
                raise ValueError("number", value, line)
        names.setdefault(typed(row.get("name", "")), line)
        reduce &= row.get("reduce", "")[:1].lower() not in ("n", "f", "0")
        out.append(Conductor(typed(row["cable"]), phase, *place))
    names.pop("", None)
    if len(names) > 1:
        raise ValueError("two", ", ".join(list(names)[:2]), list(names.values())[1])
    if not out:
        raise ValueError("empty", "", 1)
    return Arrangement(next(iter(names), ""), tuple(out), reduce)


def write(a: Arrangement) -> bytes:
    """The file, as Excel opens it where the decimal sign is a comma."""
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\r\n")
    w.writerow(["name", "cable", "phase", "x", "y"] + ["reduce"] * (not a.reduce))
    for c in a.conductors:
        w.writerow([a.name, c.cable, c.phase, c.x.replace(".", ","), c.y.replace(".", ",")] + ["no"] * (not a.reduce))
    text = out.getvalue()
    return text.encode("ascii" if text.isascii() else "utf-8-sig")
