"""ProjectSession: the transactional heart of editing (no Qt).

Invariant: the Model engine (M) holds exactly what a fresh replay of the
current document (files on disk + unsaved buffers) produces.  Every change is
a transaction:

1. plan the intents into byte edits (:class:`EditPlanner`);
2. apply them to the in-memory buffers, recording the old bytes;
3. **rebuild**: a fresh engine worker replays the edited document (model
   profile, unsaved files passed as an overlay) - the rebuild path is the
   default and only path until the qualified incremental path (M8);
4. **atomicity**: if the edit introduced an error or an abort, the buffers
   are restored and the previous engine is kept;
5. **verify intent**: the property is read back from the engine; a different
   value is reported as normalised/overridden, never hidden;
6. commit: push on the undo stack, clear the redo stack, ``revision += 1``.

A new name (:mod:`.renaming`) is refused also if anything else in the circuit would change.

Undo/redo re-apply recorded byte edits through the same rebuild.

If the engine stops in the middle of any of these, the text and the history go
back together to what they were, and another engine is built from the text.

The document is what is in memory.  A file that another program changes while it
is open is reported (:meth:`ProjectSession.changed_outside`), never mixed in.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..engine import EngineProcess, Profile
from ..engine.client import EngineCrashed
from ..engine.protocol import ACTIVE_POINTER_OPTIONS
from ..engine.pool import EnginePool
from ..engine.queries import TOO_LONG
from ..schema import curated
from ..schema.infer import array_guard
from ..schema.model import Schema
from .document import Document
from .edits import AppliedEdit, apply_edits, norm, replay_applied, undo_applied
from .planner import EditPlanner, PlanError, RawText, SetProperty, Unset
from .provenance import ProvenanceIndex, build_provenance
from .renaming import Rename, RenameBus, Renaming, check
from .sidecar import Sidecar, sidecar_path
from ..dsl.writer import format_value
from .writers import TOKEN, PropertyWriters, build_writers


@dataclass
class Transaction:
    label: str
    applied: list[AppliedEdit]
    intents: tuple = ()
    layout_before: dict = field(default_factory=dict)     # bus or element -> its position | None (absent)
    layout_after: dict = field(default_factory=dict)
    incremental: tuple | None = None   # (Class, name, prop, old value, new value) when applied as an Edit
    renamed: dict[str, str] = field(default_factory=dict)      # bus or "class.name" -> its new name, in small letters


@dataclass
class TxResult:
    ok: bool
    label: str
    notes: list[str] = field(default_factory=list)
    diagnostics: list[str] = field(default_factory=list)
    rolled_back: bool = False
    incremental: bool = False          # applied with an engine Edit (no rebuild, topology unchanged)
    renamed: dict[str, str] = field(default_factory=dict)      # as in Transaction


class ChangedOutside(RuntimeError):
    """Files of the circuit were changed by another program since they were read."""

    def __init__(self, files: list[str]):
        super().__init__("changed by another program: " + ", ".join(Path(f).name for f in files))
        self.files = files


@dataclass
class Unsaved:
    """What the files on disk do not have: enough to go on after the program stopped."""
    files: dict[str, bytes]
    positions: dict[str, tuple[float, ...]]
    unit: float | None = None


class _Built:
    """A built Model engine and what was derived from its replay.

    Provenance and property writers are computed on first use: they are not
    needed to display a circuit, and on large feeders they take seconds.
    Only the session thread may touch them."""

    def __init__(self, engine: EngineProcess, doc: Document, objects: dict[str, list[str]], schema: Schema):
        self.engine, self.doc, self.objects, self.schema = engine, doc, objects, schema
        self._prov: ProvenanceIndex | None = None
        self._writers: PropertyWriters | None = None

    @property
    def prov(self) -> ProvenanceIndex:
        if self._prov is None:
            self._prov = build_provenance(self.doc, list(self.schema.classes) + ["Solution"])
        return self._prov

    @property
    def writers(self) -> PropertyWriters:
        if self._writers is None:
            self._writers = build_writers(self.doc, self.prov, self.schema, self.objects)
        return self._writers

    @property
    def derived_ready(self) -> bool:
        return self._writers is not None


def load_fastpath(dll_sha256: str) -> set[tuple[str, str]]:
    """(class, property) pairs qualified for the incremental path on this engine binary."""
    import json
    from importlib import resources

    try:
        data = json.loads(resources.files("dssdraw.schema").joinpath("fastpath.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    entry = data.get(dll_sha256) or {}
    return {(c.lower(), p.lower()) for c, p in entry.get("qualified", [])}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


_NUM = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")


def _whole_matrix(text: str) -> str:
    """A symmetric matrix given by its lower triangle, with every element."""
    rows = [re.split(r"[\s,]+", r.strip(" ,\t")) for r in text.split("|")]
    if any(len(r) != i + 1 for i, r in enumerate(rows)):
        return text
    n = len(rows)
    return " | ".join(" ".join(rows[max(i, j)][min(i, j)] for j in range(n)) for i in range(n))


def same_value(requested: str, engine: str, list_tol: float = 1e-9) -> bool:
    """Loose comparison of a requested value with the engine's formatting.
    ``list_tol``: relative tolerance of the numbers of a list (the engine shows 6 digits)."""
    a, b = requested.strip().strip("[](){}\"'").lower(), engine.strip().strip("[](){}\"'").lower()
    if a == b:
        return True
    if "|" in a and "|" in b:
        a, b = _whole_matrix(a), _whole_matrix(b)
    ta = [x for x in re.split(r"[\s,|]+", a) if x]
    tb = [x for x in re.split(r"[\s,|]+", b) if x]
    if len(ta) == len(tb) and ta:
        for x, y in zip(ta, tb):
            if _NUM.match(x) and _NUM.match(y):
                tol = list_tol if len(ta) > 1 or engine.lstrip()[:1] in ("[", "(") else 1e-9
                if abs(float(x) - float(y)) > max(1e-9, tol * abs(float(x))):
                    return False
            elif x != y and not ({x, y} <= {"yes", "true", "y", "t"} or {x, y} <= {"no", "false", "n", "f"}):
                return False
        return True
    return False


class ProjectSession:
    def __init__(self, master: str | Path, schema: Schema, pool: EnginePool,
                 profile: Profile = Profile.MODEL):
        self.master = Path(master).resolve()
        self.root = self.master.parent
        self.schema = schema
        self.pool = pool
        self.profile = profile
        self.guard = array_guard(schema)
        self.buffers: dict[str, bytes] = {}       # normcase path -> current bytes (all document files)
        self.disk_sha: dict[str, str] = {}        # normcase path -> sha of the bytes on disk
        self.paths: dict[str, str] = {}           # normcase path -> real path
        self._seen: dict[str, tuple[tuple, str]] = {}   # normcase path -> (size and time, sha) when last looked at
        self.closing = False                      # the engine was stopped for good: do not start another
        self.undo_stack: list[Transaction] = []
        self.redo_stack: list[Transaction] = []
        self.revision = 0             # every transaction, undo and redo
        self.model_revision = 0       # the circuit changed (not for layout-only changes)
        self.builds = 0               # engine rebuilds: the topology can only change with them
        self._bus_names: tuple[int, set[str]] | None = None
        self.built: _Built | None = None
        self.fastpath = load_fastpath(schema.dll_sha256)
        self.incremental_enabled = True
        self.sidecar_file = sidecar_path(self.master)
        self.sidecar = Sidecar.load(self.sidecar_file)
        self._sidecar_saved = self.sidecar.to_json() if self.sidecar_file.is_file() else Sidecar().to_json()
        # Engine upgrade workflow: the project records the engine it was last used with.
        rec = self.sidecar.extra.get("engine", {})
        self.engine_notes: list[str] = []
        if rec and rec.get("dll_sha256") != schema.dll_sha256:
            self.engine_notes.append(
                f"project last used with {rec.get('version', '?')} (sha {rec.get('dll_sha256', '?')[:12]}); "
                f"now {schema.engine_version.split(';')[0]} - results may differ")
        if not self.fastpath:
            self.engine_notes.append("incremental edits disabled: this engine binary is not qualified "
                                     "(run tools/qualify_fastpath.py)")
        self.sidecar.extra["engine"] = {"version": schema.engine_version.split(";")[0],
                                        "dll_sha256": schema.dll_sha256}
        # the record alone does not make the project dirty; it is written with the next save
        self._sidecar_saved = self.sidecar.to_json()

    # ---------------------------------------------------------------- state
    @property
    def engine(self) -> EngineProcess:
        """The Model engine; another one, with the same text, if it stopped by itself."""
        if not self.built.engine.alive and not self.closing:
            self._swap(self._build())
        return self.built.engine

    @property
    def doc(self) -> Document:
        return self.built.doc

    @property
    def prov(self) -> ProvenanceIndex:
        return self.built.prov

    @property
    def objects(self) -> dict[str, list[str]]:
        return self.built.objects

    def _on_disk(self, key: str) -> str:
        """Sha of a file as it is on disk now, "" if it is not there (read again only if touched)."""
        path = self.paths[key]
        try:
            st = os.stat(path)
            sig = st.st_size, st.st_mtime_ns
            if self._seen.get(key, (None,))[0] != sig:
                self._seen[key] = sig, _sha(Path(path).read_bytes())
        except OSError:
            self._seen.pop(key, None)
            return ""
        return self._seen[key][1]

    def overlay(self) -> dict[str, bytes]:
        """The files an engine must take from memory: the disk has something else."""
        return {self.paths[k]: v for k, v in self.buffers.items() if _sha(v) != self._on_disk(k)}

    def dirty_files(self) -> list[str]:
        return sorted(self.paths[k] for k, v in self.buffers.items() if _sha(v) != self.disk_sha.get(k))

    def changed_outside(self) -> list[str]:
        """Files that another program changed (or removed) since they were read or saved here."""
        return sorted(self.paths[k] for k in self.buffers if self._on_disk(k) != self.disk_sha.get(k))

    def keep_mine(self) -> None:
        """Go on with the version in memory: the next save writes it over the other one."""
        for k in self.buffers:
            self.disk_sha[k] = self._on_disk(k)

    @property
    def layout_dirty(self) -> bool:
        return self.sidecar.to_json() != self._sidecar_saved

    @property
    def is_dirty(self) -> bool:
        return bool(self.dirty_files()) or self.layout_dirty

    @property
    def layout(self) -> dict[str, tuple[float, ...]]:
        return self.sidecar.positions

    def set_unit(self, unit: float) -> None:
        """Fix the length scale of the drawing; on its own it is nothing to save."""
        dirty = self.layout_dirty
        self.sidecar.unit = unit
        if not dirty:
            self._sidecar_saved = self.sidecar.to_json()

    def _set_layout(self, values: dict) -> None:
        for bus, pos in values.items():
            if pos is None:
                self.sidecar.positions.pop(bus, None)
            else:
                self.sidecar.positions[bus] = tuple(float(v) for v in pos)

    # ------------------------------------------------------------- building
    def open(self) -> _Built:
        built = self._build()
        self._swap(built)
        return built

    def _build(self) -> _Built:
        engine = self.pool.acquire("model")
        overlay = self.overlay()
        try:
            report = engine.call("replay", str(self.master), self.profile, self.guard, overlay)
            objects = engine.call("class_names")
            doc = Document.from_report(report, overlay)
        except Exception:
            engine.close()
            raise
        for sf in doc.files:
            key = norm(str(sf.path))
            self.paths.setdefault(key, str(sf.path))
            if key not in self.buffers:
                self.buffers[key] = sf.to_bytes()
                self.disk_sha[key] = sf.sha256                       # (from_report checked it is what the engine read)
        return _Built(engine, doc, objects, self.schema)

    def _swap(self, built: _Built) -> None:
        old, self.built = self.built, built
        self.builds += 1
        if old is not None:
            old.engine.close()

    def planner(self) -> EditPlanner:
        b = self.built
        return EditPlanner(b.doc, b.prov, b.writers, self.schema, b.objects, self.root)

    @staticmethod
    def _health(b: _Built) -> tuple[int, bool]:
        return len(b.doc.report.errors), b.doc.report.aborted

    # ---------------------------------------------------------- transactions
    def apply(self, intents, label: str = "", *, rollback_on_error: bool = True,
              layout: dict | None = None, merge: bool = False) -> TxResult:
        """Apply intents (and optional layout positions) as one undoable transaction.

        ``layout`` maps buses and elements to positions as in the sidecar (None removes one); a
        layout-only transaction does not touch the engine.  ``merge`` folds the
        transaction into the previous undo entry (e.g. copy + repair).  New names come
        after the other intents: all of them, or nothing.  A property without a value goes out of
        the script: OpenDSS stops reading a statement at an empty one, and says nothing.
        """
        intents = [Unset(i.cls, i.name, (i.prop,), i.winding, i.force) if isinstance(i, SetProperty) and not i.value.strip() else i
                   for i in (intents if isinstance(intents, (list, tuple)) else [intents])]
        label = label or ", ".join(type(i).__name__ for i in intents) or "Layout"
        layout = {k.lower(): v for k, v in (layout or {}).items()}
        if not intents:
            layout_before = {k: self.sidecar.positions.get(k) for k in layout}
            self._set_layout(layout)
            self._push(Transaction(label, [], (), layout_before, layout), merge)
            return TxResult(True, label)
        if any(isinstance(i, (Rename, RenameBus)) for i in intents):
            return self._rename(intents, label, layout)
        planner = self.planner()
        inc = self._incremental_candidate(intents) if self.incremental_enabled and not layout else None
        if inc is not None:
            return self._apply_incremental(planner, intents[0], inc, label, merge)
        edits, notes = [], []
        for it in intents:
            plan = planner.plan(it)               # PlanError propagates: nothing changed
            edits += plan.edits
            notes += plan.notes
        is_raw = all(isinstance(i, RawText) for i in intents)
        return self._commit(intents, edits, notes, label, layout, merge, rollback_on_error and not is_raw)

    def _commit(self, intents, edits, notes: list[str], label: str, layout: dict, merge: bool, strict: bool = True,
                compare=None, renamed: dict[str, str] | None = None) -> TxResult:
        """Rebuild with these edits.  ``strict``: the engine must not find more errors than before.
        ``compare(engine)``: what else is wrong with the new one, if anything."""
        renamed = renamed or {}
        layout_before = {k: self.sidecar.positions.get(k) for k in layout}
        applied = apply_edits(self.buffers, edits)
        before, built = self._health(self.built), None
        try:
            built = self._build()
            after, wrong = self._health(built), []
            if strict and (after[0] > before[0] or (after[1] and not before[1])):
                wrong = ["rolled back: the engine rejected the edit"] + [
                    f"{built.doc.location(s)}: {s.message.strip().splitlines()[0][:160]}" for s in built.doc.report.errors][-3:]
                if built.doc.report.aborted:
                    wrong.append(built.doc.report.abort_reason)
            elif compare is not None:
                wrong = compare(built.engine)
        except Exception:
            undo_applied(self.buffers, applied)
            if built is not None:
                built.engine.close()
            raise
        if wrong:
            built.engine.close()
            undo_applied(self.buffers, applied)
            return TxResult(False, label, notes, wrong, rolled_back=True)
        self._swap(built)
        self._set_layout(layout)
        self._push(Transaction(label, applied, tuple(intents), layout_before, layout, renamed=renamed), merge)
        return TxResult(True, label, list(dict.fromkeys(notes)), self._verify_intents(intents), renamed=renamed)

    def _rename(self, intents, label: str, layout: dict) -> TxResult:
        """New names, after whatever else was typed with them, as one entry of the undo stack."""
        names = [i for i in intents if isinstance(i, (Rename, RenameBus))]
        others = [i for i in intents if i not in names]
        for it in names:
            check(self.planner(), it, self.bus_names())            # refused before anything is done
        before = self.revision, self.model_revision
        first = self.apply(others, label) if others else None
        if first is not None and not first.ok:
            return first

        def take_back() -> None:                                    # as if it had never been there
            if first is not None:
                self.undo()
                self.redo_stack.pop()
                self.revision, self.model_revision = before

        try:
            for it in names if first is not None else ():             # the others may have made one with this name
                check(self.planner(), it, self.bus_names())
            r = Renaming(self.planner(), self.state_dump(), names)
            plan, at = r.plan(), self.sidecar.positions
            keys = {k: new for k, new in r.keys.items() if k != new and (k in at or new in at)}      # (new: it was deleted once)
            layout = {**{new: at.get(k) for k, new in keys.items()}, **dict.fromkeys(keys), **layout}

            def compare(engine: EngineProcess) -> list[str]:
                wrong = r.differences(engine.call("state_dump"))
                return r.refusal(wrong) if wrong else []

            done = self._commit(names, plan.edits, plan.notes, label, layout, first is not None, compare=compare, renamed=r.keys)
        except Exception:
            take_back()
            raise
        if not done.ok:
            take_back()
        else:
            if first is not None:
                done.notes, done.diagnostics = first.notes + done.notes, first.diagnostics + done.diagnostics
            done.diagnostics += r.left
        return done

    def bus_names(self) -> set[str]:
        """Lower-case names of the engine's buses (read once per build)."""
        if self._bus_names is None or self._bus_names[0] != self.builds:
            self._bus_names = self.builds, {b.lower() for b in self.engine.call("bus_names")}
        return self._bus_names[1]

    # ----------------------------------------------------- incremental path
    def _incremental_candidate(self, intents) -> tuple | None:
        """(Class, name, prop, writer) if the edit qualifies for an engine Edit (plan section 3)."""
        if len(intents) != 1 or not isinstance(intents[0], SetProperty):
            return None
        it = intents[0]
        ci = self.schema.cls(it.cls)
        p = ci.resolve(it.prop) if ci else None
        if p is None or (ci.name.lower(), p.name.lower()) not in self.fastpath or it.winding is not None:
            return None
        if ci.name.lower() in curated.copied_at_assignment():
            return None                                   # other objects copied its data at definition
        b = self.built
        if b.doc.report.aborted:
            return None
        obj = f"{ci.name}.{it.name}".lower()
        stmts = b.prov.by_object.get(obj, [])
        if not stmts:
            return None                                   # engine default object: needs an Edit line
        last = b.writers.last(obj, p.name, 0)
        if last is not None:
            if last.kind != TOKEN or b.prov.resolutions[last.stmt].opaque:
                return None                               # Like=/BatchEdit/command writer: override line
            anchor = last.stmt
        else:
            anchor = max(stmts)                           # the value is appended to the last statement
            if b.prov.resolutions[anchor].opaque:
                return None
        if max(stmts) > anchor:
            return None                                   # a later statement touches the object
        for i in b.prov.batches:
            cls, _pattern = b.prov.resolutions[i].batch
            if i > anchor and cls.lower() == ci.name.lower():
                return None                               # a later BatchEdit on the class
        if any(o.split(".", 1)[0] == ci.name.lower() and any(src == it.name.lower() for _s, _t, src in lk)
               for o, lk in b.writers.likes.items()):
            return None                                   # copied by Like= somewhere
        return ci.name, it.name, p.name, last

    def _apply_incremental(self, planner, it, inc, label, merge) -> TxResult:
        cls, name, prop, last = inc
        plan = planner.plan(it)
        if len(plan.edits) != 1 or b"\n" in plan.edits[0].new:
            return self._rebuild_apply([it], label, merge)
        # A property that was not written before has no value to Edit back to
        # ("never set" is not a value): undoing it rebuilds (old_value None).
        old_value = self.doc.tokens(self.doc.statements[last.stmt])[last.tok].value if last is not None else None
        engine = self.engine
        applied = apply_edits(self.buffers, plan.edits)
        try:
            r = engine.call("command", f"Edit {cls}.{name} {prop}={format_value(it.value)}")
        except EngineCrashed as e:
            undo_applied(self.buffers, applied)
            self._swap(self._build())
            return TxResult(False, label, plan.notes, [f"rolled back: {e}"], rolled_back=True)
        if r.error_code:
            undo_applied(self.buffers, applied)
            self._swap(self._build())                     # the failed Edit may have half-applied
            return TxResult(False, label, plan.notes, ["rolled back: the engine rejected the edit",
                                                       r.error_text.strip().splitlines()[0][:160]],
                            rolled_back=True)
        self._refresh_documents()
        self._push(Transaction(label, applied, (it,), incremental=(cls, name, prop, old_value, it.value)), merge)
        return TxResult(True, label, plan.notes + ["applied incrementally (engine Edit)"],
                        self._verify_intents([it]), incremental=True)

    def _rebuild_apply(self, intents, label, merge) -> TxResult:
        enabled, self.incremental_enabled = self.incremental_enabled, False
        try:
            return self.apply(intents, label, merge=merge)
        finally:
            self.incremental_enabled = enabled

    def _refresh_documents(self) -> None:
        """Token-level edits keep every statement in place: only file bytes change."""
        from dataclasses import replace

        from ..dsl.cst import SourceFile

        doc = self.built.doc
        for i, sf in enumerate(doc.files):
            data = self.buffers[norm(str(sf.path))]
            if data != sf.data:
                new = SourceFile.from_bytes(sf.path, data)
                doc.files[i] = new
                doc.report.files[i] = replace(doc.report.files[i], sha256=new.sha256, size=len(data))

    def _engine_edit(self, tx: "Transaction", value: str) -> None:
        cls, name, prop = tx.incremental[:3]
        if self.built.engine.alive:
            try:
                if not self.built.engine.call("command", f"Edit {cls}.{name} {prop}={format_value(value)}").error_code:
                    self._refresh_documents()
                    return
            except EngineCrashed:
                pass
        self._swap(self._build())                         # should not be needed; stay consistent anyway

    def _push(self, tx: Transaction, merge: bool) -> None:
        if merge and self.undo_stack:
            prev = self.undo_stack[-1]
            prev.applied.extend(tx.applied)
            prev.intents = prev.intents + tx.intents
            for k, v in tx.layout_before.items():
                prev.layout_before.setdefault(k, v)
            prev.layout_after.update(tx.layout_after)
            prev.renamed.update(tx.renamed)
        else:
            self.undo_stack.append(tx)
        self.redo_stack.clear()
        self._advance(tx)

    def _advance(self, tx: Transaction) -> None:
        self.revision += 1
        if tx.applied or tx.intents:
            self.model_revision += 1

    def _verify_intents(self, intents) -> list[str]:
        out = []
        for it in intents:
            if not isinstance(it, SetProperty):
                continue
            ci = self.schema.cls(it.cls)
            p = ci.resolve(it.prop) if ci else None
            if p is None:
                continue
            try:
                if it.winding is not None and self.property_value(ci.name, it.name, "wdg") != str(it.winding):
                    continue                       # the engine would answer for the winding selected last
                got = self.property_value(ci.name, it.name, p.name)
            except EngineCrashed as e:                     # the edit is in; only this check is missing
                out.append(f"{ci.name}.{it.name}.{p.name}: not checked ({e})")
                break
            if got is not None and got != TOO_LONG and not same_value(it.value, got, list_tol=1e-5):
                out.append(f"{ci.name}.{it.name}.{p.name}: requested {it.value!r}, engine has {got!r} "
                           f"(normalized by the engine or overridden later in the script)")
        return out

    def undo(self) -> bool:
        if not self.undo_stack:
            return False
        tx = self.undo_stack[-1]
        self._travel(tx, undo_applied, tx.incremental and tx.incremental[3])
        self._set_layout(tx.layout_before)
        self.redo_stack.append(self.undo_stack.pop())
        self._advance(tx)
        return True

    def redo(self) -> bool:
        if not self.redo_stack:
            return False
        tx = self.redo_stack[-1]
        self._travel(tx, replay_applied, tx.incremental and tx.incremental[4])
        self._set_layout(tx.layout_after)
        self.undo_stack.append(self.redo_stack.pop())
        self._advance(tx)
        return True

    def _travel(self, tx: Transaction, change, value: str | None) -> None:
        """The text and the engine of an undo or redo: both, or (raising) neither.
        ``value``: what an engine Edit has to write; None: rebuild."""
        before = dict(self.buffers)
        change(self.buffers, tx.applied)
        try:
            if value is not None:
                self._engine_edit(tx, value)
            elif tx.applied:
                self._swap(self._build())
        except Exception:
            self.buffers = before
            raise

    # --------------------------------------------------------------- queries
    def property_value(self, cls: str, name: str, prop: str) -> str | None:
        r = self.engine.call("object_properties", cls, name)
        if not r:
            return None
        low = prop.lower()
        for n, v in zip(r["names"], r["values"]):
            if n.lower() == low:
                return v
        return None

    def state_dump(self):
        return self.engine.call("state_dump")

    # ------------------------------------------------------------------ save
    def save(self) -> list[str]:
        """Write every modified file to disk (only those).

        :class:`ChangedOutside` if that would lose what another program wrote: reload,
        or :meth:`keep_mine` and save again."""
        if outside := self.changed_outside():
            raise ChangedOutside(outside)
        written = []
        for key, data in self.buffers.items():
            if _sha(data) != self.disk_sha.get(key):
                path = self.paths[key]
                tmp = path + ".dssdraw-tmp"
                try:
                    with open(tmp, "wb") as f:
                        f.write(data)
                    os.replace(tmp, path)
                except OSError:
                    Path(tmp).unlink(missing_ok=True)
                    raise
                self.disk_sha[key] = _sha(data)
                written.append(path)
        if self.layout_dirty or written:          # a real save also records the engine used
            self.sidecar.save(self.sidecar_file)
            self._sidecar_saved = self.sidecar.to_json()
            written.append(str(self.sidecar_file))
        return written

    # -------------------------------------------------------------- recovery
    def unsaved(self) -> Unsaved | None:
        """What would be lost if the program stopped now (None: nothing)."""
        if not self.is_dirty:
            return None
        files = {self.paths[k]: v for k, v in self.buffers.items() if _sha(v) != self.disk_sha.get(k)}
        return Unsaved(files, dict(self.sidecar.positions), self.sidecar.unit)

    def restore(self, copy: Unsaved) -> TxResult:
        """Bring back what :meth:`unsaved` kept, as one undoable step."""
        edits = []
        for path, data in copy.files.items():
            key = norm(path)
            if key not in self.buffers:                    # its Redirect was not saved, or the file is gone
                self.paths[key], self.buffers[key] = path, Path(path).read_bytes() if Path(path).is_file() else b""
                self.disk_sha[key] = self._on_disk(key)
            if self.buffers[key] != data:
                edits.append(RawText(path, 0, len(self.buffers[key]), data))
        layout = {k: copy.positions.get(k) for k in {*self.sidecar.positions, *copy.positions}
                  if copy.positions.get(k) != self.sidecar.positions.get(k)}
        if copy.unit:
            self.set_unit(copy.unit)
        return self.apply(edits, "Recovered changes", layout=layout)

    def export_native(self, out_dir: str) -> str:
        """The engine's own "Save Circuit" (one file per class + Master.DSS).

        It is the engine's normalized view of the *model*: comments, file
        structure and disabled elements are not kept (OpenDSS behaviour).
        """
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        r = self.engine.call("command", f'save circuit dir="{out_dir}"')
        if r.error_code:
            raise RuntimeError(r.error_text)
        return r.result

    def check_consistency(self) -> list[str]:
        """Debug/test check: a fresh VERIFY engine replaying the same document
        must hold exactly the Model engine's state."""
        verify = self.pool.acquire("verify")
        try:
            verify.call("replay", str(self.master), self.profile, self.guard, self.overlay())
            return self.engine.call("state_dump").diff(verify.call("state_dump"),
                                                        ignore_options=ACTIVE_POINTER_OPTIONS)
        finally:
            verify.close()

    def close(self) -> None:
        if self.built is not None:
            self.built.engine.close()
            self.built = None


__all__ = ["ProjectSession", "TxResult", "Transaction", "PlanError", "ChangedOutside", "Unsaved", "same_value"]
