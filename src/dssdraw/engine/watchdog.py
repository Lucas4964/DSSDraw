"""Hang watchdog for engine workers.

Some malformed inputs corrupt the engine's memory (e.g. a non-numeric value
inside a numeric matrix) and the DLL may then hang inside a call.  The worker
process contains the damage; this watchdog makes the hang *diagnosable*: if one
engine command runs longer than its limit, the watchdog reports which command
hung over the pipe and terminates the worker.
"""

from __future__ import annotations

import os
import sys
import threading
import time

HANG_EXIT_CODE = 4


def hard_exit(code: int) -> None:
    """End the worker *without* running DLL finalization.

    The official engine writes its settings (Editor, DataPath, LastFile, ...)
    to ``HKCU\\Software\\OpenDSS`` when the DLL is unloaded.  Terminating the
    process skips DLL_PROCESS_DETACH, so worker sessions never leak into the
    user's own OpenDSS installation.
    """
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        # Without explicit types ctypes passes the pseudo-handle (-1) as a
        # 32-bit int: TerminateProcess then fails silently and os._exit would
        # run DLL finalization (which writes the registry).
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.GetCurrentProcess.argtypes = []
        k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k32.TerminateProcess.restype = wintypes.BOOL
        k32.TerminateProcess(k32.GetCurrentProcess(), code)
    os._exit(code)


class CommandWatchdog:
    def __init__(self, report, limit: float):
        self._report = report          # callable(text) -> None, sends a message to the client
        self.limit = limit
        self._lock = threading.Lock()
        self._current: tuple[float, object] | None = None
        self._context = ""
        threading.Thread(target=self._run, name="engine-watchdog", daemon=True).start()

    def set_context(self, text: str) -> None:
        self._context = text

    def __call__(self, line) -> None:
        with self._lock:
            self._current = None if line is None else (time.monotonic(), line)

    def _run(self) -> None:
        while True:
            time.sleep(0.25)
            with self._lock:
                cur = self._current
            if cur is None or self.limit <= 0:
                continue
            started, line = cur
            if time.monotonic() - started > self.limit:
                text = line.decode("mbcs", "replace") if isinstance(line, bytes) else str(line)
                try:
                    self._report(f"engine command exceeded {self.limit:g} s: {text!r} {self._context}")
                finally:
                    hard_exit(HANG_EXIT_CODE)
