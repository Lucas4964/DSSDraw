"""ProjectController: orchestrates engines, document and model for the UI.

Threads:

* **session thread** (one worker): every operation on the
  :class:`~dssdraw.project.session.ProjectSession` - open, transactions,
  undo/redo, save and Model-engine reads - runs here, in order, so the UI
  never talks to an engine that is being swapped by a rebuild;
* **study thread**: solving on the Study engine, which may take long.

Engines (plan, principle 2):

* **Model engine (M)** - owned by the session, rebuilt from the document on
  every transaction; never solves.  Values shown as "Defined".
* **Study engine (S)** - rebuilt from the same document (in-memory edits
  included) for studies and console queries.  Values shown as "Operating".
"""

from __future__ import annotations

import sys
import time
import traceback
from collections.abc import Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QEventLoop, QObject, QTimer, pyqtSignal

from ..engine import EngineProcess, Profile
from ..engine.commands import CommandCatalog
from ..engine.ddll import CommandResult
from ..engine.pool import EnginePool
from ..layout.coords import displayed, pinned_positions, same_topology
from ..layout.elements import typical_unit
from ..model.circuit import CircuitModel
from ..project import arrangement, circuit, connection, line_geometry
from ..project.cables import CLASS as CABLES
from ..project.cables import Cable, capitals
from ..project.document import Document
from ..project.operations import Operations
from ..project.planner import ConsoleStmt, Delete, NeedsConfirmation, PlanError, SetProperty, Unset
from ..project.provenance import ProvenanceIndex
from ..project.renaming import why_fixed
from ..project.session import ChangedOutside, ProjectSession, TxResult, Unsaved
from ..project.tables import read_table
from ..project.writers import written_props
from ..results.quantities import Values
from ..schema import curated
from ..schema.infer import array_guard
from ..schema.model import PC, PD, SOURCE, Schema
from ..schema.registry import load_schema
from .line_engine import Calculator, LineEngine
from .recording import NEW, RUNNING, Recording
from .recovery import RecoveryCopy

# Console commands that change the circuit but are session settings rather
# than circuit content: they run on the Study engine only.
_CONSOLE_SESSION_ONLY = {"set", "select"}
_DETAILS = ("elements", "sequence", "meters", "monitors", "profile", "values")     # tables and curves of a solution
CRLF = "\r\n"
AT_ONCE = 8              # calls sent to an engine without waiting: many more fill its pipe both ways, and it stops


@dataclass
class LoadedProject:
    master: Path
    doc: Document
    model: CircuitModel
    objects: dict[str, list[str]]
    session: ProjectSession
    revision: int = 0
    layout: dict = None
    model_revision: int = 0            # unchanged by layout-only edits: results stay valid
    unit: float = 1.0                  # length scale of symbols and computed element positions
    renamed: dict[str, str] = field(default_factory=dict)     # by this change: bus or "class.name" -> new (small letters)
    codes: arrangement.Codes = field(default_factory=dict)    # the LineCodes that a line can have
    geometries: line_geometry.Geometries = field(default_factory=dict)

    def choices(self, found: Iterable[Cable] = ()) -> line_geometry.Choices:
        """What its lines can be made of.  ``found``: the cables of a file, besides its own."""
        own = {n.lower(): capitals(n) for n in self.objects.get(CABLES, ())}
        more = {c.name.lower(): c.name for c in found if not c.problem}
        return line_geometry.Choices(self.geometries, own | {low: n for low, n in more.items() if low not in own}, self.codes)

    def named(self, what: tuple | None) -> tuple | None:
        """How something of the previous revision is called now: (class, name), (class, names) or ("", bus)."""
        if what is None or not self.renamed:
            return what
        cls, name = what
        if isinstance(name, tuple):
            return cls, tuple(self.named((cls, n))[1] for n in name)
        new = self.renamed.get((f"{cls}.{name}" if cls else name).lower())
        if new is None:
            return what
        j = self.model.bus_index.get(new)
        return (cls, new.partition(".")[2]) if cls else ("", new if j is None else self.model.bus_names[j])

    @property
    def engine(self) -> EngineProcess:
        return self.session.engine

    @property
    def prov(self) -> ProvenanceIndex:
        """Statement provenance (computed on first use - session thread only)."""
        return self.session.prov


class FutureBridge(QObject):
    """Deliver a concurrent Future's completion to a callback on the GUI thread."""

    _done = pyqtSignal(object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._done.connect(lambda cb, fut: cb(fut))

    def watch(self, fut: Future, cb) -> None:
        fut.add_done_callback(lambda f: sip.isdeleted(self) or self._done.emit(cb, f))      # (the window may be gone)


# A thread waiting for the GIL asks the holder to drop it after the switch
# interval.  On Windows that wait is rounded to whole milliseconds and then to
# the timer tick (~15 ms), so while the session thread runs Python (provenance
# after open, a rebuild) every GUI call into Qt that releases the GIL costs up
# to ~15 ms to get it back: measured 60-130 ms frames on IEEE 8500 instead of
# 2 ms.  Below 1 ms the wait rounds to zero and the GUI gets the GIL back at
# once; background throughput was unchanged in the same measurement.
GIL_SWITCH_INTERVAL = 0.0005


def _responsive_gil() -> None:
    if sys.getswitchinterval() > GIL_SWITCH_INTERVAL:
        sys.setswitchinterval(GIL_SWITCH_INTERVAL)


class ProjectController(QObject):
    schema_ready = pyqtSignal(object)
    project_loaded = pyqtSignal(object)      # a new project was opened
    model_changed = pyqtSignal(object)       # the document/model changed (transaction, undo, redo)
    provenance_ready = pyqtSignal()          # provenance/writers derived (after open)
    tx_done = pyqtSignal(object)             # TxResult of every transaction attempt
    dirty_changed = pyqtSignal(bool)
    solved = pyqtSignal(object)
    study_started = pyqtSignal(str)          # a calculation: Solve or a study
    study_finished = pyqtSignal(bool)
    message = pyqtSignal(str, str)           # level ('info'|'warning'|'error'|'debug'), text
    busy = pyqtSignal(bool, str)
    outside_changed = pyqtSignal(list, bool)  # files another program changed; a save is waiting for the answer
    save_failed = pyqtSignal(str)
    recovery_found = pyqtSignal(object, float)   # Unsaved, when: left by a program that did not close the circuit

    def __init__(self, parent=None):
        super().__init__(parent)
        _responsive_gil()
        self.bridge = FutureBridge(self)
        self.session_exec = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dssdraw-session")
        self.study_exec = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dssdraw-study")
        self.record_exec = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dssdraw-record")
        self.line_exec = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dssdraw-lines")
        self.engines: EnginePool | None = None
        self.schema: Schema | None = None
        self.project: LoadedProject | None = None
        self.study: EngineProcess | None = None
        self.study_revision = -1
        self._overlay: dict[str, bytes] = {}          # with these edits the Study engine was built...
        self._told: list[tuple[str, int]] = []        # ...and these commands, with their errors, changed it since
        self.results: dict | None = None
        self.recording: Recording | None = None       # of the last calculation
        self.line_engine: LineEngine | None = None    # of the window that makes LineCodes
        self.calculator = Calculator(self)            # of the LineCodes that an edit needs; used on the session thread only
        self.study_running = False           # also during a plain Solve, or while the instants are recorded
        self._cancelled = False
        self._catalog: CommandCatalog | None = None
        self.closed = False
        self.edits_running = 0               # sent to the session thread, not answered in the GUI yet
        # the model of the session's current state and the (session, build) it was
        # read from; used on the session thread only (``project`` lags behind while
        # transactions are queued)
        self._session_model: tuple[tuple, CircuitModel] | None = None
        self._session_codes: tuple[tuple, arrangement.Codes, line_geometry.Geometries] | None = None
        self.recovery: RecoveryCopy | None = None
        self._recovery_timer = QTimer(self, singleShot=True, interval=1500)
        self._recovery_timer.timeout.connect(self._write_recovery)

    # ------------------------------------------------------------ helpers
    def _run(self, executor: ThreadPoolExecutor, label: str, job, on_ok, quiet: bool = False, on_end=None,
             on_error=None) -> Future:
        """``on_ok(value)`` when the job succeeds; ``on_end()`` in any case, last.
        ``on_error(exception)``: True if there is nothing more to say about it."""
        if not quiet:
            self.busy.emit(True, label)
        fut = executor.submit(job)

        def done(f: Future) -> None:
            # a job may finish after shutdown (e.g. provenance derived while the
            # window closes): its result has no one to go to
            if self.closed or sip.isdeleted(self):
                return
            if not quiet:
                self.busy.emit(False, "")
            try:
                finish(f)
            finally:
                if on_end is not None:
                    on_end()

        def finish(f: Future) -> None:
            try:
                value = f.result()
            except PlanError as e:
                if on_error is not None and on_error(e):
                    return
                self.message.emit("error", f"{label}: {e}")
                self.tx_done.emit(TxResult(False, label, diagnostics=[str(e)]))
                return
            except Exception as e:  # noqa: BLE001 - surfaced to the user
                if on_error is not None and on_error(e):
                    return
                self.message.emit("error", f"{label}: {e}")
                self.message.emit("debug", traceback.format_exc())
                return
            on_ok(value)

        self.bridge.watch(fut, done)
        return fut

    def _run_edit(self, label: str, job, on_ok, on_end=None, quiet: bool = False, on_error=None) -> Future:
        """An edit of the circuit; ``wait_for_edits`` knows about it."""
        self.edits_running += 1

        def end() -> None:
            self.edits_running -= 1
            if on_end is not None:
                on_end()

        return self._run(self.session_exec, label, job, on_ok, quiet, end, on_error)

    def wait_for_edits(self) -> None:
        """Return once every edit sent so far was taken or refused and the window knows it.
        The program keeps painting meanwhile, but takes no clicks or keys."""
        while self.edits_running and not self.closed:
            loop = QEventLoop()
            self.bridge.watch(self.session_exec.submit(lambda: None), lambda _f: loop.quit())
            loop.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

    def _pool(self) -> EnginePool:
        if self.engines is None:
            self.engines = EnginePool(spares=1)
        return self.engines

    @property
    def session(self) -> ProjectSession | None:
        return self.project.session if self.project else None

    @property
    def catalog(self) -> CommandCatalog:
        if self._catalog is None:
            self._catalog = CommandCatalog([c.name for c in self.schema.commands])
        return self._catalog

    # -------------------------------------------------------------- schema
    def start(self) -> Future:
        def job():
            self._pool()
            return load_schema()

        def ok(schema: Schema) -> None:
            self.schema = schema
            self.schema_ready.emit(schema)
            self.message.emit("info", f"Engine: {schema.engine_version.split(';')[0]} - "
                                      f"{len(schema.classes)} classes, "
                                      f"{sum(len(c.properties) for c in schema.classes.values())} properties")
            for c in schema.classes.values():
                if c.probe_error and not c.properties:
                    self.message.emit("info", f"{c.name}: {c.probe_error}")

        return self._run(self.study_exec, self.tr("Starting OpenDSS engine"), job, ok)

    # ------------------------------------------------------- project state
    def _model(self, s: ProjectSession) -> CircuitModel:
        """The circuit model of the session's current engine (session thread).

        Queried once per engine build: an incremental edit cannot change the
        topology (bus and structural properties never take that path)."""
        key = (s, s.builds)
        if self._session_model is None or self._session_model[0] != key:
            self._session_model = key, CircuitModel.from_topology(s.engine.call("topology"))
        return self._session_model[1]

    def _snapshot(self, s: ProjectSession, renamed: dict[str, str] | None = None) -> LoadedProject:
        """Runs on the session thread: everything the UI needs after a change."""
        key = (s, s.model_revision)
        if self._session_codes is None or self._session_codes[0] != key:
            self._session_codes = key, arrangement.line_codes(s), line_geometry.read_circuit(s)
        return LoadedProject(s.master, s.doc, self._model(s), s.objects, s, s.revision, dict(s.layout),
                             s.model_revision, s.sidecar.unit, renamed or {}, *self._session_codes[1:])

    def _transact(self, s: ProjectSession, intents, label: str, **kw) -> TxResult:
        """``session.apply`` that also keeps the drawing still: when the topology
        changed, the computed positions on the screen become stored ones, in the
        same undo entry.  Runs on the session thread."""
        before, builds, layout_before = self._model(s), s.builds, dict(s.layout)
        r = s.apply(intents, label, **kw)
        if r.ok and s.builds != builds and not same_topology(before, self._model(s)):
            after = self._model(s)
            pins: dict = pinned_positions(before, after, s.layout, layout_before, s.sidecar.unit, r.renamed)
            if any(isinstance(i, Delete) for i in (intents if isinstance(intents, (list, tuple)) else [intents])):
                pins.update({k: None for k in s.layout                 # what is gone loses its position
                             if k in before.elem_index and k not in after.elem_index
                             or k in before.bus_index and k not in after.bus_index})
            if pins:
                s.apply([], r.label, layout=pins, merge=True)
        return r

    def open(self, master: str | Path) -> Future:
        master = Path(master).resolve()

        def job() -> LoadedProject:
            schema = self.schema or load_schema()
            old = self.session
            s = ProjectSession(master, schema, self._pool())
            s.open()
            if old is not None:
                old.close()
            m = self._model(s)
            if s.sidecar.unit is None:
                x, y, _ = displayed(m, s.layout)
                s.set_unit(typical_unit(m, x, y))
            return self._snapshot(s)

        def ok(p: LoadedProject) -> None:
            self.project = p
            self._drop_study()
            rep = p.doc.report
            self.message.emit("info", f"Opened {p.master.name}: {len(rep.files)} files, {len(rep.statements)} "
                                      f"statements, {p.model.n_buses} buses, {len(p.model.elem_names)} elements "
                                      f"({rep.elapsed:.2f} s replay)")
            self._report_diagnostics(p)
            for note in p.session.engine_notes:
                self.message.emit("warning", note)
            self.project_loaded.emit(p)
            self._derive_in_background(p.session)
            self.dirty_changed.emit(False)
            self._start_recovery(p.master)

        return self._run(self.session_exec, self.tr("Opening %s") % master.name, job, ok)

    # ------------------------------------------------------------ recovery
    def _start_recovery(self, master: Path) -> None:
        self._recovery_timer.stop()
        if self.recovery is not None:
            self.recovery.close()
        try:
            self.recovery = RecoveryCopy(master)
        except OSError as e:
            self.recovery = None
            self.message.emit("warning", self.tr("No recovery copy of unsaved changes: %s") % e)
            return
        if not self.recovery.mine:
            self.message.emit("warning", self.tr("%s is also open in another dssdraw window") % master.name)
        elif (found := self.recovery.read()) is not None:
            self.recovery_found.emit(*found)

    def _write_recovery(self) -> None:
        s, copy = self.session, self.recovery
        if s is None or copy is None or not copy.mine:
            return

        def job() -> float:
            t = time.perf_counter()
            copy.write(s.unsaved())
            return time.perf_counter() - t

        def ok(seconds: float) -> None:                 # a large circuit: less often, so edits do not wait for it
            self._recovery_timer.setInterval(int(max(1500, 20_000 * seconds)))

        self._run(self.session_exec, self.tr("Recovery copy"), job, ok, quiet=True)

    def restore(self, copy: Unsaved) -> Future | None:
        s = self.session
        if s is None:
            return None

        def job():
            try:
                return s.restore(copy), self._snapshot(s)
            except Exception as e:
                if self.recovery is None:
                    raise
                raise RuntimeError(self.tr("%s. The recovered files are in %s") % (e, self.recovery.set_aside(copy))) from e

        return self._run_edit(self.tr("Recovering"), job, self._after_tx)

    def drop_recovery(self) -> None:
        if self.recovery is not None:
            self.recovery.write(None)

    def _report_diagnostics(self, p: LoadedProject) -> None:
        rep = p.doc.report
        for st in rep.errors:
            self.message.emit("warning", f"{p.doc.location(st)}: {st.message.strip().splitlines()[0][:200]}")
        if rep.aborted:
            self.message.emit("error", f"Script aborted (as OpenDSS would): {rep.abort_reason}")

    def _derive_in_background(self, s: ProjectSession) -> None:
        """Provenance and property writers, after the circuit is on screen.
        Queued on the session thread, so any edit waits for it."""
        def job():
            prov = s.prov
            s.built.writers
            return [f"{s.doc.location(s.doc.statements[r.index])}: {r.note}" for r in prov.opaque]

        def ok(notes):
            for n in notes:
                self.message.emit("warning", n)
            self.provenance_ready.emit()

        self._run(self.session_exec, "", job, ok, quiet=True)

    def _report_new_diagnostics(self, old: LoadedProject | None, new: LoadedProject) -> None:
        """Errors that appeared with this revision (by file, line text and message)."""
        def keyed(p: LoadedProject | None) -> set[tuple]:
            if p is None:
                return set()
            return {(str(p.doc.files[s.file].path), p.doc.line_bytes(s), s.message) for s in p.doc.report.errors}

        before = keyed(old)
        for s in new.doc.report.errors:
            if (str(new.doc.files[s.file].path), new.doc.line_bytes(s), s.message) not in before:
                self.message.emit("warning", f"{new.doc.location(s)}: {s.message.strip().splitlines()[0][:200]}")
        rep = new.doc.report
        was_aborted = old.doc.report.aborted if old else False
        if rep.aborted and (not was_aborted or rep.abort_reason != old.doc.report.abort_reason):
            self.message.emit("error", f"Script aborted (as OpenDSS would): {rep.abort_reason}")
        elif was_aborted and not rep.aborted:
            self.message.emit("info", "The script runs to the end again.")

    # --------------------------------------------------------- transactions
    def apply(self, intents, label: str = "", layout: dict | None = None, merge: bool = False) -> Future | None:
        s = self.session
        if s is None:
            return None

        def job():
            r = self._transact(s, intents, label, layout=layout, merge=merge)
            return r, (self._snapshot(s, r.renamed) if r.ok else None)

        return self._run_edit(label or self.tr("Editing"), job, self._after_tx)

    # Asked before a variable or an expression of the script is replaced by a value: text -> bool
    confirm_expression = None

    def edit(self, label: str, build, post=None, on_done=None, on_end=None, force: bool = False) -> Future | None:
        """Graphical edit: ``build(ops) -> (intents, layout, info)`` runs on the session
        thread (unique names, new buses); ``post(ops, info) -> intents`` is applied
        after the rebuild and merged into the same undo entry (e.g. copy repair).
        ``on_done(info)`` runs when the engine accepted the edit, ``on_end()`` in any case."""
        s = self.session
        if s is None:
            return None
        again = []

        def job():
            ops = Operations(s)
            intents, layout, info = build(ops)
            if not intents and not layout:
                return TxResult(True, label), None, info           # it is all like that already
            if force:
                intents = [replace(i, force=True) if isinstance(i, (SetProperty, Unset)) else i for i in intents]
            r = self._transact(s, intents, label, layout=layout)
            if r.ok and post is not None:
                fixes = post(ops, info)
                if fixes:
                    r2 = self._transact(s, fixes, label, merge=True)
                    r.notes += r2.notes
                    r.diagnostics += r2.diagnostics
            return r, (self._snapshot(s, r.renamed) if r.ok else None), info

        def ok(value):
            r, snap, info = value
            self._after_tx((r, snap))
            if r.ok and on_done is not None:
                on_done(info)

        def failed(e: Exception) -> bool:
            if force or not isinstance(e, NeedsConfirmation) or self.confirm_expression is None or \
                    not self.confirm_expression(str(e)):
                return False
            again.append(self.edit(label, build, post, on_done, on_end, force=True))
            return True

        return self._run_edit(label, job, ok, lambda: on_end() if on_end and not again else None, on_error=failed)

    def after_edits(self, then) -> Future:
        """``then()`` once the window knows about every edit sent so far."""
        return self._run(self.session_exec, "", lambda: None, lambda _v: then(), quiet=True)

    def read(self, label: str, job) -> Future | None:
        """``job(ops)`` on the session thread, after the edits sent before it.  It changes nothing."""
        s = self.session
        return None if s is None else self._run(self.session_exec, label, lambda: job(Operations(s)), lambda _v: None, quiet=True)

    def delete_objects(self, objects: list[tuple[str, str]], label: str, confirm) -> Future | None:
        """Delete all of these (class, name).  ``confirm(gone, others, stay)`` decides: the ones that can go, the
        others that go with them because they name them, and the ones that stay (see ``Operations.deletion``)."""
        s = self.session
        if s is None:
            return None

        def ok(found: tuple[list[str], list[str], list[str]]) -> None:
            if confirm(*found):
                self.edit(label, lambda ops: (ops.delete(found[0] + found[1]), None, None))

        return self._run_edit(self.tr("Checking dependencies"), lambda: Operations(s).deletion(objects), ok, quiet=True)

    def export_native(self, out_dir: str | Path) -> Future | None:
        s = self.session
        if s is None:
            return None
        return self._run(self.session_exec, self.tr("Exporting"), lambda: s.export_native(str(out_dir)),
                         lambda res: self.message.emit("info", f"Save Circuit: {res}"))

    def new_project(self, master: str | Path, text: bytes | None = None) -> Future:
        """Create a master (by default only ``Clear`` + ``New Circuit``) and open it."""
        master = Path(master)
        if not master.exists():
            name = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in master.stem) or "circuit"
            master.write_bytes(text or f"Clear{CRLF}New Circuit.{name}{CRLF}".encode("ascii"))
        return self.open(master)

    def request_circuit(self, on_result) -> Future | None:
        """The settings of the open circuit (``CircuitInfo``)."""
        s = self.session
        return None if s is None else self._run(self.session_exec, self.tr("Reading the circuit"),
                                                lambda: circuit.read(s), on_result)

    def _after_tx(self, value) -> None:
        r, snap = value
        for n in r.notes:
            self.message.emit("info", f"{r.label}: {n}")
        for d in r.diagnostics:
            self.message.emit("warning" if r.ok else "error", f"{r.label}: {d}")
        if snap is not None:
            self._changed(snap)
        self.tx_done.emit(r)

    def _changed(self, snap: LoadedProject) -> None:
        old = self.project
        self._report_new_diagnostics(old, snap)
        self.project = snap
        if old is None or snap.session is not old.session or snap.model_revision != old.model_revision:
            self.results = None              # results belong to the previous circuit revision
            self.stop_recording()
        self.model_changed.emit(snap)
        self.dirty_changed.emit(snap.session.is_dirty)
        self._recovery_timer.start()

    def _history(self, forward: bool) -> Future | None:
        s = self.session
        if s is None:
            return None

        def job():
            if not (s.redo() if forward else s.undo()):
                return None
            names = (s.undo_stack if forward else s.redo_stack)[-1].renamed
            return self._snapshot(s, names if forward else {new: old for old, new in names.items()})

        def ok(snap):
            if snap is None:
                self.message.emit("info", self.tr("Nothing to redo") if forward else self.tr("Nothing to undo"))
                return
            self._changed(snap)

        return self._run_edit(self.tr("Redo") if forward else self.tr("Undo"), job, ok)

    def undo(self) -> Future | None:
        return self._history(False)

    def redo(self) -> Future | None:
        return self._history(True)

    def save(self, keep_mine: bool = False) -> Future | None:
        """``keep_mine``: write over what another program changed meanwhile."""
        s = self.session
        if s is None:
            return None

        def job():
            if keep_mine:
                s.keep_mine()
            try:
                return s.save(), None
            except (ChangedOutside, OSError) as e:
                return [], e

        def ok(value) -> None:
            written, error = value
            if isinstance(error, ChangedOutside):
                self.outside_changed.emit(error.files, True)
            elif error is not None:
                self.message.emit("error", self.tr("Not saved: %s") % error)
                self.save_failed.emit(str(error))
            else:
                self.message.emit("info", self.tr("Saved: ") + (", ".join(Path(w).name for w in written) or "-"))
                self.dirty_changed.emit(False)
                self._recovery_timer.start()

        return self._run_edit(self.tr("Saving"), job, ok)

    def check_outside(self) -> None:
        """Did another program change the files of the circuit?"""
        s = self.session
        if s is not None and not self.closed:
            self._run(self.session_exec, self.tr("Checking files"), s.changed_outside,
                      lambda files: files and s is self.session and self.outside_changed.emit(files, False), quiet=True)

    def keep_mine(self) -> None:
        s = self.session
        if s is not None:
            self._run_edit(self.tr("Checking files"), s.keep_mine, lambda _v: self.dirty_changed.emit(s.is_dirty), quiet=True)

    # --------------------------------------------------------------- study
    def _drop_study(self) -> None:
        if self.recording is not None:
            self.recording.stop()
        if self.study is not None:
            self.study.close()
        self.study, self.results, self.recording, self.study_revision = None, None, None, -1

    def stop_recording(self) -> None:
        """What was recorded stays."""
        if self.recording is not None and self.recording.state in (NEW, RUNNING):
            self.recording.stop(self.tr("the others were not recorded. Solve again to have them."))

    def _ensure_study(self, overlay: dict[str, bytes], revision: int) -> EngineProcess:
        """Runs on the study thread."""
        if self.study is None or not self.study.alive or self.study_revision != revision:
            if self.study is not None:
                self.study.close()
            s = self._pool().acquire("study")
            self.study, self.study_revision = s, -1          # cancel_study can stop it from here on
            if self._cancelled:
                raise RuntimeError("stopped")
            wrong = self.load(s, self.project.master, overlay)
            if wrong:
                self.message.emit("warning", wrong)
            self.study_revision, self._overlay, self._told = revision, overlay, []
        return self.study

    def load(self, engine: EngineProcess, master: Path, overlay: dict[str, bytes]) -> str:
        """Build the circuit on a fresh engine, with the edits that were not saved.  What went wrong."""
        if overlay:
            rep = engine.call("replay", str(master), Profile.FAITHFUL, array_guard(self.schema), overlay)
            return f"Study build aborted: {rep.abort_reason}" if rep.aborted else ""
        code, msg = engine.call("compile_native", str(master))
        return f"Compile: {msg.strip().splitlines()[0][:200]}" if code else ""

    def _tell(self, study: EngineProcess, line: str) -> CommandResult:
        """A command that changes the Study engine (on the study thread)."""
        r = study.call("command", line)
        self._told.append((line, r.error_code))
        return r

    def _prefixes(self, *categories: str) -> tuple[str, ...]:
        return tuple(f"{c.name}." for c in self.schema.classes.values() if c.category in categories) if self.schema else ()

    def pd_prefixes(self) -> tuple[str, ...]:
        return self._prefixes(PD) or ("Line.", "Transformer.")

    def asked(self) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """The classes of ``queries.element_values``."""
        return self.pd_prefixes(), self._prefixes(PC, SOURCE)

    def _details(self, study: EngineProcess, *more: str) -> dict:
        """The tables and curves of the solution of an engine (on the study thread, where they are also prepared)."""
        got = study.call("study_results", _DETAILS + more, *self.asked())
        got["values"] = Values(got["values"]) if "names" in got["values"] else None
        return got

    def _overlay_and_revision(self) -> tuple[dict[str, bytes], int]:
        s = self.session
        return self.session_exec.submit(lambda: (s.overlay(), s.model_revision)).result()

    def request_powers(self, on_result) -> Future | None:
        """kW of the loads, generators and sources in the solution on the screen (``powers``)."""
        res, study = self.results, self.study
        if res is None or study is None:
            return None
        which = self._prefixes(PC, SOURCE)

        def ok(got: dict) -> None:
            if self.results is res:                    # (another solution asks for its own)
                on_result(got)

        return self._run(self.study_exec, "", lambda: study.call("powers", which), ok, quiet=True)

    def request_details(self, on_result) -> Future | None:
        """Add to ``results`` the tables and curves a plain Solve does not read."""
        res, study = self.results, self.study
        if res is None or study is None:
            return None

        def ok(got: dict) -> None:
            if self.results is res:
                res.update(got)
                on_result()

        return self._run(self.study_exec, self.tr("Reading the results"), lambda: self._details(study), ok)

    def request_options(self, on_result) -> Future | None:
        """What the script leaves set: mode, number, step size, hour, load multiplier, control mode."""
        s = self.session
        if s is None:
            return None

        def job() -> tuple[str, ...]:
            got = s.engine.call("command", "get mode number stepsize hour loadmult controlmode").result or ""
            return tuple(v.strip() for v in got.split(","))

        return self._run(self.session_exec, "", job, lambda got: len(got) == 6 and on_result(got), quiet=True)

    def request_connection(self, cls: str, name: str, on_result) -> Future | None:
        """How an element is connected (``Connection``)."""
        s = self.session
        return None if s is None else self._run(self.session_exec, self.tr("Reading the connection"),
                                                lambda: connection.read(s, cls, name), on_result)

    def request_lines(self, on_result) -> Future | None:
        """The cables, the LineCodes and the arrangements of the circuit (``arrangement.Known``)."""
        s = self.session
        return None if s is None else self._run(self.session_exec, self.tr("Reading the cables"),
                                                lambda: arrangement.read_circuit(s), on_result)

    def request_arrangement(self, name: str, on_result) -> Future | None:
        """One of the arrangements of the circuit, with its LineCode (``arrangement.Opened``)."""
        s = self.session
        return None if s is None else self._run(self.session_exec, self.tr("Reading the cables"),
                                                lambda: arrangement.open_one(s, name), on_result)

    @staticmethod
    def _missing_bases(study: EngineProcess) -> list[tuple[str, float]]:
        """Voltage levels of the circuit that are not among its voltage bases."""
        bases = circuit.bases_from_text(study.call("command", "Get VoltageBases").result or "") or []
        return circuit.missing_bases(study.call("voltage_levels"), [float(b) for b in bases])

    def solve(self) -> Future | None:
        if self.project is None:
            return None

        def job() -> dict:
            overlay, rev = self._overlay_and_revision()
            st = self._ensure_study(overlay, rev)
            r = self._tell(st, "solve")
            res = st.call("solution_results", self.pd_prefixes())
            res["missing_bases"] = self._missing_bases(st)
            res["solve_error"] = (r.error_code, r.error_text)
            res["revision"] = rev
            return res

        def report(res: dict) -> None:
            code, text = res["solve_error"]
            if code:
                self.message.emit("warning", f"Solve: {text.strip().splitlines()[0][:200]}")
            self.message.emit("info" if res["converged"] else "warning",
                              f"Solution {'converged' if res['converged'] else 'did NOT converge'} "
                              f"({res['mode']}, {res['iterations']} iterations)")

        return self._calculate("", self.tr("Solving"), job, report)

    def _calculate(self, name: str, label: str, job, report) -> Future:
        """Run a calculation on the study thread; ``cancel_study`` stops it."""
        if self.recording is not None and self.recording.state == RUNNING:
            self.stop_recording()
        self.study_running, self._cancelled = True, False
        self.study_started.emit(name)

        def with_instants() -> dict:
            res = job()
            res["instants"] = Recording(self, res, self._overlay, list(self._told))
            return res

        def ok(res: dict) -> None:
            if self._cancelled:                          # stopped when it was about to end: its engine is gone
                failed(None)
                return
            self.study_running = False
            if self.recording is not None:
                self.recording.stop()
            self.results, self.recording = res, res["instants"]
            report(res)
            self.study_finished.emit(True)               # first: whoever gets the results may calculate again
            self.solved.emit(res)

        def failed(_e: Exception | None) -> bool:
            self.study_running = False
            self.study_finished.emit(False)
            return self._cancelled                       # the user knows why

        return self._run(self.study_exec, label, with_instants, ok, on_error=failed)

    def run_study(self, spec) -> Future | None:
        """Run a native study on a *fresh* Study engine (current document revision)."""
        if self.project is None:
            return None

        def job() -> dict:
            overlay, rev = self._overlay_and_revision()
            self.study_revision = -1                    # force a rebuild: studies start clean
            st = self._ensure_study(overlay, rev)
            errors = []
            for cmd in spec.commands():
                r = self._tell(st, cmd)
                if r.error_code:
                    errors.append(f"{cmd}: {r.error_text.strip().splitlines()[0][:200]}")
            res = st.call("solution_results", self.pd_prefixes())
            res["missing_bases"] = self._missing_bases(st)
            res.update(self._details(st, *(["faults"] if spec.mode.lower() == "faultstudy" else [])))
            res["revision"], res["study"], res["errors"] = rev, spec, errors
            res["solve_error"] = (0, "")
            return res

        def report(res: dict) -> None:
            for e in res["errors"]:
                self.message.emit("warning", f"Study: {e}")
            self.message.emit("info" if res["converged"] else "warning",
                              f"Study {res['study'].label}: {'converged' if res['converged'] else 'did NOT converge'}"
                              f" ({res['mode']}, {res['iterations']} iterations)")

        return self._calculate(spec.label, self.tr("Study: %s") % spec.label, job, report)

    def cancel_study(self) -> None:
        """Kill the Study engine: the running native call stops immediately."""
        if self.recording is not None and self.recording.state == RUNNING:
            self.stop_recording()
        elif self.study_running and not self._cancelled:
            self._cancelled = True                       # (first: the calculation looks at it before it starts)
            if self.study is not None:
                self.study.kill()
            self.message.emit("info", self.tr("Calculation stopped"))

    # -------------------------------------------------------------- console
    def console_category(self, line: str) -> str:
        from ..dsl.lexer import tokenize

        toks = tokenize(line.encode("cp1252", "replace"))
        if not toks:
            return ""
        if toks[0].name:
            return "model"                       # Class.obj.prop=value / prop=value
        cmd = self.catalog.resolve(toks[0].value)
        if cmd is None:
            return "unknown"
        if cmd.lower() in _CONSOLE_SESSION_ONLY:
            return "session"
        return curated.command_categories().get(cmd.lower(), "unknown")

    def console(self, line: str, on_output) -> Future | None:
        """Model-changing commands are journaled into the script (undoable);
        everything else runs on the Study engine."""
        if self.project is None:
            self.message.emit("warning", "Open a circuit first.")
            return None
        cat = self.console_category(line)
        if cat in ("model", "model_solved"):
            s = self.session

            def job():
                r = s.apply(ConsoleStmt(line), f"Console: {line[:40]}")
                return r, (self._snapshot(s) if r.ok else None)

            def ok(value):
                r, snap = value
                self._after_tx(value)
                text = "; ".join(r.notes) if r.ok else "; ".join(r.diagnostics)
                on_output(CommandResult(text, 0 if r.ok else 1, "" if r.ok else text))

            return self._run(self.session_exec, self.tr("Running command"), job, ok)
        if cat == "external":
            on_output(CommandResult("", 1, "This command has effects outside the engine and is not run "
                                           "from dssdraw."))
            return None

        def job():
            study = self._ensure_study(*self._overlay_and_revision())
            return study.call("command", line) if cat in ("report", "ui", "comment") else self._tell(study, line)

        return self._run(self.study_exec, self.tr("Running command"), job, on_output)

    # ------------------------------------------------------------ queries
    def request_properties(self, cls: str, name: str, on_result) -> Future | None:
        """Defined (Model engine) and operating (Study engine, if solved) values, where the
        object is defined, the names (lower case) of the properties its script sets, and why it
        cannot have another name ("" if it can)."""
        s = self.session
        if s is None:
            return None
        study = self.study if self.results is not None else None

        def job():
            pw = curated.per_winding().get(cls.lower())
            defined = s.engine.call("object_properties", cls, name, tuple(sorted(pw["names"])) if pw else (), timeout=30)
            operating = study.call("object_properties", cls, name, timeout=30) if study is not None else None
            locs = [s.doc.location(s.doc.statements[i]) for i in s.prov.statements_of(cls, name)]
            return defined, operating, locs, written_props(s.doc, s.prov, s.schema, cls, name), why_fixed(s.prov, cls, name)

        return self._run(self.session_exec, "", job, lambda v: on_result(*v), quiet=True)

    def request_group(self, cls: str, names: tuple[str, ...], wanted, on_result) -> Future | None:
        """The defined values of several objects of a class, and the names (lower case) of the properties
        that the script sets for any of them.  No answer if they are not ``wanted()`` any more."""
        s = self.session
        if s is None:
            return None

        def job():
            pw = curated.per_winding().get(cls.lower())
            per = tuple(sorted(pw["names"])) if pw else ()
            got, written = [], set()
            for k in range(0, len(names), AT_ONCE):
                if not wanted():
                    return None
                asked = [s.engine.submit("object_properties", cls, n, per) for n in names[k:k + AT_ONCE]]
                got += [d for f in asked if (d := f.result(timeout=30)) is not None]
                for n in names[k:k + AT_ONCE]:
                    written |= written_props(s.doc, s.prov, s.schema, cls, n)
            return (got, written) if got else None

        many = len(names) > 200
        return self._run(self.session_exec, self.tr("Reading values") if many else "", job,
                         lambda v: v is not None and on_result(*v), quiet=not many)

    def request_table(self, cls: str, name: str, on_result) -> Future | None:
        """The lists or matrices of an object, to edit them in a grid."""
        s = self.session
        if s is None:
            return None
        return self._run(self.session_exec, self.tr("Reading values"), lambda: read_table(s, cls, name), on_result)

    def shutdown(self) -> None:
        """Stop everything without waiting on engine calls.

        Engines are killed first: any thread blocked in an engine call then
        fails with EngineCrashed and finishes, so the worker threads (which
        Python joins at exit) can never keep the process alive.
        """
        self.closed = True
        self.session_exec.shutdown(wait=False, cancel_futures=True)
        self.study_exec.shutdown(wait=False, cancel_futures=True)
        self.record_exec.shutdown(wait=False, cancel_futures=True)
        self.line_exec.shutdown(wait=False, cancel_futures=True)
        self._recovery_timer.stop()
        s = self.session
        if s is not None and s.built is not None:
            s.closing = True
            s.built.engine.kill()
        if self.study is not None:
            self.study.kill()
        self._drop_study()
        for calculator in (self.line_engine, self.calculator):
            if calculator is not None:
                calculator.close()
        if s is not None:
            try:
                s.close()
            except Exception:  # noqa: BLE001 - the engine is already gone
                pass
        if self.engines is not None:
            self.engines.close()
        if self.recovery is not None:
            self.recovery.close()
