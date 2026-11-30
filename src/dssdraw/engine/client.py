"""EngineProcess: GUI-side handle to one engine worker process.

* Calls are futures; ``call`` is the synchronous convenience form.
* A reader thread dispatches responses, detects worker death (crash or kill)
  and fails pending futures with :class:`EngineCrashed`.
* Killing the worker is the way to cancel a long native solve: the document,
  not the engine, is the source of the model, so a new worker can always be
  rebuilt from it.

No Qt here; :mod:`dssdraw.ui` bridges futures to Qt signals.
"""

from __future__ import annotations

import itertools
import multiprocessing as mp
import multiprocessing.connection as mp_connection
import tempfile
import threading
from concurrent.futures import Future
from pathlib import Path

from .locate import EngineBinary, locate_engine
from .protocol import WorkerConfig
from .registry import RegistryGuard
from .worker import worker_main

_CTX = mp.get_context("spawn")


class EngineCrashed(RuntimeError):
    pass


class RemoteError(RuntimeError):
    def __init__(self, exc_type: str, message: str, tb: str):
        super().__init__(f"{exc_type}: {message}")
        self.exc_type = exc_type
        self.remote_traceback = tb


class EngineProcess:
    def __init__(self, binary: EngineBinary | None = None, *, base_frequency: float = 60.0,
                 data_dir: str | None = None, role: str = "engine", start_timeout: float = 60.0,
                 statement_timeout: float = 30.0, long_timeout: float = 0.0):
        RegistryGuard.ensure_snapshot()
        self.binary = binary or locate_engine()
        self.role = role
        self._tmp = None
        if data_dir is None:
            self._tmp = tempfile.TemporaryDirectory(prefix=f"dssdraw-{role}-", ignore_cleanup_errors=True)
            data_dir = self._tmp.name
        self.config = WorkerConfig(str(self.binary.path), str(Path(data_dir)), base_frequency,
                                   statement_timeout=statement_timeout, long_timeout=long_timeout,
                                   registry_snapshot=RegistryGuard.current())
        self._conn, child = _CTX.Pipe(duplex=True)
        self._proc = _CTX.Process(target=worker_main, args=(child, self.config),
                                  name=f"dssdraw-{role}", daemon=True)
        self._lock = threading.Lock()
        self._pending: dict[int, Future] = {}
        self._ids = itertools.count(1)
        self._dead = False
        self.last_hang: str | None = None
        self._proc.start()
        child.close()
        startup: Future = Future()
        self._pending[0] = startup
        self._reader = threading.Thread(target=self._read_loop, name=f"dssdraw-{role}-reader", daemon=True)
        self._reader.start()
        self.info: dict = startup.result(timeout=start_timeout)

    # ------------------------------------------------------------ plumbing
    def _read_loop(self) -> None:
        # Watch both the pipe and the process sentinel: if the worker dies
        # before taking ownership of its pipe handle (e.g. during spawn
        # bootstrap) the pipe never reports EOF, but the sentinel fires.
        sentinel = self._proc.sentinel
        while True:
            try:
                ready = mp_connection.wait([self._conn, sentinel])
                if self._conn not in ready:
                    if not self._conn.poll():
                        break
                rid, ok, payload = self._conn.recv()
            except (EOFError, OSError):
                break
            if rid == -1:                       # watchdog report before the worker exits
                self.last_hang = payload[1]
                continue
            with self._lock:
                fut = self._pending.pop(rid, None)
            if fut is None:
                continue
            if ok:
                fut.set_result(payload)
            else:
                fut.set_exception(RemoteError(*payload))
        self._on_death()

    def _on_death(self) -> None:
        with self._lock:
            self._dead = True
            pending, self._pending = self._pending, {}
        why = f" (hang: {self.last_hang})" if self.last_hang else ""
        for fut in pending.values():
            if not fut.done():
                fut.set_exception(EngineCrashed(f"engine worker '{self.role}' died{why}"))
        self._proc.join(timeout=10)
        RegistryGuard.restore()

    @property
    def alive(self) -> bool:
        return not self._dead and self._proc.is_alive()

    @property
    def pid(self) -> int | None:
        return self._proc.pid

    def submit(self, method: str, *args, **kwargs) -> Future:
        fut: Future = Future()
        with self._lock:
            if self._dead:
                fut.set_exception(EngineCrashed(f"engine worker '{self.role}' is not running"))
                return fut
            rid = next(self._ids)
            self._pending[rid] = fut
            try:
                self._conn.send((rid, method, args, kwargs))
            except (OSError, ValueError) as e:
                self._pending.pop(rid, None)
                fut.set_exception(EngineCrashed(str(e)))
        return fut

    def call(self, method: str, *args, timeout: float | None = None, **kwargs):
        return self.submit(method, *args, **kwargs).result(timeout=timeout)

    # ------------------------------------------------------------ lifecycle
    def kill(self) -> None:
        """Hard-stop the worker (cancels any running native call)."""
        if self._proc.is_alive():
            self._proc.kill()
        self._reader.join(timeout=10)

    def close(self, timeout: float = 10.0) -> None:
        if self.alive:
            try:
                with self._lock:
                    self._conn.send(None)
            except OSError:
                pass
            self._proc.join(timeout=timeout)
        if self._proc.is_alive():
            self._proc.kill()
        self._reader.join(timeout=timeout)
        try:
            self._conn.close()
        except OSError:
            pass
        if self._tmp is not None:
            try:
                self._tmp.cleanup()
            except OSError:
                pass
            self._tmp = None

    def __enter__(self) -> "EngineProcess":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
