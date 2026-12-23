"""The recovery copy: unsaved changes, kept outside the circuit's folder while the
program runs, and offered again if it stopped without closing the circuit."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
import time
from pathlib import Path

from PyQt6.QtCore import QLockFile

from ..project.session import Unsaved


def data_dir() -> Path:
    """Where the program keeps its own files (``DSSDRAW_DATA`` names another folder)."""
    own = os.environ.get("DSSDRAW_DATA")
    return Path(own) if own else Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "dssdraw"


class RecoveryCopy:
    """The copy of one circuit.  Only the window that opened it first has it (``mine``)."""

    def __init__(self, master: Path):
        self.master = Path(master).resolve()
        key = hashlib.sha256(os.path.normcase(str(self.master)).encode("utf-8")).hexdigest()[:16]
        self.path = data_dir() / "recovery" / f"{self.master.stem}-{key}.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = QLockFile(str(self.path) + ".lock")
        self._lock.setStaleLockTime(0)                     # only a program that is gone leaves a lock to take
        self.mine = self._lock.tryLock(0)
        self._writing = threading.Lock()                   # written by the session thread, closed by the window

    def read(self) -> tuple[Unsaved, float] | None:
        """What was left there, and when (seconds since the epoch)."""
        if not self.mine:
            return None
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            return Unsaved({p: base64.b64decode(v) for p, v in d["files"].items()},
                           {k: tuple(float(n) for n in v) for k, v in d["positions"].items()}, d["unit"]), d["time"]
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def write(self, copy: Unsaved | None) -> None:
        with self._writing:
            if self.mine:
                self._write(copy)

    def _write(self, copy: Unsaved | None) -> None:
        if copy is None:
            self.path.unlink(missing_ok=True)
            return
        text = json.dumps({"master": str(self.master), "time": time.time(), "unit": copy.unit, "positions": copy.positions,
                           "files": {p: base64.b64encode(v).decode("ascii") for p, v in copy.files.items()}})
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, self.path)

    def set_aside(self, copy: Unsaved) -> Path:
        """The files of a copy that could not be restored, as plain files in a folder of their own."""
        folder = self.path.with_name(f"{self.path.stem}-{time.strftime('%Y%m%d-%H%M%S')}")
        folder.mkdir(parents=True, exist_ok=True)
        for i, (path, data) in enumerate(copy.files.items()):
            name = Path(path).name
            (folder / (f"{i}-{name}" if (folder / name).exists() else name)).write_bytes(data)
        return folder

    def close(self) -> None:
        """The circuit was closed by the user: there is nothing to recover."""
        with self._writing:
            if self.mine:
                self.mine = False
                self._write(None)
                self._lock.unlock()
