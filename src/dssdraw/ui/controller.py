"""ProjectController: orchestrates engines, document and model for the UI.

All engine work runs on a background thread pool; results come back to the
GUI thread through Qt signals.  Two engines (plan, principle 2):

* **Model engine (M)** - replays the document with the *model* profile (no
  solutions): the defined model.  Property values shown as "Defined".
* **Study engine (S)** - built from the same files for each study; it is the
  one that solves.  Property values shown as "Operating".
"""

from __future__ import annotations

import traceback
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal

from ..engine import EngineProcess, Profile
from ..engine.pool import EnginePool
from ..model.circuit import CircuitModel
from ..project.document import Document
from ..project.provenance import ProvenanceIndex, build_provenance
from ..schema.infer import array_guard
from ..schema.model import PD, Schema
from ..schema.registry import load_schema


@dataclass
class LoadedProject:
    master: Path
    doc: Document
    prov: ProvenanceIndex
    model: CircuitModel
    objects: dict[str, list[str]]
    engine: EngineProcess = field(repr=False, default=None)


class FutureBridge(QObject):
    """Deliver a concurrent Future's completion to a callback on the GUI thread."""

    _done = pyqtSignal(object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._done.connect(lambda cb, fut: cb(fut))

    def watch(self, fut: Future, cb) -> None:
        fut.add_done_callback(lambda f: self._done.emit(cb, f))


class ProjectController(QObject):
    schema_ready = pyqtSignal(object)
    project_loaded = pyqtSignal(object)
    solved = pyqtSignal(object)
    message = pyqtSignal(str, str)           # level ('info'|'warning'|'error'), text
    busy = pyqtSignal(bool, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.bridge = FutureBridge(self)
        self.pool_exec = ThreadPoolExecutor(max_workers=2, thread_name_prefix="dssdraw-job")
        self.engines: EnginePool | None = None
        self.schema: Schema | None = None
        self.project: LoadedProject | None = None
        self.study: EngineProcess | None = None
        self.results: dict | None = None

    # ------------------------------------------------------------ helpers
    def _run(self, label: str, job, on_ok) -> Future:
        self.busy.emit(True, label)
        fut = self.pool_exec.submit(job)

        def done(f: Future) -> None:
            self.busy.emit(False, "")
            try:
                value = f.result()
            except Exception as e:  # noqa: BLE001 - surfaced to the user
                self.message.emit("error", f"{label}: {e}")
                self.message.emit("debug", traceback.format_exc())
                return
            on_ok(value)

        self.bridge.watch(fut, done)
        return fut

    def _pool(self) -> EnginePool:
        if self.engines is None:
            self.engines = EnginePool(spares=1)
        return self.engines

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
            broken = [c.name for c in schema.classes.values() if c.probe_error and not c.properties]
            for name in broken:
                self.message.emit("warning", f"{name}: {schema.classes[name].probe_error}")

        return self._run(self.tr("Starting OpenDSS engine"), job, ok)

    # ---------------------------------------------------------------- open
    def open(self, master: str | Path) -> Future:
        master = Path(master).resolve()

        def job() -> LoadedProject:
            schema = self.schema or load_schema()
            engine = self._pool().acquire("model")
            report = engine.call("replay", str(master), Profile.MODEL, array_guard(schema))
            topo = engine.call("topology")
            objects = engine.call("class_names")
            doc = Document.from_report(report)
            prov = build_provenance(doc, list(schema.classes) + ["Solution"])
            return LoadedProject(master, doc, prov, CircuitModel.from_topology(topo), objects, engine)

        def ok(p: LoadedProject) -> None:
            old, self.project = self.project, p
            if old is not None and old.engine is not None:
                old.engine.close()
            self._drop_study()
            rep = p.doc.report
            self.message.emit("info", f"Opened {p.master.name}: {len(rep.files)} files, {len(rep.statements)} "
                                      f"statements, {p.model.n_buses} buses, {len(p.model.elem_names)} elements "
                                      f"({rep.elapsed:.2f} s replay)")
            for st in rep.errors:
                self.message.emit("warning", f"{p.doc.location(st)}: {st.message.strip().splitlines()[0][:200]}")
            if rep.aborted:
                self.message.emit("error", f"Script aborted (as OpenDSS would): {rep.abort_reason}")
            for r in p.prov.opaque:
                self.message.emit("warning", f"{p.doc.location(p.doc.statements[r.index])}: {r.note}")
            self.project_loaded.emit(p)

        return self._run(self.tr("Opening %s") % master.name, job, ok)

    # --------------------------------------------------------------- study
    def _drop_study(self) -> None:
        if self.study is not None:
            self.study.close()
        self.study, self.results = None, None

    def _ensure_study(self) -> EngineProcess:
        if self.study is None or not self.study.alive:
            s = self._pool().acquire("study")
            code, msg = s.call("compile_native", str(self.project.master))
            if code:
                self.message.emit("warning", f"Compile: {msg.strip().splitlines()[0][:200]}")
            self.study = s
        return self.study

    def pd_prefixes(self) -> tuple[str, ...]:
        if not self.schema:
            return ("Line.", "Transformer.")
        return tuple(f"{c.name}." for c in self.schema.classes.values() if c.category == PD)

    def solve(self) -> Future | None:
        if self.project is None:
            return None

        def job() -> dict:
            s = self._ensure_study()
            r = s.call("command", "solve")
            res = s.call("solution_results", self.pd_prefixes())
            res["solve_error"] = (r.error_code, r.error_text)
            return res

        def ok(res: dict) -> None:
            self.results = res
            code, text = res["solve_error"]
            if code:
                self.message.emit("warning", f"Solve: {text.strip().splitlines()[0][:200]}")
            self.message.emit("info" if res["converged"] else "warning",
                              f"Solution {'converged' if res['converged'] else 'did NOT converge'} "
                              f"({res['mode']}, {res['iterations']} iterations)")
            self.solved.emit(res)

        return self._run(self.tr("Solving"), job, ok)

    def console(self, line: str, on_output) -> Future | None:
        if self.project is None:
            self.message.emit("warning", "Open a circuit first.")
            return None

        def job():
            return self._ensure_study().call("command", line)

        return self._run(self.tr("Running command"), job, on_output)

    # ------------------------------------------------------------ queries
    def defined_properties(self, cls: str, name: str) -> dict | None:
        if self.project is None:
            return None
        return self.project.engine.call("object_properties", cls, name, timeout=30)

    def operating_properties(self, cls: str, name: str) -> dict | None:
        if self.study is None or self.results is None:
            return None
        return self.study.call("object_properties", cls, name, timeout=30)

    def shutdown(self) -> None:
        if self.project is not None and self.project.engine is not None:
            self.project.engine.close()
        self._drop_study()
        if self.engines is not None:
            self.engines.close()
        self.pool_exec.shutdown(wait=False, cancel_futures=True)
