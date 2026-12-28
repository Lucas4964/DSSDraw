"""Edit planning: user intents -> byte edits of the document.

Policy (plan section 4):

* **Last writer.** A property is changed in the token that last wrote it, in
  execution order; quoting style is preserved when possible.
* **New property.** Appended to the object's last defining/editing statement
  (so nothing later on that object depends on it), with ``wdg=`` for
  per-winding properties and curated insert-before order rules.
* **Overrides.** If the last writer is a BatchEdit/Enable/Disable command or an
  opaque statement, an ``Edit Class.name prop=value`` line is inserted right
  after it.
* **New objects** go after the last statement of the same class, and after what
  they name (a control after its transformer).  Data go before the first element
  that may name them: OpenDSS reads the script from the top.
* **Delete** removes the object's own statements, and refuses when other
  objects, that do not go with it, reference it.
* Files outside the project folder are read-only; ``@var`` and RPN values are
  only replaced with ``force=True``.

Every written value is checked to read back unchanged with the engine-exact
tokenizer.  The engine itself then validates the result on rebuild.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..dsl.cst import SourceFile
from ..dsl.lexer import tokenize
from ..dsl.params import resolve_name
from ..engine.commands import CommandCatalog
from ..dsl.writer import engine_value, format_value, reads_back
from ..engine.textfile import PhysicalLine
from ..schema import curated
from ..schema.model import K_ARRAY_NUM, K_FLOAT, K_INT, K_MATRIX, Schema
from . import references
from .document import Document
from .edits import TextEdit, norm
from .provenance import ASSIGN, CIRCUIT, DEFINE, EDIT, MORE, ProvenanceIndex, parse_obj_name
from .writers import LIKE, TOKEN, PropertyWriters


# ------------------------------------------------------------------ intents
@dataclass(frozen=True)
class SetProperty:
    cls: str
    name: str
    prop: str
    value: str
    winding: int | None = None
    force: bool = False
    anew: bool = False            # write it after everything the script says of the object, not in place


@dataclass(frozen=True)
class Unset:
    """What the script writes of these properties for the object, and only for it, goes away."""
    cls: str
    name: str
    props: tuple[str, ...]
    winding: int | None = None
    force: bool = False


@dataclass(frozen=True)
class Create:
    cls: str
    name: str
    props: tuple[tuple[str, str], ...] = ()
    instead: bool = False          # if there is one with this name, it is defined again, where it was


@dataclass(frozen=True)
class Delete:
    cls: str
    name: str
    cascade: bool = False          # also delete every object that references it (recursively)
    also: frozenset[str] = frozenset()    # "class.name" of what other intents of the same edit delete


@dataclass(frozen=True)
class SetOption:
    name: str
    value: str


@dataclass(frozen=True)
class RawText:
    path: str
    start: int
    end: int
    text: bytes


@dataclass(frozen=True)
class ConsoleStmt:
    """A model-changing command typed in the console, journaled into the
    master file before its first tail command (so it is saved and undoable)."""

    text: str


TAIL_COMMANDS = {"calcvoltagebases", "buscoords", "latlongcoords", "giscoords", "solve", "makebuslist",
                 "setkvbase"}


class PlanError(ValueError):
    pass


class NeedsConfirmation(PlanError):
    """The value to replace, or to take out, is a variable or an expression: ``force=True`` does it."""


@dataclass
class Plan:
    edits: list[TextEdit] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


_LISTS = (K_ARRAY_NUM, K_MATRIX)
_NUMBERS = (K_INT, K_FLOAT, *_LISTS)
# a list or matrix of numbers (or read from a file): parentheses around it are not RPN
_PLAIN_LIST = re.compile(r"^[\s,|]*(?:[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?(?:[\s,|]+|$))*$|^\s*\w*file\s*=", re.I)
_NAME_OK = re.compile(r"^[^\s.=,|\[\]()\"'{}!]+$")


def valid_name(name: str) -> bool:
    """Whether OpenDSS takes it as the name of an object or of a bus, and reads it as it is written."""
    return bool(_NAME_OK.match(name)) and name[0] != "@" and name != "*" and reads_back(f"x.{name}", f"x.{name}")


class EditPlanner:
    def __init__(self, doc: Document, prov: ProvenanceIndex, writers: PropertyWriters, schema: Schema,
                 objects: dict[str, list[str]], root: Path):
        self.doc, self.prov, self.writers, self.schema = doc, prov, writers, schema
        self.objects = {c.lower(): {n.lower() for n in ns} for c, ns in objects.items()}
        self.root = norm(str(root))
        self.pw = curated.per_winding()
        self.before = curated.insert_before()
        self.made: dict[str, int] = {}                 # what this edit creates -> the statement it goes after
        self.gone: set[tuple[int, int]] = set()        # (statement, token) that this edit takes out
        self._first: dict[str, int] = {}               # class of data -> the first element that may name one
        self._named: dict[str, set[str]] | None = None

    # --------------------------------------------------------------- utils
    def _loc(self, i: int) -> tuple[SourceFile, PhysicalLine]:
        st = self.doc.statements[i]
        sf = self.doc.files[st.file]
        return sf, sf.lines[st.line - 1]

    def _writable(self, sf: SourceFile) -> None:
        p = norm(str(sf.path))
        try:
            inside = os.path.commonpath([p, self.root]) == self.root
        except ValueError:                       # different drives
            inside = False
        if not inside:
            raise PlanError(f"{sf.path} is outside the project folder (read-only)")

    @staticmethod
    def _enc(sf: SourceFile) -> str:
        return "utf-8" if sf.display_encoding == "utf-8" else "cp1252"

    def _eol(self, sf: SourceFile, pl: PhysicalLine) -> bytes:
        if pl.eol:
            return pl.eol
        for other in sf.lines:
            if other.eol:
                return other.eol
        return b"\r\n"

    def _where(self) -> str:
        return self.doc.location(self.doc.statements[self.last_anchor])

    def _run_end(self, i: int) -> int:
        """Last statement of the continuation run started at ``i``.

        ``More``/``M``/``~`` lines and bare ``prop=value`` lines continue the
        active object: nothing may be inserted between them and their head.
        """
        sts, res = self.doc.statements, self.prov.resolutions
        j = i
        while j + 1 < len(sts):
            nxt = sts[j + 1]
            if nxt.action.value != "exec" or nxt.file != sts[i].file:
                break
            cmd = nxt.command.lower()
            if cmd in ("more", "m", "~"):
                j += 1
                continue
            if cmd == "" and res[j + 1].role == ASSIGN:
                toks = self.doc.tokens(nxt)
                if toks and "." not in toks[0].name:
                    j += 1
                    continue
            break
        return j

    def _insert_line_after(self, i: int, text: str) -> TextEdit:
        i = self._run_end(i)
        self.last_anchor = i
        sf, pl = self._loc(i)
        self._writable(sf)
        data = text.encode(self._enc(sf))
        end = pl.start + len(pl.content)
        if pl.eol:
            return TextEdit(str(sf.path), end + len(pl.eol), end + len(pl.eol), data + pl.eol)
        return TextEdit(str(sf.path), end, end, self._eol(sf, pl) + data)

    def _append_to_statement(self, i: int, text: str, before: set[str] | None = None, names: list[str] | None = None) -> TextEdit:
        """At its end, or before the first of these properties."""
        sf, _pl = self._loc(i)
        for k, t in enumerate(sf.tokens(self.doc.statements[i].line)):
            if before and k and t.name and (i, k) not in self.gone and (at := resolve_name(names, t.name)) and names[at - 1] in before:
                return self._put(i, k, text)
        return self._put(i, -1, text)

    def _put(self, i: int, k: int, text: str) -> TextEdit:
        """``text`` before token ``k`` of statement ``i``; -1: at its end."""
        sf, pl = self._loc(i)
        self._writable(sf)
        toks, data = sf.tokens(self.doc.statements[i].line), text.encode(self._enc(sf))
        if k < 0:
            pos, data = pl.start + (toks[-1].value_span[1] if toks else len(pl.content)), b" " + data
        else:
            pos, data = pl.start + (toks[k].name_span or toks[k].value_span)[0], data + b" "
        return TextEdit(str(sf.path), pos, pos, data)

    def _room(self, obj: str, rule: tuple[set[str], set[str]], stmts: list[int]) -> tuple[int, int] | None:
        """Where a line can say another impedance, in these statements of its own: (statement, token that it goes before,
        or -1 for the end).  It is after whatever says one now, and before what it would undo: length, unit, current."""
        undone, ones = ({(w.stmt, w.tok) for p in props for w in self.writers.writers(obj, p)} - self.gone for props in reversed(rule))
        if not undone:
            return None
        i, k = min(undone)
        if i not in stmts or k < 1 or not self.doc.tokens(self.doc.statements[i])[k].name:      # a BatchEdit, or Line.l.length=2
            i, k = max((j for j in stmts if j < i), default=-1), -1
        last = max(ones | {(j, t) for j, t, _source in self.writers.likes.get(obj, [])}, default=(-1, 0))
        return (i, k) if i >= 0 and (last[0] < i or last[0] == i and (k < 0 or last[1] < k)) else None

    def _plain(self, i: int, k: int, kind: str) -> None:
        """NeedsConfirmation if token ``k`` of statement ``i`` is not a value but what gives it."""
        self._writable(self._loc(i)[0])
        tok = self.doc.tokens(self.doc.statements[i])[k]
        if tok.value.startswith("@") or (tok.quote == "(" and kind in _NUMBERS and not (kind in _LISTS and _PLAIN_LIST.match(tok.value))):
            raise NeedsConfirmation(f"{self.doc.location(self.doc.statements[i])}: the value is written as {tok.value!r}, "
                                    f"a variable or an expression")

    def replace_token(self, i: int, k: int, value: str) -> TextEdit:
        """Another value for token ``k`` of statement ``i``, whatever it is."""
        sf, pl = self._loc(i)
        self._writable(sf)
        tok = sf.tokens(self.doc.statements[i].line)[k]
        enc = self._enc(sf)
        bracketed = format_value(value) == value and engine_value(value) != value      # brings its own brackets
        if tok.quoted and tok.value_span[1] > tok.inner_span[1] and not bracketed:
            closing = {"(": ")", '"': '"', "'": "'", "[": "]", "{": "}"}[tok.quote]
            if closing not in value and reads_back(f"{tok.quote}{value}{closing}", value):
                s, e = tok.inner_span
                return TextEdit(str(sf.path), pl.start + s, pl.start + e, value.encode(enc))
        s, e = tok.value_span
        return TextEdit(str(sf.path), pl.start + s, pl.start + e, format_value(value).encode(enc))

    def replace_name(self, i: int, k: int, name: str) -> TextEdit:
        """... and another name before its "=" (``Load.671.kW=100``)."""
        sf, pl = self._loc(i)
        self._writable(sf)
        s, e = sf.tokens(self.doc.statements[i].line)[k].name_span
        return TextEdit(str(sf.path), pl.start + s, pl.start + e, name.encode(self._enc(sf)))

    def _obj_statements(self, obj: str, roles=(DEFINE, EDIT, MORE, ASSIGN, CIRCUIT)) -> list[int]:
        return [i for i in self.prov.by_object.get(obj, []) if self.prov.resolutions[i].role in roles]

    def _circuit_statement(self) -> int | None:
        return next((i for i, r in enumerate(self.prov.resolutions) if r.role == CIRCUIT), None)

    # ---------------------------------------------------------------- plan
    def plan(self, intent) -> Plan:
        if isinstance(intent, SetProperty):
            return self._set_property(intent)
        if isinstance(intent, Unset):
            return self._unset(intent)
        if isinstance(intent, Create):
            return self._create(intent)
        if isinstance(intent, Delete):
            return self._delete(intent)
        if isinstance(intent, SetOption):
            return self._set_option(intent)
        if isinstance(intent, RawText):
            return Plan([TextEdit(norm(intent.path), intent.start, intent.end, intent.text)])
        if isinstance(intent, ConsoleStmt):
            return self._console(intent)
        raise PlanError(f"unknown intent {intent!r}")

    def _console(self, it: ConsoleStmt) -> Plan:
        master = self.doc.files[0]
        self._writable(master)
        data = it.text.strip().encode(self._enc(master))
        opts = [o.name.lower() for o in self.schema.options]
        vb = resolve_name(opts, "voltagebases")
        own = tokenize(data)
        own_cmd = own[0].value.lower() if own and not own[0].name else ""
        names = [c.name for c in self.schema.commands]
        own_resolved = (CommandCatalog(names).resolve(own_cmd) or "").lower() if own_cmd else ""
        is_tail = own_resolved in TAIL_COMMANDS or (own_resolved == "set" and any(
            t.name and resolve_name(opts, t.name) == vb for t in own[1:]))
        if is_tail and own_resolved != "solve" and (st := self._final_solve()) is not None:
            # the bases are worked out before the solution, not after it: CalcVoltageBases
            # leaves the voltages of a circuit without load
            pl = master.lines[st.line - 1]
            return Plan([TextEdit(str(master.path), pl.start, pl.start, data + self._eol(master, pl))],
                        [f"recorded in {self.doc.location(st)} (before {st.command})"])
        for i, st in enumerate(self.doc.statements):
            if is_tail:
                break                       # a tail command itself goes after the existing tail

            if st.file != 0 or st.action.value not in ("exec", "skip"):
                continue
            cmd = st.command.lower()
            tail = cmd in TAIL_COMMANDS or (cmd == "set" and any(
                t.name and resolve_name(opts, t.name) == vb for t in self.doc.tokens(st)[1:]))
            if tail:
                pl = master.lines[st.line - 1]
                return Plan([TextEdit(str(master.path), pl.start, pl.start, data + self._eol(master, pl))],
                            [f"recorded in {self.doc.location(st)} (before {st.command})"])
        end = len(master.data)
        last = master.lines[-1] if master.lines else None
        eol = self._eol(master, last) if last else b"\r\n"
        prefix = eol if last is not None and not last.eol else b""
        return Plan([TextEdit(str(master.path), end, end, prefix + data + eol)],
                    [f"recorded at the end of {Path(master.path).name}"])

    def _final_solve(self):
        """The first Solve of the master after the last statement that defines something."""
        last = max((i for i, r in enumerate(self.prov.resolutions)
                    if r.role in (DEFINE, EDIT, MORE, ASSIGN, CIRCUIT)), default=-1)
        return next((st for st in self.doc.statements[last + 1:] if st.file == 0 and st.command.lower() == "solve"), None)

    def _class(self, cls: str):
        ci = self.schema.cls(cls)
        if ci is None or not ci.properties:
            raise PlanError(f"unknown or unsupported class {cls!r}")
        return ci

    def _set_property(self, it: SetProperty) -> Plan:
        ci = self._class(it.cls)
        p = ci.resolve(it.prop)
        if p is None:
            raise PlanError(f"{ci.name} has no property {it.prop!r}")
        if it.name.lower() not in self.objects.get(ci.name.lower(), set()):
            raise PlanError(f"{ci.name}.{it.name} does not exist")
        obj = f"{ci.name}.{it.name}".lower()
        pn = p.name.lower()
        pw = self.pw.get(ci.name.lower())
        per_winding = pw is not None and pn in pw["names"]
        w = (it.winding or 1) if per_winding else 0
        value_text = f"{p.name}={format_value(it.value)}"
        if per_winding:
            value_text = f"wdg={w} {value_text}"
        last = self.writers.last(obj, pn, w)
        if it.anew and last is not None and last.kind in (TOKEN, LIKE):
            last = None
        if last is not None and last.kind == TOKEN and not self.prov.resolutions[last.stmt].opaque:
            if not it.force:
                self._plain(last.stmt, last.tok, p.kind)
            return Plan([self.replace_token(last.stmt, last.tok, it.value)],
                        [f"replaced in {self.doc.location(self.doc.statements[last.stmt])}"])
        stmts = [i for i in self._obj_statements(obj) if not self.prov.resolutions[i].opaque]
        rule = self.before.get(ci.name.lower())
        if rule and (pn not in rule[0] or it.anew):
            rule = None
        if rule and (last is None or last.kind == LIKE) and (room := self._room(obj, rule, stmts)) is not None:
            return Plan([self._put(*room, value_text)],
                        [f"appended to {self.doc.location(self.doc.statements[room[0]])}"])
        if last is not None and last.kind == LIKE and not self.prov.resolutions[last.stmt].opaque:
            return Plan([self._append_to_statement(last.stmt, value_text)],
                        [f"set after Like= in {self.doc.location(self.doc.statements[last.stmt])}"])
        if last is not None:                     # BatchEdit / Enable / Disable / opaque: override after it
            line = f"Edit {ci.name}.{it.name} {value_text}"
            edit = self._insert_line_after(last.stmt, line)
            return Plan([edit], [f"override inserted after {self._where()}"])
        if stmts:
            anchor = stmts[-1]
            names = [q.name.lower() for q in ci.properties]
            return Plan([self._append_to_statement(anchor, value_text, rule and rule[1], names)],
                        [f"appended to {self.doc.location(self.doc.statements[anchor])}"])
        anchor = self._circuit_statement()
        if anchor is None:
            raise PlanError(f"no statement to anchor an edit of {ci.name}.{it.name}")
        edit = self._insert_line_after(anchor, f"Edit {ci.name}.{it.name} {value_text}")
        return Plan([edit], [f"engine default object: Edit inserted after {self._where()}"])

    def _unset(self, it: Unset) -> Plan:
        ci = self._class(it.cls)
        per_winding = self.pw.get(ci.name.lower(), {"names": ()})["names"]
        gone: dict[int, set[int]] = {}                 # statement -> its tokens that go
        for prop in it.props:
            p = ci.resolve(prop)
            if p is None:
                raise PlanError(f"{ci.name} has no property {prop!r}")
            for w in self.writers.writers(f"{ci.name}.{it.name}", p.name, (it.winding or 1) if p.name.lower() in per_winding else 0):
                if w.kind != TOKEN or self.prov.resolutions[w.stmt].opaque:
                    raise PlanError(f"{self.doc.location(self.doc.statements[w.stmt])} gives a {p.name} to {ci.name}.{it.name}, "
                                    f"and maybe not only to it")
                if not it.force:
                    self._plain(w.stmt, w.tok, p.kind)
                gone.setdefault(w.stmt, set()).add(w.tok)
        self.gone |= {(i, k) for i, toks in gone.items() for k in toks}
        return Plan([e for i, toks in sorted(gone.items()) for e in self._cut(i, toks)],
                    [f"taken out of {self.doc.location(self.doc.statements[i])}" for i in sorted(gone)])

    def _cut(self, i: int, gone: set[int]) -> list[TextEdit]:
        """Take these tokens out of statement ``i``.  A value without a name belongs to the property that comes after
        the one before it, so that one cannot go and leave it there."""
        sf, pl = self._loc(i)
        self._writable(sf)
        toks, edits = sf.tokens(self.doc.statements[i].line), []
        for k in sorted(gone):
            if k + 1 < len(toks) and k + 1 not in gone and not toks[k + 1].name:
                raise PlanError(f"{self.doc.location(self.doc.statements[i])}: {toks[k + 1].value!r} does not have the name of "
                                f"its property")
            a, b, new = toks[k - 1].value_span[1] if k else toks[0].name_span[0], toks[k].value_span[1], ""
            if k == 0:                                  # Line.l.r1=0.3 x1=0.6, or r1=0.3 in a line below New Line.l
                obj = parse_obj_name(toks[0].name)[0]
                new = f"Edit {obj}" if obj else "~"
            edits.append(TextEdit(str(sf.path), pl.start + a, pl.start + b, new.encode(self._enc(sf))))
        return edits

    def _first_user(self, ci) -> int:
        """The first statement that defines an element of a class that may name an object of this one."""
        if ci.name not in self._first:
            users = {c.name.lower() for c in self.schema.classes.values() if c.is_circuit_element
                     and any(ci.name in (references.classes_named(c, p) or ()) for p in c.properties)}
            self._first[ci.name] = next((i for i, r in enumerate(self.prov.resolutions) if r.role == DEFINE
                                         and r.target.split(".", 1)[0].lower() in users), len(self.prov.resolutions))
        return self._first[ci.name]

    def _create(self, it: Create) -> Plan:
        ci = self._class(it.cls)
        if not valid_name(it.name):
            raise PlanError(f"invalid object name {it.name!r}")
        exists = it.name.lower() in self.objects.get(ci.name.lower(), set())
        if exists and not it.instead:
            raise PlanError(f"{ci.name}.{it.name} already exists")
        parts, needed = [f"New {ci.name}.{it.name}"], -1
        for prop, value in it.props:
            p = ci.resolve(prop)
            if p is None:
                raise PlanError(f"{ci.name} has no property {prop!r}")
            parts.append(f"{p.name}={format_value(value)}")
            for full in (f for one in references.elements(ci, p, value) for f in one):
                needed = max(needed, self._defined_at(full))
        line = " ".join(parts)
        if exists:
            return self._define_again(ci, it.name, line)
        same = [i for i, r in enumerate(self.prov.resolutions)
                if r.role in (DEFINE, EDIT, MORE, ASSIGN) and r.target.split(".", 1)[0].lower() == ci.name.lower()]
        if not ci.is_circuit_element:
            same = [i for i in same if i < self._first_user(ci)]
        if not same:
            if ci.is_circuit_element:
                # first element of its class: after every definition so far, so that the
                # LineCodes/Geometries/Shapes it may reference are already defined
                same = [i for i, r in enumerate(self.prov.resolutions) if r.role in (DEFINE, CIRCUIT)]
            if not same and (c := self._circuit_statement()) is not None:
                same = [c]
        if not same:
            raise PlanError("no place to insert a new object (no circuit defined)")
        anchor = self.made[f"{ci.name}.{it.name}".lower()] = max(same[-1], needed)
        edit = self._insert_line_after(anchor, line)
        return Plan([edit], [f"inserted after {self._where()}"])

    def _define_again(self, ci, name: str, line: str) -> Plan:
        """``line`` in the place of the statement that defines the object.  Its other statements go away."""
        stmts = self._own_statements(ci, name)
        first = self.prov.definition.get(f"{ci.name}.{name}".lower())
        if first is None:
            raise PlanError(f"{ci.name}.{name} has no New statement of its own")
        sf, pl = self._loc(first)
        self._writable(sf)
        toks = sf.tokens(self.doc.statements[first].line)
        edits = [TextEdit(str(sf.path), pl.start + toks[0].value_span[0], pl.start + toks[-1].value_span[1],
                          line.encode(self._enc(sf)))]                 # (a comment after it stays)
        return Plan(edits + self._without([i for i in stmts if i != first]),
                    [f"defined again in {self.doc.location(self.doc.statements[first])}"])

    def _defined_at(self, full: str) -> int:
        """The statement that defines an object ("class.name"), or after which this edit puts it; -1: none."""
        own = [i for i in self.prov.by_object.get(full, ()) if self.prov.resolutions[i].role in (DEFINE, CIRCUIT)]
        return self.made.get(full, min(own, default=-1))

    def _delete(self, it: Delete) -> Plan:
        ci = self._class(it.cls)
        obj = f"{ci.name}.{it.name}".lower()
        if it.name.lower() not in self.objects.get(ci.name.lower(), set()):
            raise PlanError(f"{ci.name}.{it.name} does not exist")
        if it.cascade:
            closure = self.dependency_closure(ci.name, it.name)
            edits, notes = [], []
            for key in closure:
                cls, name = key.split(".", 1)
                sub = self._delete_one(self._class(cls), name, allowed=closure)
                edits += sub.edits
            return Plan(edits, [f"removed {len(closure)} object(s): " + ", ".join(sorted(closure))])
        return self._delete_one(ci, it.name, allowed={obj} | it.also)

    def dependency_closure(self, cls: str, name: str) -> set[str]:
        """The object plus everything that (recursively) references it."""
        todo, seen = [f"{cls}.{name}".lower()], set()
        while todo:
            key = todo.pop()
            if key in seen:
                continue
            seen.add(key)
            c, n = key.split(".", 1)
            for dep in self.dependents(self._class(c).name, n):
                todo.append(dep.split(" (", 1)[0])
        return seen

    def _own_statements(self, ci, name: str) -> list[int]:
        """The statements of an object, if all of them can be taken out of the script."""
        stmts = self.prov.by_object.get(f"{ci.name}.{name}".lower(), [])
        if any(self.prov.resolutions[i].role == CIRCUIT for i in stmts):
            raise PlanError(f"{ci.name}.{name} is created by New Circuit and cannot be deleted")
        if not stmts:
            raise PlanError(f"{ci.name}.{name} has no statements of its own (engine default object)")
        if any(self.prov.resolutions[i].opaque for i in stmts):
            raise PlanError(f"{ci.name}.{name} is edited by statements the engine resolves differently")
        return sorted(set(stmts))

    def _without(self, stmts: list[int]) -> list[TextEdit]:
        """Take the lines of these statements out."""
        edits = []
        for i in stmts:
            sf, pl = self._loc(i)
            self._writable(sf)
            edits.append(TextEdit(str(sf.path), pl.start, pl.start + len(pl.content) + len(pl.eol), b""))
        return edits

    def _delete_one(self, ci, name: str, allowed: set[str]) -> Plan:
        stmts = self._own_statements(ci, name)
        deps = {d for d in self.dependents(ci.name, name) if d.split(" (", 1)[0] not in allowed}
        if deps:
            raise PlanError(f"{ci.name}.{name} is referenced by: " + ", ".join(sorted(deps)[:20]))
        return Plan(self._without(stmts), [f"removed {len(stmts)} statement(s)"])

    def dependents(self, cls: str, name: str) -> set[str]:
        """What names an object: "class.name (property)"."""
        if self._named is None:                        # (once: a group may have hundreds of objects)
            self._named = {}
            for _stmt, _tok, obj, prop, value in self.writers.refs:
                ci = self.schema.cls(obj.split(".", 1)[0])
                for full in (f for one in references.elements(ci, ci.resolve(prop), value) for f in one):
                    if full != obj:
                        self._named.setdefault(full, set()).add(f"{obj} ({prop})")
            for obj, likes in self.writers.likes.items():
                for _stmt, _tok, src in likes:
                    self._named.setdefault(f"{obj.split('.', 1)[0]}.{src}", set()).add(f"{obj} (like)")
        return self._named.get(f"{cls}.{name}".lower(), set())

    def _set_option(self, it: SetOption) -> Plan:
        names = [o.name.lower() for o in self.schema.options]
        idx = resolve_name(names, it.name)
        if not idx:
            raise PlanError(f"unknown option {it.name!r}")
        canonical = self.schema.options[idx - 1].name
        last = None
        for i, st in enumerate(self.doc.statements):
            if st.command.lower() == "set" and st.action.value == "exec":
                for k, t in enumerate(self.doc.tokens(st)):
                    if k >= 1 and t.name and resolve_name(names, t.name) == idx:
                        last = (i, k)
        if last is not None:
            self._plain(last[0], last[1], "")
            return Plan([self.replace_token(last[0], last[1], it.value)],
                        [f"replaced in {self.doc.location(self.doc.statements[last[0]])}"])
        anchor = self._circuit_statement()
        if anchor is None:
            raise PlanError("no circuit defined")
        text = f"Set {canonical}={format_value(it.value)}"
        if canonical.lower() == "defaultbasefrequency":           # the circuit takes it when it is created
            sf, pl = self._loc(anchor)
            self._writable(sf)
            return Plan([TextEdit(str(sf.path), pl.start, pl.start, text.encode(self._enc(sf)) + self._eol(sf, pl))],
                        [f"inserted before {self.doc.location(self.doc.statements[anchor])}"])
        edit = self._insert_line_after(anchor, text)
        return Plan([edit], [f"inserted after {self._where()}"])

