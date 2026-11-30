"""EnginePool: pre-started ("warm") engine workers.

Every rebuild of the Model or Study engine uses a *fresh* process, because the
official engine keeps process-global state that survives ``Clear``.  Starting
a worker costs ~1 s (Python + DLL load), so the pool keeps spare workers ready
and refills in the background.
"""

from __future__ import annotations

import threading
from collections import deque

from .client import EngineProcess


class EnginePool:
    def __init__(self, spares: int = 1, **engine_kwargs):
        self.spares = spares
        self.engine_kwargs = engine_kwargs
        self._ready: deque[EngineProcess] = deque()
        self._lock = threading.Condition()
        self._closed = False
        self._filling = 0
        self._refill()

    def _spawn(self) -> None:
        try:
            e = EngineProcess(role="spare", **self.engine_kwargs)
        except Exception:
            e = None
        with self._lock:
            self._filling -= 1
            if e is not None:
                if self._closed:
                    e.close()
                else:
                    self._ready.append(e)
            self._lock.notify_all()

    def _refill(self) -> None:
        with self._lock:
            missing = self.spares - len(self._ready) - self._filling
            if self._closed or missing <= 0:
                return
            self._filling += missing
        for _ in range(missing):
            threading.Thread(target=self._spawn, name="engine-pool-spawn", daemon=True).start()

    def acquire(self, role: str, timeout: float = 60.0) -> EngineProcess:
        """Return a fresh, unused worker (waiting for a spare if one is starting)."""
        with self._lock:
            if self._closed:
                raise RuntimeError("engine pool is closed")
            while not self._ready and self._filling and timeout > 0:
                self._lock.wait(timeout=min(timeout, 0.5))
                timeout -= 0.5
            e = None
            while self._ready:
                cand = self._ready.popleft()
                if cand.alive:
                    e = cand
                    break
        if e is None:
            e = EngineProcess(role=role, **self.engine_kwargs)
        e.role = role
        self._refill()
        return e

    def close(self) -> None:
        with self._lock:
            self._closed = True
            ready, self._ready = list(self._ready), deque()
        for e in ready:
            e.close()
