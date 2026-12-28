"""Where the conductors of a line are, without saying which cables: the geometries that one chooses for the lines.

For OpenDSS each one is a LineSpacing.  With a cable, and on the phases of a line, it gives an arrangement
(:mod:`.arrangement`), and from it come a LineCode and the LineGeometry of the same name.  The name tells later what
the line was made of: ``N1-336_CA_NEXANS-BC`` is the cable 336_CA_NEXANS in the places B and C of the geometry N1, and
``N1-336_CA_NEXANS+1/0_CA_NEXANS-BC`` has another cable in the neutral.  The lines that are alike share it.

Each set of phases is calculated by itself.  The R and X of the phases B and C are a part of those of A, B and C, but
the C is not: it would be 11% apart, and up to 31% with one phase.

A LineSpacing keeps the order of its phases, not which ones they are.  One with three has A, B and C; one with fewer is
for any line with as many phases.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Callable, Container, Iterable, Mapping
from dataclasses import replace
from typing import NamedTuple

from ..model.circuit import nodes_of
from . import arrangement as arr
from .arrangement import LETTERS, METRES, Arrangement, Conductor
from .cables import Cable, capitals, rows_of, typed
from .connection import letters_of
from .planner import Create, Delete, EditPlanner, PlanError, SetProperty, Unset
from .renaming import Rename
from .session import ProjectSession
from .tables import fmt, number, numbers
from .writers import TOKEN

CLASS = "LineSpacing"
RHO, EARTH = "100", arr.EARTH[0]                    # of the LineCodes that are made here: the ones the other window begins with
# An impedance that the line has of its own: OpenDSS would go on with it and say nothing (r1...), or the line would have two
OWN = ("r1", "x1", "r0", "x0", "C1", "C0", "B1", "B0", "rmatrix", "xmatrix", "cmatrix", "geometry", "spacing", "wires",
       "cncables", "tscables", "conductors")
_AMPS = ("normamps", "emergamps")
_ANY = arr.Wire("any", (("Rac", "1"), ("radius", "0.5"), ("radunits", "mm")), True)       # to check a geometry without cables
_COLUMNS = {"name": "name", "nome": "name", "phase": "phase", "fase": "phase", "x": "x", "y": "y"}

Geometries = dict[str, Arrangement]                 # by name in small letters; their conductors have no cable
Calculate = Callable[[list[list[str]]], list]       # for each ``arrangement.commands``, the matrices or why there are none


class Why(NamedTuple):
    """Why a line does not get the LineCode."""
    what: str
    about: tuple[str, ...] = ()


# --------------------------------------------------------------- the circuit
def read_circuit(s: ProjectSession) -> Geometries:
    """(session thread)  The ones for lines of up to three phases."""
    out = {}
    got = s.engine.call("class_values", CLASS, ("nconds", "nphases", "units", "x", "h"))
    for name, (total, phases, unit, *places) in got.items():
        total, phases, metre = int(total), int(phases), METRES.get(unit.lower(), 1.0)
        x, y = ([fmt(float(f"{float(v) * metre:.6g}")) for v in numbers(p) or ()] for p in places)
        if 1 <= phases <= 3 and phases <= total == len(x) == len(y):
            out[name.lower()] = Arrangement(capitals(name), tuple(
                Conductor("", LETTERS[k] if k < phases else "N", *at) for k, at in enumerate(zip(x, y))))
    return out


def _props(g: Arrangement) -> tuple[tuple[str, str], ...]:
    """All of them, always: OpenDSS has whatever is in the memory where nobody gave a value."""
    rows = g.ordered()
    return (("nconds", str(len(rows))), ("nphases", str(sum(c.phase != "N" for c in rows))), ("units", "m"),
            ("x", f"[{' '.join(c.x for c in rows)}]"), ("h", f"[{' '.join(c.y for c in rows)}]"))


def check(g: Arrangement) -> arr.Problem | None:
    """The first thing that is wrong or missing in the places."""
    return arr.check(replace(g, conductors=tuple(replace(c, cable=_ANY.name) for c in g.conductors)), {_ANY.name: _ANY})


# ------------------------------------------------- what a line is made of
class Made(NamedTuple):
    geometry: str
    cable: str
    neutral: str                                    # "": the cable of the phases
    letters: str                                    # of the line, in the order of its nodes; N only if it has that conductor

    @property
    def code(self) -> str:
        """The name of the LineCode."""
        return f"{self.geometry}-{self.cable}{'+' * bool(self.neutral)}{self.neutral}-{self.letters}"


class Choice(NamedTuple):
    """What somebody chose for some lines; None: what each one has."""
    geometry: str | None = None
    cable: str | None = None
    neutral: str | None = None


def made_of(code: str, geometries: Geometries, cables: dict[str, str]) -> Made | None:
    """``cables``: the names, by name in small letters."""
    low = code.lower()
    for key, g in geometries.items():
        if not low.startswith(f"{key}-"):
            continue
        middle, _dash, letters = low[len(key) + 1:].rpartition("-")
        if not re.fullmatch("[abc]{1,3}n?", letters) or len(set(letters)) < len(letters):
            continue
        for k in (len(middle), *(k for k, c in enumerate(middle) if c == "+")):
            m = Made(g.name, cables.get(middle[:k], ""), cables.get(middle[k + 1:], ""), letters.upper())
            if m.code.lower() == low:
                return m
    return None


class Line(NamedTuple):
    """What tells the places and the cables of a line, as OpenDSS says it."""
    bus: str
    phases: str
    switch: str = "No"
    code: str = ""

    @property
    def letters(self) -> str:
        """Of its conductors, in the order of its nodes ("BC", "ABCN"); "" if one of them has no place in a geometry."""
        try:
            n = int(float(self.phases))
        except ValueError:                          # (somebody is typing it)
            return ""
        letters = letters_of(nodes_of(self.bus, n)) or ""
        return letters if len(letters) == n and letters.rstrip("N") and "N" not in letters[:-1] else ""


def arranged(g: Arrangement, cable: str, neutral: str, letters: str) -> Arrangement | Why:
    """The cables of a line on these phases ("BC", "ABCN") in the places of a geometry."""
    phases, places = letters.rstrip("N"), [c for c in g.ordered() if c.phase != "N"]
    others, kept = [c for c in g.conductors if c.phase == "N"], letters.endswith("N")
    if len(places) == 3:
        at = {c.phase: c for c in places}
    elif len(places) == len(phases):
        at = dict(zip(sorted(phases), places))
    else:
        return Why("phases", (g.name, str(len(places))))
    if kept and len(others) != 1:
        return Why("neutrals" if others else "no neutral", (g.name,))
    if not others or neutral.lower() == cable.lower():
        neutral = ""
    rows = [replace(at[p], cable=cable, phase=p) for p in phases] + [replace(c, cable=neutral or cable) for c in others]
    return Arrangement(Made(g.name, cable, neutral, letters).code, tuple(rows), not kept, phases + "N")


class Choices:
    """What a line can be made of.  ``cables``: the names of those of the circuit, and of the file.  The keys are names
    in small letters."""

    def __init__(self, geometries: Geometries, cables: dict[str, str], codes: arr.Codes):
        self.geometries, self.cables, self.codes = geometries, cables, codes

    def made_of(self, code: str) -> Made | None:
        return made_of(code, self.geometries, self.cables)

    def common(self, codes: Iterable[str]) -> Choice:
        """What these LineCodes were made of: "" if nobody knows, or for the cable of the phases also in the neutral, and
        None where they are not alike."""
        made = {(self.made_of(c) or ("", "", ""))[:3] for c in set(codes)}
        return Choice(*(one.pop() if len(one) == 1 else None for one in map(set, zip(*made))))

    def of(self, line: Line, choice: Choice, letters: str | None = None) -> Arrangement | Why:
        """The LineCode of this line, on its phases or on these ones."""
        has = self.made_of(line.code) or ("", "", "")
        geometry, cable, neutral = (b if a is None else a for a, b in zip(choice, has))
        letters = line.letters if letters is None else letters
        if line.switch[:1].lower() in ("y", "t"):
            return Why("switch")
        if not letters:
            return Why("nodes", (line.bus, line.phases))
        if not geometry or not cable:
            return Why("no cable" if geometry else "no geometry")
        return self.named(geometry, cable, neutral, letters)

    def named(self, geometry: str, cable: str, neutral: str, letters: str) -> Arrangement | Why:
        if geometry.lower() not in self.geometries:
            return Why("geometry", (geometry,))
        for c in (cable, neutral):
            if c and c.lower() not in self.cables:
                return Why("cable", (c,))
        a = arranged(self.geometries[geometry.lower()], self.cables[cable.lower()], self.cables.get(neutral.lower(), ""), letters)
        if isinstance(a, Why):
            return a
        n = self.codes.get(a.name.lower(), ("", len(letters)))[1]
        return a if n == len(letters) else Why("taken", (a.name, str(n)))


# ------------------------------------------------------------- to the lines
class Stays(NamedTuple):
    """A line, or a LineCode, that is as it was."""
    name: str
    why: Why


class Filled(NamedTuple):
    intents: list
    codes: dict[str, str]                           # the LineCode of each line that has one now
    stays: list[Stays]


class _Codes(Choices):
    """(session thread)  With what it takes to make the ones that are not in the circuit."""

    def __init__(self, s: ProjectSession, found: Iterable[Cable]):
        self.known = arr.read_circuit(s)
        self.wires = arr.wires_with(self.known, list(found))
        super().__init__(read_circuit(s), {low: w.name for low, w in self.wires.items()}, self.known.codes)

    def named(self, geometry: str, cable: str, neutral: str, letters: str) -> Arrangement | Why:
        a = super().named(geometry, cable, neutral, letters)
        if isinstance(a, Why) or (p := arr.check(a, self.wires)) is None:
            return a
        return Why(p.what, (a.conductors[p.row].cable if p.what == "useless" else geometry,))

    def has(self, a: Arrangement) -> bool:
        return a.name.lower() in self.codes

    def unit(self, code: str) -> str:
        return self.codes.get(code.lower(), ("", 0, "none"))[2]

    def current(self, a: Arrangement) -> bool:
        """Whether its cables say one."""
        return float(arr.amps(a, self.wires)[0]) > 0

    def make(self, wanted: list[tuple[Arrangement, str]], calculate: Calculate) -> tuple[list[Create], dict[str, Why]]:
        """``wanted``: each with the resistivity of its soil.  What puts them in the circuit, and why some are not there."""
        cases = [arr.commands(a, self.wires, self.known.frequency, rho, EARTH) for a, rho in wanted]
        out, failed = [], {}
        for (a, rho), m in zip(wanted, calculate(cases) if cases else ()):
            if isinstance(m, str):
                failed[a.name.lower()] = Why("engine", (m,))
                continue
            out += arr.intents(a, self.wires, m, self.known.frequency, rho, self.known)
            for low in {c.cable.lower() for c in a.conductors}:                  # the next ones find it there
                self.wires[low] = replace(self.wires[low], here=True)
        return out, failed


def own(planner: EditPlanner, line: str, current: bool = False, but: Container[str] = ()) -> list[Unset]:
    """What takes out of the script the impedance that a line has of its own, and its ``current``.  ``but``: what stays, in
    small letters.  PlanError if the script does not say it in a way that can be taken out."""
    props = tuple(p for p in OWN + _AMPS * current if p.lower() not in but and planner.writers.writers(f"Line.{line}", p))
    out = [Unset("Line", line, props)] * bool(props)
    for it in out:
        planner.plan(it)
    return out


def _unit(planner: EditPlanner, line: str, unit: str, of_code: str) -> str:
    """The unit to write for the length to go on being the same; "" if the line says one."""
    w = planner.writers.last(f"Line.{line}", "units")
    if w is not None and w.kind == TOKEN and unit == "none":       # it is written, and the impedance of the line had undone it
        unit = planner.doc.tokens(planner.doc.statements[w.stmt])[w.tok].value.lower()
    return "" if unit not in ("", "none") else of_code if of_code not in ("", "none") else "km"


def fill(s: ProjectSession, lines: dict[str, str | None], choice: Choice, found: Iterable[Cable],
         calculate: Calculate, said: Mapping[str, str] | None = None) -> Filled:
    """(session thread)  Give these lines the LineCode of a geometry and a cable, on the phases of each one.

    ``lines``: by name, the letters that each one is going to have ("BC"), or None for the ones it has.  ``found``: the
    cables of the file, for the ones that the circuit does not have.  A LineCode that is in the circuit is taken as it
    is.  The lines lose the impedance of their own, and the current if the cable says one.  ``said``: what the same edit
    writes in all of them, by property in small letters; it goes after these intents."""
    codes, planner, said = _Codes(s, found), s.planner(), said or {}
    asked = "bus1", "phases", "switch", "linecode", "units"
    now = {line: [said.get(p, v) for p, v in zip(asked, values)]
           for line, values in s.engine.call("class_values", "Line", asked, tuple(lines)).items()}
    of: dict[str, tuple[Arrangement, list[Unset]]] = {}
    new: dict[str, Arrangement] = {}
    stays: list[Stays] = []
    for line, letters in lines.items():
        if line not in now:
            raise PlanError(f"Line.{line} does not exist")
        a = codes.of(Line(*now[line][:4]), choice, letters)
        if not isinstance(a, Why):
            try:
                of[line] = a, own(planner, line, codes.current(a), said)
                if not codes.has(a):
                    new[a.name.lower()] = a
                continue
            except PlanError as e:
                a = Why("own", (str(e),))
        stays.append(Stays(line, a))
    intents, failed = codes.make([(a, RHO) for a in new.values()], calculate)
    for line, (a, unset) in of.items():
        code, unit = now[line][3:]
        if a.name.lower() in failed:
            stays.append(Stays(line, failed[a.name.lower()]))
            continue
        if unset or code.lower() != a.name.lower():
            intents += [*unset, SetProperty("Line", line, "linecode", a.name)]
        if to := _unit(planner, line, unit.lower(), codes.unit(code)):
            intents.append(SetProperty("Line", line, "units", to))
    left = {x.name for x in stays}
    return Filled(intents, {line: a.name for line, (a, _u) in of.items() if line not in left}, stays)


def for_new(s: ProjectSession, letters: str, choice: Choice, found: Iterable[Cable], calculate: Calculate) -> \
        tuple[list[Create], tuple[tuple[str, str], ...], Why | None]:
    """(session thread)  For a line that is being drawn on these phases: what goes in the circuit before it, its
    properties, and why there are none."""
    codes = _Codes(s, found)
    a = codes.of(Line("", ""), choice, letters)
    if isinstance(a, Why):
        return [], (), a
    made, failed = ([], {}) if codes.has(a) else codes.make([(a, RHO)], calculate)
    if failed:
        return [], (), failed[a.name.lower()]
    unit = codes.unit(a.name) if codes.has(a) else "km"             # (its length is in the one of the LineCode)
    return made, (("linecode", a.name),) + (("units", unit),) * (unit not in ("", "none")), None


# ---------------------------------------------------------- the geometries
def changes(s: ProjectSession, edited: list[tuple[str, Arrangement]], calculate: Calculate) -> tuple[list, list[Stays]]:
    """(session thread)  What makes the geometries of the circuit be these ones, each with the name that it had ("": it
    is new).  The LineCodes made of one that changes are made again, each with its soil, and take its name if it has
    another; the ones that cannot be are told."""
    codes = _Codes(s, ())
    was = {old.lower() for old, _g in edited}
    edited = [(old or g.name if g.name.lower() not in was else old, g) for old, g in edited]      # deleted, and here again
    was = {old.lower() for old, _g in edited}
    intents: list = [Delete(CLASS, g.name) for low, g in codes.geometries.items() if low not in was]
    names, again, stays = [], [], []
    derived = [(name, m) for name, _n, _unit in codes.known.codes.values()
               if (m := codes.made_of(name)) is not None]
    for old, g in edited:
        before = codes.geometries.get(old.lower())
        if before is None:
            intents.append(Create(CLASS, g.name, _props(g)))
            continue
        if g.ordered() != before.ordered():
            intents.append(Create(CLASS, before.name, _props(g), instead=True))
        for name, m in derived:
            if m.geometry != before.name:
                continue
            a, b = (arranged(replace(x, name=before.name), m.cable, m.neutral, m.letters) for x in (g, before))
            if isinstance(a, Why):
                stays.append(Stays(name, a._replace(about=(g.name, *a.about[1:]))))
            elif isinstance(b, Why) or a.ordered() != b.ordered():
                again.append((replace(a, name=name), s.property_value("LineCode", name, "rho") or RHO))
            if g.name != before.name:
                new, there = m._replace(geometry=g.name).code, {"LineCode": codes.known.codes, "LineGeometry": codes.known.geometries}
                if any(new.lower() in names_of for names_of in there.values()):
                    stays.append(Stays(name, Why("name", (new,))))
                else:
                    names += [Rename(cls, name, new) for cls, names_of in there.items() if name.lower() in names_of]
        if g.name != before.name:
            names.append(Rename(CLASS, before.name, g.name))
    made, failed = codes.make(again, calculate)
    return intents + made + names, stays + [Stays(name, why) for name, why in failed.items()]


# ------------------------------------------------------------------ the file
def read(text: str) -> list[Arrangement]:
    """The geometries of a file: ``name;phase;x;y``, in metres, with a row for each conductor; a row without a name is
    of the one above.  Other columns are not looked at.  ValueError(what, about, line) tells what is wrong with it."""
    rows = rows_of(text)
    heads = [_COLUMNS.get(h.lower(), "") for h in rows[0][1]] if rows else []
    if missing := [c for c in ("name", "phase", "x", "y") if c not in heads]:
        raise ValueError("columns", ", ".join(missing), 1)
    out: dict[str, tuple[str, list[Conductor]]] = {}
    name = ""
    for line, cells in rows[1:]:
        row = {h: c for h, c in zip(heads, cells) if h}
        name, phase, place = typed(row.get("name", "")) or name, row.get("phase", "").upper(), []
        for c in ("x", "y"):
            value = row.get(c, "")
            place.append(number(value) if value else "")
            if place[-1] is None:
                raise ValueError("number", value, line)
        if place == ["", ""]:
            continue
        if not name:
            raise ValueError("no name", "", line)
        if phase not in tuple(LETTERS):
            raise ValueError("phase", phase, line)
        g = Arrangement(name, (*out.get(name.lower(), (name, []))[1], Conductor("", phase, *place)))
        if (p := check(g)) is not None and p.what != "no phases":            # (the rows of its phases may come later)
            raise ValueError(p.what, p.about, line)
        out.setdefault(name.lower(), (name, []))[1].append(g.conductors[-1])
    if not out:
        raise ValueError("empty", "", 1)
    return [Arrangement(n, tuple(conductors)) for n, conductors in out.values()]


def write(geometries: Iterable[Arrangement]) -> bytes:
    """The file, as Excel opens it where the decimal sign is a comma."""
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\r\n")
    w.writerow(["name", "phase", "x", "y"])
    for g in geometries:
        w.writerows([g.name, c.phase, c.x.replace(".", ","), c.y.replace(".", ",")] for c in g.conductors)
    text = out.getvalue()
    return text.encode("ascii" if text.isascii() else "utf-8-sig")
