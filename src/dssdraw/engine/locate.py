"""Locate the official OpenDSSDirect.dll (Delphi DDLL) to load.

Resolution order:
  1. explicit path given by the caller;
  2. environment variable ``DSSDRAW_DLL``;
  3. the official DLL bundled with ``py-dss-interface`` (EPRI build);
  4. a system installation under ``%ProgramFiles%\\OpenDSS\\x64``.

Only the *official* EPRI engine is accepted as the reference engine.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import struct
from dataclasses import dataclass
from pathlib import Path

DLL_NAME = "OpenDSSDirect.dll"


class EngineNotFound(RuntimeError):
    pass


@dataclass(frozen=True)
class EngineBinary:
    path: Path
    sha256: str

    @property
    def folder(self) -> Path:
        return self.path.parent


def _bundled_candidates() -> list[Path]:
    spec = importlib.util.find_spec("py_dss_interface")
    if spec is None or not spec.submodule_search_locations:
        return []
    root = Path(next(iter(spec.submodule_search_locations)))
    arch = "x64" if struct.calcsize("P") == 8 else "x86"
    return [root / "opendss_official" / "windows" / "delphi" / arch / DLL_NAME]


def _system_candidates() -> list[Path]:
    arch = "x64" if struct.calcsize("P") == 8 else "x86"
    out = []
    for var in ("ProgramFiles", "ProgramW6432"):
        base = os.environ.get(var)
        if base:
            out.append(Path(base) / "OpenDSS" / arch / DLL_NAME)
    return out


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def locate_engine(explicit: str | os.PathLike | None = None) -> EngineBinary:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("DSSDRAW_DLL")
    if env:
        candidates.append(Path(env))
    candidates += _bundled_candidates() + _system_candidates()
    for c in candidates:
        if c.is_dir():
            c = c / DLL_NAME
        if c.is_file():
            c = c.resolve()
            return EngineBinary(c, sha256_of(c))
    raise EngineNotFound(
        "Official OpenDSSDirect.dll not found. Install py-dss-interface, install OpenDSS, "
        "or set DSSDRAW_DLL. Tried: " + "; ".join(str(c) for c in candidates)
    )
