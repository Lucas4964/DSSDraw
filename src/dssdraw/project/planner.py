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
* **New objects** go after the last statement of the same class.
* **Delete** removes the object's own statements, and refuses when other
  objects reference it.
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
from .document import Document
from .edits import TextEdit, norm
from .provenance import ASSIGN, CIRCUIT, DEFINE, EDIT, MORE, ProvenanceIndex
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
class Create:
    cls: str
    name: str
    props: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Delete:
    cls: str
    name: str
    cascade: bool = False          # also delete every object that references it (recursively)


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
    """The value to replace is a variable or an expression: ``SetProperty(force=True)`` does it."""


@dataclass
class Plan:
    edits: list[TextEdit] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


# a list or matrix of numbers (or read from a file): parentheses around it are not RPN
_PLAIN_LIST = re.compile(r"^[\s,|]*(?:[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?(?:[\s,|]+|$))*$|^\s*\w*file\s*=", re.I)
_NAME_OK = re.compile(r"^[^\s.=,\[\]()\"'{}!]+$")


class EditPlanner:
    def __init__(self, doc: Document, prov: ProvenanceIndex, writers: PropertyWriters, schema: Schema,
                 objects: dict[str, list[str]], root: Path):
        self.doc, self.prov, self.writers, self.schema = doc, prov, writers, schema
        self.objects = {c.lower(): {n.lower() for n in ns} for c, ns in objects.items()}
        self.root = norm(str(root))
        self.pw = curated.per_winding()
        self.before = curated.insert_before()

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

    def _append_to_statement(self, i: int, text: str, before: set[str] | None = None,
                             names: list[str] | None = None) -> TextEdit:
        sf, pl = self._loc(i)
        self._writable(sf)
        toks = sf.tokens(self.doc.statements[i].line)
        data = text.encode(self._enc(sf))
        if before and names:
            for t in toks[1:]:
                if t.name and (k := resolve_name(names, t.name)) and names[k - 1] in before:
                    pos = pl.start + (t.name_span[0] if t.name_span else t.value_span[0])
                    return TextEdit(str(sf.path), pos, pos, data + b" ")
        pos = pl.start + (toks[-1].value_span[1] if toks else len(pl.content))
        return TextEdit(str(sf.path), pos, pos, b" " + data)

    def _replace_token(self, i: int, k: int, value: str, numeric: bool, force: bool, listed: bool = False) -> TextEdit:
        sf, pl = self._loc(i)
        self._writable(sf)
        tok = sf.tokens(self.doc.statements[i].line)[k]
        old = tok.value
        if not force and (old.startswith("@") or (tok.quote == "(" and numeric and not (listed and _PLAIN_LIST.match(old)))):
            raise NeedsConfirmation(f"{self.doc.location(self.doc.statements[i])}: the value is written as {old!r}, "
                                    f"a variable or an expression")
        enc = self._enc(sf)
        bracketed = format_value(value) == value and engine_value(value) != value      # brings its own brackets
        if tok.quoted and tok.value_span[1] > tok.inner_span[1] and not bracketed:
            closing = {"(": ")", '"': '"', "'": "'", "[": "]", "{": "}"}[tok.quote]
            if closing not in value and reads_back(f"{tok.quote}{value}{closing}", value):
                s, e = tok.inner_span
                return TextEdit(str(sf.path), pl.start + s, pl.start + e, value.encode(enc))
        s, e = tok.value_span
        return TextEdit(str(sf.path), pl.start + s, pl.start + e, format_value(value).encode(enc))

    def _obj_statements(self, obj: str, roles=(DEFINE, EDIT, MORE, ASSIGN, CIRCUIT)) -> list[int]:
        return [i for i in self.prov.by_object.get(obj, []) if self.prov.resolutions[i].role in roles]

    def _circuit_statement(self) -> int | None:
        return next((i for i, r in enumerate(self.prov.resolutions) if r.role == CIRCUIT), None)

    # ---------------------------------------------------------------- plan
    def plan(self, intent) -> Plan:
        if isinstance(intent, SetProperty):
            return self._set_property(intent)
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
        numeric = p.kind in (K_INT, K_FLOAT, K_ARRAY_NUM, K_MATRIX)
        listed = p.kind in (K_ARRAY_NUM, K_MATRIX)
        last = self.writers.last(obj, pn, w)
        if it.anew and last is not None and last.kind in (TOKEN, LIKE):
            last = None
        if last is not None and last.kind == TOKEN and not self.prov.resolutions[last.stmt].opaque:
            return Plan([self._replace_token(last.stmt, last.tok, it.value, numeric, it.force, listed)],
                        [f"replaced in {self.doc.location(self.doc.statements[last.stmt])}"])
        if last is not None and last.kind == LIKE and not self.prov.resolutions[last.stmt].opaque:
            return Plan([self._append_to_statement(last.stmt, value_text)],
                        [f"set after Like= in {self.doc.location(self.doc.statements[last.stmt])}"])
        if last is not None:                     # BatchEdit / Enable / Disable / opaque: override after it
            line = f"Edit {ci.name}.{it.name} {value_text}"
            edit = self._insert_line_after(last.stmt, line)
            return Plan([edit], [f"override inserted after {self._where()}"])
        stmts = [i for i in self._obj_statements(obj) if not self.prov.resolutions[i].opaque]
        if stmts:
            anchor = stmts[-1]
            rule = self.before.get(ci.name.lower())
            before = rule[1] if rule and pn in rule[0] and not it.anew else None
            names = [q.name.lower() for q in ci.properties]
            return Plan([self._append_to_statement(anchor, value_text, before, names)],
                        [f"appended to {self.doc.location(self.doc.statements[anchor])}"])
        anchor = self._circuit_statement()
        if anchor is None:
            raise PlanError(f"no statement to anchor an edit of {ci.name}.{it.name}")
        edit = self._insert_line_after(anchor, f"Edit {ci.name}.{it.name} {value_text}")
        return Plan([edit], [f"engine default object: Edit inserted after {self._where()}"])

    def _create(self, it: Create) -> Plan:
        ci = self._class(it.cls)
        if not _NAME_OK.match(it.name):
            raise PlanError(f"invalid object name {it.name!r}")
        if it.name.lower() in self.objects.get(ci.name.lower(), set()):
            raise PlanError(f"{ci.name}.{it.name} already exists")
        parts = [f"New {ci.name}.{it.name}"]
        for prop, value in it.props:
            p = ci.resolve(prop)
            if p is None:
                raise PlanError(f"{ci.name} has no property {prop!r}")
            parts.append(f"{p.name}={format_value(value)}")
        line = " ".join(parts)
        same = [i for i, r in enumerate(self.prov.resolutions)
                if r.role in (DEFINE, EDIT, MORE, ASSIGN) and r.target.split(".", 1)[0].lower() == ci.name.lower()]
        if not same:
            if ci.is_circuit_element:
                # first element of its class: after every definition so far, so that the
                # LineCodes/Geometries/Shapes it may reference are already defined
                same = [i for i, r in enumerate(self.prov.resolutions) if r.role in (DEFINE, CIRCUIT)]
            if not same and (c := self._circuit_statement()) is not None:
                same = [c]
        if not same:
            raise PlanError("no place to insert a new object (no circuit defined)")
        edit = self._insert_line_after(same[-1], line)
        return Plan([edit], [f"inserted after {self._where()}"])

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
        return self._delete_one(ci, it.name, allowed={obj})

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

    def _delete_one(self, ci, name: str, allowed: set[str]) -> Plan:
        obj = f"{ci.name}.{name}".lower()
        it = Delete(ci.name, name)
        stmts = self.prov.by_object.get(obj, [])
        if any(self.prov.resolutions[i].role == CIRCUIT for i in stmts):
            raise PlanError(f"{ci.name}.{it.name} is created by New Circuit and cannot be deleted")
        if not stmts:
            raise PlanError(f"{ci.name}.{it.name} has no statements of its own (engine default object)")
        if any(self.prov.resolutions[i].opaque for i in stmts):
            raise PlanError(f"{ci.name}.{it.name} is edited by statements the engine resolves differently")
        deps = {d for d in self.dependents(ci.name, it.name) if d.split(" (", 1)[0] not in allowed}
        if deps:
            raise PlanError(f"{ci.name}.{it.name} is referenced by: " + ", ".join(sorted(deps)[:20]))
        edits = []
        for i in sorted(set(stmts)):
            sf, pl = self._loc(i)
            self._writable(sf)
            edits.append(TextEdit(str(sf.path), pl.start, pl.start + len(pl.content) + len(pl.eol), b""))
        return Plan(edits, [f"removed {len(edits)} statement(s)"])

    def dependents(self, cls: str, name: str) -> set[str]:
        target, full = name.lower(), f"{cls}.{name}".lower()
        out = set()
        for _stmt, _tok, obj, prop, value in self.writers.refs:
            items = [v for v in re.split(r"[\s,]+", value.lower().strip("[](){}\"'")) if v]
            if obj != full and any(v == full or (v == target and self._ref_may_target(obj, prop, cls))
                                   for v in items):
                out.add(f"{obj} ({prop})")
        for obj, likes in self.writers.likes.items():
            if obj.split(".", 1)[0] == cls.lower() and any(src == target for _s, _t, src in likes):
                out.add(f"{obj} (like)")
        return out

    def _ref_may_target(self, obj: str, prop: str, cls: str) -> bool:
        ci = self.schema.cls(obj.split(".", 1)[0])
        p = ci.resolve(prop) if ci else None
        return p is None or not p.ref_classes or cls.lower() in (c.lower() for c in p.ref_classes)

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
            return Plan([self._replace_token(last[0], last[1], it.value, False, False)],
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

