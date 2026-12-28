"""EngineSession: everything an engine worker can do, executed next to the DLL.

The same class backs both the out-of-process worker (:mod:`.worker`) and the
in-process backend (:mod:`.inproc`).  Only methods listed in ``RPC_METHODS``
can be called remotely.  Queries are batched here, on the engine side, so that
one RPC returns a whole table.
"""

from __future__ import annotations

import os
from pathlib import Path

from .commands import CommandCatalog
from .ddll import CommandResult, DirectDLL
from .locate import sha256_of
from .protocol import Profile, ReplayReport, StateDump, WorkerConfig
from .recorder import Recorder
from .replay import Replayer, native_compile
from .state import collect_state

RPC_METHODS = frozenset({
    "info", "command", "commands", "replay", "compile_native", "state_dump",
    "tokenize", "executive_catalog", "ping", "getcwd", "debug_block", "active_info", "probe_class",
    "topology", "bus_names", "object_properties", "solution_results", "class_names", "study_results",
    "voltage_levels", "bus_kv", "powers", "record", "class_values", "line_geometry",
})
RECORDING = frozenset({"start", "again", "read", "element", "nodes", "instant"})         # what "record" can be asked


class EngineSession:
    def __init__(self, config: WorkerConfig, watchdog=None):
        self.config = config
        self.watchdog = watchdog
        Path(config.data_dir).mkdir(parents=True, exist_ok=True)
        os.chdir(config.data_dir)
        self.dll = DirectDLL(config.dll_path)
        self.dll.on_command = watchdog
        self.dll.set_allow_forms(False)
        self._pin_globals()
        self._catalog: CommandCatalog | None = None
        self._recorder: Recorder | None = None

    def _pin_globals(self) -> None:
        """Override settings the engine read from the registry at load time."""
        c = self.config
        self.dll.command(f"set editor={c.editor}")
        self.dll.command(f"set DefaultBaseFrequency={c.base_frequency:g}")
        self.dll.S("DSS", 3, c.data_dir)          # DataPath

    # ------------------------------------------------------------ catalog
    @property
    def catalog(self) -> CommandCatalog:
        if self._catalog is None:
            d = self.dll
            n = d.I("DSSExecutive", 0)
            names = [d.S("DSSExecutive", 0, str(i)) for i in range(1, n + 1)]
            helps = [d.S("DSSExecutive", 2, str(i)) for i in range(1, n + 1)]
            self._catalog = CommandCatalog(names, helps)
        return self._catalog

    # ------------------------------------------------------------- RPCs
    def ping(self) -> str:
        return "pong"

    def debug_block(self, seconds: float) -> None:
        """Test hook: behave like an engine call that does not return."""
        import time

        self._limit(long=False)
        if self.watchdog is not None:
            self.watchdog("debug_block")
        try:
            time.sleep(seconds)
        finally:
            if self.watchdog is not None:
                self.watchdog(None)

    def getcwd(self) -> str:
        return os.getcwd()

    def probe_class(self, cls: str, context: str) -> dict:
        from ..schema.probe import probe_class

        self._limit(long=False)
        try:
            return probe_class(self.dll, cls, context)
        finally:
            self._pin_globals()

    def topology(self) -> dict:
        from .queries import topology

        return topology(self.dll)

    def bus_names(self) -> list[str]:
        return self.dll.V("Circuit", 7) if self.dll.I("DSS", 0) else []

    def object_properties(self, cls: str, name: str, per_winding: tuple[str, ...] = ()) -> dict | None:
        from .queries import object_properties

        return object_properties(self.dll, cls, name, per_winding)

    def study_results(self, what: tuple[str, ...], pd_prefixes: tuple[str, ...] = (),
                      prefixes: tuple[str, ...] = ()) -> dict:
        """Batched result tables (one RPC): 'elements', 'sequence', 'faults', 'meters',
        'monitors', 'profile', 'values' (this one also of the classes in ``prefixes``)."""
        from . import queries as q

        out = {}
        for w in what:
            try:
                if w == "elements":
                    out[w] = q.element_results(self.dll, pd_prefixes)
                elif w == "sequence":
                    out[w] = q.bus_sequence(self.dll)
                elif w == "faults":
                    out[w] = q.fault_currents(self.dll)
                elif w == "meters":
                    out[w] = q.meters(self.dll)
                elif w == "monitors":
                    out[w] = q.monitors(self.dll)
                elif w == "profile":
                    out[w] = q.profile(self.dll)
                elif w == "values":
                    out[w] = q.element_values(self.dll, pd_prefixes, prefixes)
            except OSError as e:                # a read the engine cannot serve in this state
                out[w] = {"error": str(e)}
        return out

    def record(self, step: str, *args):
        """Every instant of a calculation: a step of the :class:`Recorder` ('start' takes the classes, as
        'values' of ``study_results``)."""
        if step not in RECORDING:
            raise ValueError(step)
        self._limit(long=True)
        if step == "start":
            self._recorder, args = Recorder(self.dll, *args), ()
        return getattr(self._recorder, step)(*args)

    def class_names(self) -> dict[str, list[str]]:
        from .queries import class_names

        return class_names(self.dll)

    def class_values(self, cls: str, props: tuple[str, ...], names: tuple[str, ...] | None = None) -> dict[str, list[str]]:
        from .queries import class_values

        return class_values(self.dll, cls, props, names)

    def line_geometry(self, name: str) -> dict | None:
        from .queries import line_geometry

        return line_geometry(self.dll, name)

    def voltage_levels(self) -> list[tuple[str, float]]:
        from .queries import voltage_levels

        return voltage_levels(self.dll)

    def bus_kv(self, specs: list[tuple[str, int, str]]) -> list[float]:
        from .queries import bus_kv

        return bus_kv(self.dll, specs)

    def powers(self, prefixes: tuple[str, ...]) -> dict[str, float]:
        from .queries import powers

        return powers(self.dll, prefixes)

    def solution_results(self, pd_prefixes: tuple[str, ...]) -> dict:
        from .queries import solution_results

        return solution_results(self.dll, pd_prefixes)

    def active_info(self) -> dict:
        d = self.dll
        return {
            "class": d.S("ActiveClass", 2), "class_element": d.S("ActiveClass", 0),
            "dss_object": d.S("DSSElement", 0), "ckt_element": d.S("CktElement", 0),
        }

    def info(self) -> dict:
        return {
            "version": self.dll.version,
            "dll_path": str(self.dll.path),
            "dll_sha256": sha256_of(self.dll.path),
            "pid": os.getpid(),
            "data_dir": self.config.data_dir,
        }

    def executive_catalog(self) -> dict:
        d = self.dll
        cat = self.catalog
        n_opt = d.I("DSSExecutive", 1)
        return {
            "classes": d.classes(),
            "commands": list(cat.names),
            "command_help": list(cat.help),
            "options": [d.S("DSSExecutive", 1, str(i)) for i in range(1, n_opt + 1)],
            "option_help": [d.S("DSSExecutive", 3, str(i)) for i in range(1, n_opt + 1)],
        }

    def _limit(self, long: bool) -> None:
        if self.watchdog is not None:
            self.watchdog.limit = self.config.long_timeout if long else self.config.statement_timeout
            self.watchdog.set_context("")

    def command(self, line: str | bytes) -> CommandResult:
        self._limit(long=True)          # console commands may solve
        return self.dll.command(line)

    def commands(self, lines: list[str | bytes], stop_on_error: bool = False) -> list[CommandResult]:
        self._limit(long=True)
        out = []
        for line in lines:
            r = self.dll.command(line)
            out.append(r)
            if stop_on_error and r.error_code:
                break
        return out

    def replay(self, master: str, profile: Profile | str = Profile.FAITHFUL, guard: dict | None = None,
               overlay: dict[str, bytes] | None = None) -> ReplayReport:
        r = Replayer(self.dll, self.catalog, self.watchdog, self.config, guard=guard)
        return r.run(master, Profile(profile), overlay=overlay)

    def compile_native(self, master: str) -> tuple[int, str]:
        self._limit(long=True)
        return native_compile(self.dll, master)

    def state_dump(self, include_options: bool = True) -> StateDump:
        return collect_state(self.dll, include_options=include_options)

    def tokenize(self, lines: list[str | bytes]) -> list[list[tuple[str, str]]]:
        """Tokenize each line with the engine's own parser: [(name, value), ...]."""
        d = self.dll
        out = []
        for line in lines:
            d.S("Parser", 1, line)
            toks = []
            while True:
                name = d.S("Parser", 2)
                value = d.S("Parser", 3)
                if not name and not value:
                    break
                toks.append((name, value))
            out.append(toks)
        return out
