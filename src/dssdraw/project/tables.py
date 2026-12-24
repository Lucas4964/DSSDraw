"""Curves and matrices as tables: what the grid shows, and the edits it makes.

The engine shows lists with 6 digits, so the values come from the script (or the file
it names) whenever that is what the engine uses; the engine's own text is the fallback.
Which properties form a table is curated (``[[table]]`` in ``properties.toml``).

Texts stay texts: a number nobody touched is written back exactly as it was.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..engine.queries import TOO_LONG
from ..schema import curated
from .planner import SetProperty
from .writers import TOKEN

_NUMBER = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")
_FILE = re.compile(r"^\s*\w*file\s*=\s*([^,]+?)\s*(?:,.*)?$", re.I)      # (file=x.csv, column=2, ...)
_HOURS_PER = {"interval": 1.0, "minterval": 60.0, "sinterval": 3600.0}       # same thing in h, min and s
_NOWHERE = (-1, -1)


# ----------------------------------------------------------------- numbers
def number(text: str) -> str | None:
    """``text`` as OpenDSS writes numbers, or None.  Takes a decimal comma ("0,42") and
    thousands separators next to it ("1.234,5")."""
    t = re.sub(r"[\s\u00a0\u202f]", "", text)
    if "," in t:
        if "." in t:
            t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
        else:
            t = t.replace(",", "." if t.count(",") == 1 else "")
    return t if _NUMBER.fullmatch(t) and math.isfinite(float(t)) else None


def fmt(x: float) -> str:
    return f"{x:.12g}"


def _numbers(text: str) -> list[str] | None:
    """The numbers of a list of the script or the engine; None if something else is in it."""
    items = [x for x in re.split(r"[\s,]+", text.strip().strip("[](){}\"'")) if x]
    return items if all(_NUMBER.fullmatch(x) for x in items) else None


def matrix(text: str) -> list[list[str]] | None:
    """The whole symmetric matrix, read like the engine does (element i,j also sets j,i)."""
    rows = [_numbers(r) for r in text.strip().strip("[](){}\"'").split("|")]
    n = len(rows)
    out = [["0"] * n for _ in range(n)]
    for i, row in enumerate(rows):
        if row is None or not row:
            return None
        for j, v in enumerate(row[:n]):
            out[i][j] = out[j][i] = v
    return out


def triangle(m: list[list[str]]) -> str:
    """A symmetric matrix as OpenDSS takes it, without the brackets."""
    return " | ".join(" ".join(row[:i + 1]) for i, row in enumerate(m))


def _close(a: list[str], b: list[str]) -> bool:
    return len(a) == len(b) and all(abs(float(x) - float(y)) <= 2e-5 * max(abs(float(x)), 1e-30) + 1e-12
                                    for x, y in zip(a, b))


# ------------------------------------------------------------ text to cells
def parse_rows(text: str) -> list[list[str]]:
    """Cells of a text copied from a spreadsheet or a script, or read from a CSV file.

    Columns are separated by tabs, ";", "," or spaces; a first line without numbers is a
    heading.  ValueError tells which line is not made of numbers."""
    text = text.replace("|", "\n")
    lines = [(k, s) for k, s in enumerate((ln.strip(" \r\n[](){}\"'") for ln in text.split("\n")), 1) if s.strip()]
    if any("\t" in s for _, s in lines):
        cells = [[c for c in s.split("\t")] for _, s in lines]
    elif any(";" in s for _, s in lines):
        cells = [[c for c in s.rstrip(";").split(";")] for _, s in lines]
    else:
        cells = [_split(s) for _, s in lines]
        if all(len(r) == 1 for r in cells) and any("," in r[0] for r in cells):
            cells = _commas([r[0] for r in cells])
    rows, first = [], True
    for (k, _), row in zip(lines, cells):
        values = [number(c) if c.strip() else "" for c in row]
        if first and None in values and not any(values):          # a heading
            first = False
            continue
        first = False
        if None in values:
            raise ValueError(k, row[values.index(None)].strip())
        rows.append(values)
    return rows


def _split(line: str) -> list[str]:
    """Cells separated by spaces ("0,5 0,7" or "0.5, 0.7"); one cell if there are none."""
    parts = line.split()
    return [p.rstrip(",") for p in parts if p != ","] if len(parts) > 1 else [line]


def _commas(lines: list[str]) -> list[list[str]]:
    """Lines whose only separator is a comma: columns, or a decimal comma?"""
    split = [ln.split(",") for ln in lines]
    data = [r for r in split if all(number(c) is not None for c in r)]
    if any("." in ln for ln in lines) or any(len(r) != 2 for r in data):
        return split
    first = [float(r[0]) for r in data]
    rising = len(first) > 1 and all(b > a for a, b in zip(first, first[1:]))
    return split if rising else [[ln] for ln in lines]           # 1,42 / 2,39: hours; 0,42 / 0,39: decimals


# ------------------------------------------------------------------- model
@dataclass
class Column:
    prop: str                      # property that holds it
    values: list[str]
    optional: bool = False         # may be left blank
    hours: bool = False            # the hour of each row (not used at fixed intervals)
    bare: bool = False             # the script already has brackets around it
    anew: bool = False             # what the script has is overridden later: write it after that
    force: bool = False            # replaces an expression


@dataclass
class Table:
    cls: str
    name: str
    plot: str = ""
    columns: list[Column] = field(default_factory=list)
    rows: int = 0
    count: str = ""                # property with the number of rows
    count_written: int = -1        # what the script says it is (-1: nothing that lasts)
    interval: str | None = None    # hours between rows, "0" if each has its hour, None if it has no hours
    interval_prop: str = "interval"
    pairs: Column | None = None    # the two columns are written as one list, x1 y1 x2 y2...
    matrices: list["Matrix"] = field(default_factory=list)
    notes: list[tuple[str, str]] = field(default_factory=list)     # (what, about) to tell the user

    def note(self, what: str, about: str = "") -> None:
        if (what, about) not in self.notes:
            self.notes.append((what, about))


@dataclass
class Matrix:
    column: Column
    values: list[list[str]]
    locked: bool = False           # its size in the script is not the engine's (e.g. Kron): not editable here


class _Source:
    """Where the script gives the values of one object."""

    def __init__(self, session, cls: str, name: str, engine: dict):
        self.s, self.obj = session, f"{cls}.{name}".lower()
        self.engine = dict(zip((n.lower() for n in engine["names"]), engine["values"]))
        if self.engine.get("points") == TOO_LONG:
            xy = [_numbers(self.engine[k]) or [] for k in ("xarray", "yarray")]
            self.engine["points"] = " ".join(v for pair in zip(*xy) for v in pair)

    def at(self, prop: str) -> tuple[int, int]:
        w = self.s.built.writers.last(self.obj, prop.lower())
        return (w.stmt, w.tok) if w is not None else _NOWHERE

    def token(self, prop: str):
        """The token that sets ``prop``, if it can be replaced in place."""
        w = self.s.built.writers.last(self.obj, prop.lower())
        if w is None or w.kind != TOKEN or self.s.built.prov.resolutions[w.stmt].opaque:
            return None
        doc = self.s.built.doc
        return doc.tokens(doc.statements[w.stmt])[w.tok]

    def latest(self, props: list[str]) -> str:
        """The one of ``props`` the script sets last (the first one if it sets none)."""
        return max(props, key=self.at)

    def file(self, prop: str, path: str) -> list[list[str]] | None:
        """The columns of a text file named by ``prop``."""
        doc, stmt = self.s.built.doc, self.at(prop)[0]
        base = Path(doc.files[doc.statements[stmt].file].path).parent
        try:
            rows = parse_rows(decode((base / path.strip("[](){}\"'")).read_bytes()))
        except (OSError, ValueError):
            return None
        width = min((len(r) for r in rows), default=0)
        return [[r[k] for r in rows] for k in range(width)]


def decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


# ----------------------------------------------------------------- reading
def read_table(session, cls: str, name: str) -> Table | None:
    """The table of an object, None if its class has none.  Runs on the session thread."""
    spec = curated.tables().get(cls.lower())
    got = session.engine.call("object_properties", cls, name, timeout=30) if spec else None
    if got is None:
        return None
    src = _Source(session, cls, name, got)
    return _read_matrices(src, spec, cls, name) if "matrices" in spec else _read_curve(src, spec, cls, name)


def _integer(text: str | None) -> int:
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return -1


def _read_curve(src: _Source, spec: dict, cls: str, name: str) -> Table:
    count = spec["count"]
    n = max(_integer(src.engine[count.lower()]), 0)
    t = Table(cls, name, spec["plot"], rows=n, count=count)
    file_prop = src.latest(spec["files"]) if spec.get("files") else ""
    file_at = src.at(file_prop) if file_prop else _NOWHERE
    count_token = src.token(count)
    if count_token is not None and src.at(count) > file_at:
        t.count_written = _integer(count_token.value)
    if spec.get("hours"):
        t.interval = fmt(float(src.engine["interval"]))
        t.interval_prop = src.latest(list(_HOURS_PER))

    def column(props: list[str], **kw) -> Column:
        prop = src.latest(props)
        c = Column(prop, [], **kw)
        c.values = _values(src, t, c, n, src.at(count), file_at, file_prop)
        return c

    if spec.get("hours"):
        t.columns.append(column([spec["hours"]], hours=True))
        if float(t.interval) > 0:
            t.columns[0].values = []
    pairs = spec.get("pairs")
    if pairs and src.at(pairs) > max(map(src.at, spec["columns"])):
        t.pairs = Column(pairs, [])
        xy = _values(src, t, t.pairs, 2 * n, src.at(count), file_at, file_prop)
        t.columns += [Column(p, xy[k::2]) for k, p in enumerate(spec["columns"])]
        return t
    for p in spec["columns"]:
        t.columns.append(column([p, *spec.get("synonyms", {}).get(p, [])], optional=p in spec.get("optional", [])))
    return t


def _values(src: _Source, t: Table, c: Column, n: int, count_at, file_at, file_prop: str) -> list[str]:
    """``n`` values of a column, as precise as they are written; tells ``c`` how to write it."""
    prop = c.prop
    unread = src.engine[prop.lower()] == TOO_LONG                      # then what the script says is all there is
    engine = [] if unread else (_numbers(src.engine[prop.lower()]) or [])[:n]
    token, at = src.token(prop), src.at(prop)
    if at > max(count_at, file_at) and token is not None:
        c.bare = token.quoted
        named = _FILE.match(token.value)
        items = None if named else _numbers(token.value)
        if items is not None:
            items = items[:n] + ["0"] * (n - len(items))
            if engine and not _close(items, engine):
                t.note("changed later", prop)
            return items
        if named:
            t.note("file", named.group(1))
            files = src.file(prop, named.group(1))
        else:
            c.force = True
            t.note("expression", prop)
            files = None
    else:
        c.anew = at != _NOWHERE
        files = None
        old = _numbers(token.value) if token is not None else None
        if old and _close(old[:n], engine):                        # overridden, but only its length changed
            return old[:n]
        if file_at > at and (engine or unread):
            path = src.engine[file_prop.lower()] or ""
            t.note("file", path)
            files = src.file(file_prop, path)
    for f in files or []:
        if _close(f[:n], engine):
            return f[:n]
    if unread and files:
        return files[0 if c.hours else -1][:n]
    return engine if c.optional and not engine else engine + [""] * (n - len(engine))


def _read_matrices(src: _Source, spec: dict, cls: str, name: str) -> Table:
    t = Table(cls, name)
    order_at, token = src.at(spec["order"]), src.token(spec["order"])
    n = _integer(src.engine[spec["order"].lower()])
    written = _integer(token.value) if token is not None else n
    for prop in spec["matrices"]:
        c = Column(prop, [])
        engine = matrix(src.engine[prop.lower()]) or [["0"] * n for _ in range(n)]
        tok, at = src.token(prop), src.at(prop)
        values = None
        if at > order_at and tok is not None:
            c.bare = tok.quoted
            values = matrix(tok.value)
            if values is None:
                c.force = True
                t.note("expression", prop)
            elif len(values) < written:
                values = None
            else:
                values = [r[:written] for r in values[:written]]
                if len(values) != len(engine) or not all(_close(a, b) for a, b in zip(values, engine)):
                    t.note("changed later", prop)
        else:
            c.anew = at != _NOWHERE
        t.matrices.append(Matrix(c, values or engine, locked=values is None and written != n))
        if t.matrices[-1].locked:
            t.note("reduced", prop)
    return t


# ----------------------------------------------------------------- writing
def _list(c: Column, text: str, anew: bool) -> str:
    return text if c.bare and not anew else f"({text})"


def curve_edits(t: Table, columns: list[list[str]], interval: str | None = None) -> list[SetProperty]:
    """The edits that make ``columns`` (in the order of ``t.columns``) the data of the object."""
    interval = interval if interval is not None else t.interval
    fixed = interval is None or float(interval) > 0
    used = [(c, v) for c, v in zip(t.columns, columns) if not (c.hours and fixed) and not (c.optional and not any(v))]
    n = len(used[0][1]) if used else 0
    retimed = interval is not None and float(interval) != float(t.interval)
    if not retimed and n == t.rows and all(c.values == v for c, v in used):
        return []
    out = []
    if retimed:
        out.append((t.interval_prop, fmt(float(interval) * _HOURS_PER[t.interval_prop.lower()]), False, False))
    in_place = t.count_written >= 0
    if n != (t.count_written if in_place else t.rows):
        out.append((t.count, str(n), not in_place, False))
    after = not in_place and n != t.rows          # the count goes to the end: the lists must come after it
    if t.pairs is not None:
        c, (x, y) = t.pairs, columns
        text = " ".join(v for xy in zip(x, y) for v in xy)
        out.append((c.prop, _list(c, text, c.anew or after), c.anew or after, c.force))
    else:
        for c, v in used:
            if n != t.rows or v != c.values:
                out.append((c.prop, _list(c, " ".join(v), c.anew or after), c.anew or after, c.force))
    return [SetProperty(t.cls, t.name, p, v, anew=a, force=f) for p, v, a, f in out]


def matrix_edits(t: Table, matrices: list[list[list[str]]]) -> list[SetProperty]:
    out = []
    for m, new in zip(t.matrices, matrices):
        if m.locked or new == m.values:
            continue
        out.append(SetProperty(t.cls, t.name, m.column.prop, _list(m.column, triangle(new), m.column.anew),
                               anew=m.column.anew, force=m.column.force))
    return out


# --------------------------------------------------------------- importing
def arrange(t: Table, rows: list[list[str]]) -> tuple[list[list[str]], str | None]:
    """Columns of an imported file in the order of ``t.columns``, and the interval.

    With hours, the file has the values, or (hour, values), or (P, Q) pairs like OpenDSS's
    PQCSVFile.  ValueError(found, wanted) if the number of columns does not fit."""
    width = max((len(r) for r in rows), default=0)
    if not rows or any(len(r) != width for r in rows):
        raise ValueError(0 if not rows else -1, len(t.columns))
    cols = [[r[k] for r in rows] for k in range(width)]
    data = [c for c in t.columns if not c.hours]
    need = sum(not c.optional for c in data)
    if t.interval is None:
        if width != len(data):
            raise ValueError(width, len(data))
        return cols, None
    hours, interval = [], t.interval if float(t.interval) > 0 else "1"
    if width > need and rising(cols[0]):
        hours, cols = cols[0], cols[1:]
        step = float(hours[0])
        even = step > 0 and all(abs(float(h) - (k + 1) * step) < 1e-6 * step for k, h in enumerate(hours))
        interval = fmt(step) if even else "0"
    if not need <= len(cols) <= len(data):
        raise ValueError(width, len(data) + 1)
    return [hours if interval == "0" else []] + cols + [[] for _ in range(len(data) - len(cols))], interval


def rising(values: list[str]) -> bool:
    """Whether a column looks like the hours of the rows."""
    if len(values) < 2 or not all(values):
        return False
    x = [float(v) for v in values]
    return all(b > a for a, b in zip(x, x[1:]))
