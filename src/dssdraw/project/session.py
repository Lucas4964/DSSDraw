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

Undo/redo re-apply recorded byte edits through the same rebuild.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..engine import EngineProcess, Profile
from ..engine.pool import EnginePool
from ..schema.infer import array_guard
from ..schema.model import Schema
from .document import Document
from .edits import AppliedEdit, apply_edits, norm, replay_applied, undo_applied
from .planner import EditPlanner, PlanError, RawText, SetProperty
from .provenance import ProvenanceIndex, build_provenance
from .sidecar import Sidecar, sidecar_path
from .writers import PropertyWriters, build_writers


@dataclass
class Transaction:
    label: str
    applied: list[AppliedEdit]
    intents: tuple = ()
    layout_before: dict = field(default_factory=dict)     # bus -> (x, y) | None (absent)
    layout_after: dict = field(default_factory=dict)


@dataclass
class TxResult:
    ok: bool
    label: str
    notes: list[str] = field(default_factory=list)
    diagnostics: list[str] = field(default_factory=list)
    rolled_back: bool = False


@dataclass
class _Built:
    engine: EngineProcess
    doc: Document
    prov: ProvenanceIndex
    writers: PropertyWriters
    objects: dict[str, list[str]]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


_NUM = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")


def same_value(requested: str, engine: str) -> bool:
    """Loose comparison of a requested value with the engine's formatting."""
    a, b = requested.strip().strip("[](){}\"'").lower(), engine.strip().strip("[](){}\"'").lower()
    if a == b:
        return True
    ta = [x for x in re.split(r"[\s,|]+", a) if x]
    tb = [x for x in re.split(r"[\s,|]+", b) if x]
    if len(ta) == len(tb) and ta:
        for x, y in zip(ta, tb):
            if _NUM.match(x) and _NUM.match(y):
                if abs(float(x) - float(y)) > 1e-9 * max(1.0, abs(float(x))):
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
        self.undo_stack: list[Transaction] = []
        self.redo_stack: list[Transaction] = []
        self.revision = 0
        self.built: _Built | None = None
        self.sidecar_file = sidecar_path(self.master)
        self.sidecar = Sidecar.load(self.sidecar_file)
        self._sidecar_saved = self.sidecar.to_json() if self.sidecar_file.is_file() else Sidecar().to_json()

    # ---------------------------------------------------------------- state
    @property
    def engine(self) -> EngineProcess:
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

    def overlay(self) -> dict[str, bytes]:
        return {self.paths[k]: v for k, v in self.buffers.items() if _sha(v) != self.disk_sha.get(k)}

    def dirty_files(self) -> list[str]:
        return sorted(self.overlay())

    @property
    def layout_dirty(self) -> bool:
        return self.sidecar.to_json() != self._sidecar_saved

    @property
    def is_dirty(self) -> bool:
        return bool(self.overlay()) or self.layout_dirty

    @property
    def layout(self) -> dict[str, tuple[float, float]]:
        return self.sidecar.positions

    def _set_layout(self, values: dict) -> None:
        for bus, pos in values.items():
            if pos is None:
                self.sidecar.positions.pop(bus, None)
            else:
                self.sidecar.positions[bus] = (float(pos[0]), float(pos[1]))

    # ------------------------------------------------------------- building
    def open(self) -> _Built:
        built = self._build()
        self._swap(built)
        return built

    def _build(self) -> _Built:
        engine = self.pool.acquire("model")
        try:
            report = engine.call("replay", str(self.master), self.profile, self.guard, self.overlay())
            objects = engine.call("class_names")
            doc = Document.from_report(report, self.overlay())
            prov = build_provenance(doc, list(self.schema.classes) + ["Solution"])
            writers = build_writers(doc, prov, self.schema, objects)
        except Exception:
            engine.close()
            raise
        for sf in doc.files:
            key = norm(str(sf.path))
            self.paths.setdefault(key, str(sf.path))
            if key not in self.buffers:
                self.buffers[key] = sf.to_bytes()
                self.disk_sha[key] = _sha(Path(sf.path).read_bytes()) if Path(sf.path).is_file() else ""
        return _Built(engine, doc, prov, writers, objects)

    def _swap(self, built: _Built) -> None:
        old, self.built = self.built, built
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

        ``layout`` maps bus names to (x, y) (None removes a position); a
        layout-only transaction does not touch the engine.  ``merge`` folds the
        transaction into the previous undo entry (e.g. copy + repair).
        """
        intents = list(intents) if isinstance(intents, (list, tuple)) else [intents]
        label = label or ", ".join(type(i).__name__ for i in intents) or "Layout"
        layout = {k.lower(): v for k, v in (layout or {}).items()}
        layout_before = {k: self.sidecar.positions.get(k) for k in layout}
        if not intents:
            self._set_layout(layout)
            self._push(Transaction(label, [], (), layout_before, layout), merge)
            return TxResult(True, label)
        planner = self.planner()
        edits, notes = [], []
        for it in intents:
            plan = planner.plan(it)               # PlanError propagates: nothing changed
            edits += plan.edits
            notes += plan.notes
        applied = apply_edits(self.buffers, edits)
        before = self._health(self.built)
        try:
            built = self._build()
        except Exception:
            undo_applied(self.buffers, applied)
            raise
        after = self._health(built)
        is_raw = all(isinstance(i, RawText) for i in intents)
        if rollback_on_error and not is_raw and (after[0] > before[0] or (after[1] and not before[1])):
            new_errors = [f"{built.doc.location(s)}: {s.message.strip().splitlines()[0][:160]}"
                          for s in built.doc.report.errors][-3:]
            if built.doc.report.aborted:
                new_errors.append(built.doc.report.abort_reason)
            built.engine.close()
            undo_applied(self.buffers, applied)
            return TxResult(False, label, notes, ["rolled back: the engine rejected the edit"] + new_errors,
                            rolled_back=True)
        self._swap(built)
        self._set_layout(layout)
        diagnostics = self._verify_intents(intents)
        self._push(Transaction(label, applied, tuple(intents), layout_before, layout), merge)
        return TxResult(True, label, notes, diagnostics)

    def _push(self, tx: Transaction, merge: bool) -> None:
        if merge and self.undo_stack:
            prev = self.undo_stack[-1]
            prev.applied.extend(tx.applied)
            prev.intents = prev.intents + tx.intents
            for k, v in tx.layout_before.items():
                prev.layout_before.setdefault(k, v)
            prev.layout_after.update(tx.layout_after)
        else:
            self.undo_stack.append(tx)
        self.redo_stack.clear()
        self.revision += 1

    def _verify_intents(self, intents) -> list[str]:
        out = []
        for it in intents:
            if not isinstance(it, SetProperty):
                continue
            ci = self.schema.cls(it.cls)
            p = ci.resolve(it.prop) if ci else None
            if p is None or (it.winding not in (None, 1) and p.name.lower() != "wdg"):
                continue                           # per-winding reads need the winding selected
            got = self.property_value(ci.name, it.name, p.name)
            if got is not None and not same_value(it.value, got):
                out.append(f"{ci.name}.{it.name}.{p.name}: requested {it.value!r}, engine has {got!r} "
                           f"(normalized by the engine or overridden later in the script)")
        return out

    def undo(self) -> bool:
        if not self.undo_stack:
            return False
        tx = self.undo_stack.pop()
        undo_applied(self.buffers, tx.applied)
        if tx.applied:
            self._swap(self._build())
        self._set_layout(tx.layout_before)
        self.redo_stack.append(tx)
        self.revision += 1
        return True

    def redo(self) -> bool:
        if not self.redo_stack:
            return False
        tx = self.redo_stack.pop()
        replay_applied(self.buffers, tx.applied)
        if tx.applied:
            self._swap(self._build())
        self._set_layout(tx.layout_after)
        self.undo_stack.append(tx)
        self.revision += 1
        return True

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
        """Write every modified file to disk (only those)."""
        written = []
        for key, data in self.buffers.items():
            if _sha(data) != self.disk_sha.get(key):
                path = self.paths[key]
                tmp = path + ".dssdraw-tmp"
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, path)
                self.disk_sha[key] = _sha(data)
                written.append(path)
        if self.layout_dirty:
            self.sidecar.save(self.sidecar_file)
            self._sidecar_saved = self.sidecar.to_json()
            written.append(str(self.sidecar_file))
        return written

    def check_consistency(self) -> list[str]:
        """Debug/test check: a fresh VERIFY engine replaying the same document
        must hold exactly the Model engine's state."""
        verify = self.pool.acquire("verify")
        try:
            verify.call("replay", str(self.master), self.profile, self.guard, self.overlay())
            return self.engine.call("state_dump").diff(verify.call("state_dump"))
        finally:
            verify.close()

    def close(self) -> None:
        if self.built is not None:
            self.built.engine.close()
            self.built = None


__all__ = ["ProjectSession", "TxResult", "Transaction", "PlanError", "same_value"]
