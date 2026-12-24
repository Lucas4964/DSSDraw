"""A file of cables (CSV) for the WireData of any circuit.

The first line names the columns, in any order: ``name`` and properties of WireData.  Other columns
(``type``, the manufacturer...) are only shown.

OpenDSS says nothing of a unit it does not know, which counts as none, nor of "0,2", which counts as 0.
Without the unit of the resistance, a line gets ohms per metre, and one whose cable has no resistance or
no size stops the solution with an access violation.  So each row is checked here, before it is used.
"""

from __future__ import annotations

import csv
import string
from dataclasses import dataclass

from ..schema.model import ClassInfo
from .planner import Create, valid_name
from .tables import number

CLASS = "WireData"
_NAMES = ("name", "nome")
_UNITS = ("runits", "gmrunits", "radunits")
_SIZES = ("diam", "radius", "gmrac")
# Not the letters with an accent: for OpenDSS, those in capitals make another name.
_CAPITALS = str.maketrans(string.ascii_lowercase, string.ascii_uppercase)


@dataclass
class Cable:
    line: int                                       # in the file
    name: str
    cells: list[str]                                # as the file has them, one for each column
    props: tuple[tuple[str, str], ...] = ()         # as OpenDSS takes them
    problem: tuple[str, str] | None = None          # (what, about); see ``check``


@dataclass
class CableFile:
    columns: list[str]                              # the properties, written as OpenDSS does
    name_column: int
    others: list[str]                               # columns that are not of OpenDSS
    cables: list[Cable]


def capitals(name: str) -> str:
    """A name as this program shows and writes it: for OpenDSS it is the same one."""
    return name.translate(_CAPITALS)


def typed(name: str) -> str:
    """The name that somebody wrote in a file or in a field: OpenDSS ends one at a space."""
    return capitals("_".join(name.split()))


def rows_of(text: str) -> list[tuple[int, list[str]]]:
    """The cells of a CSV file and the line where each row is, without the blank ones."""
    lines = text.splitlines()
    head = next((ln for ln in lines if ln.strip()), "")
    sep = next((s for s in ";\t" if s in head), ",")
    rows, reader = [], csv.reader(lines, delimiter=sep)
    for row in reader:
        cells = [c.strip() for c in row]
        if any(cells):
            rows.append((reader.line_num, cells))
    return rows


def read(text: str, ci: ClassInfo) -> CableFile:
    """The cables of a file.  ValueError: it has no column for the name."""
    rows = rows_of(text)
    heads = rows[0][1] if rows else []
    at = next((k for k, h in enumerate(heads) if h.lower() in _NAMES), None)
    if at is None:
        raise ValueError("name")
    known = {p.name.lower(): p.name for p in ci.properties if p.name.lower() != "like"}
    columns = [known.get(h.lower(), h) for h in heads]
    out = CableFile(columns, at, [h for k, h in enumerate(heads) if h and k != at and h.lower() not in known], [])
    seen: dict[str, int] = {}
    for line, cells in rows[1:]:
        extra = any(cells[len(heads):])
        cells = (cells + [""] * len(heads))[:len(heads)]
        c = Cable(line, typed(cells[at]), cells)
        c.problem = ("cells", "") if extra else check(c, columns, ci, seen)
        seen.setdefault(c.name.lower(), line)
        out.cables.append(c)
    return out


def check(c: Cable, columns: list[str], ci: ClassInfo, seen: dict[str, int]) -> tuple[str, str] | None:
    """Fill in ``c.props``, in the order of OpenDSS; what is wrong with the cable, if anything."""
    if not c.name:
        return "no name", ""
    if not valid_name(c.name):
        return "name", c.name
    if c.name.lower() in seen:
        return "twice", str(seen[c.name.lower()])
    props: dict[str, str] = {}
    for p in ci.properties:
        low = p.name.lower()
        cells = [v for h, v in zip(columns, c.cells) if h.lower() == low and v]
        if low == "like" or not cells:
            continue
        if len(cells) > 1:
            return "column twice", p.name
        if low in _UNITS:
            value = next((u for u in p.enum if u.lower() == cells[0].lower()), None)
            if cells[0].lower() == "none":                             # the same as nothing: see below
                continue
            if value is None:
                return "unit", f"{p.name}: {cells[0]}"
        elif low == "ratings":
            values = [number(v) for v in cells[0].strip("[]()").split()]
            if None in values:
                return "number", f"{p.name}: {cells[0]}"
            value = f"[{' '.join(values)}]"
        else:
            value = number(cells[0])
            if value is None or float(value) <= 0:
                return "number", f"{p.name}: {cells[0]}"
        props[low] = value
        c.props += ((p.name, value),)
    if "rac" not in props and "rdc" not in props:
        return "resistance", ""
    if "runits" not in props:
        return "no unit", "Runits"
    if not any(s in props for s in _SIZES):
        return "size", ""
    if "radunits" not in props and "gmrunits" not in props:             # (one of them is enough for OpenDSS)
        return "no unit", "GMRunits" if "gmrac" in props else "radunits"
    if "diam" in props and "radius" in props and abs(float(props["diam"]) / 2 / float(props["radius"]) - 1) > 0.01:
        return "two sizes", ""
    return None


def intents(cables: list[Cable], existing: set[str]) -> list[Create]:
    """What puts them in the circuit.  Those of ``existing`` (small letters) take the place of the ones there."""
    return [Create(CLASS, c.name, c.props, instead=c.name.lower() in existing) for c in cables]
