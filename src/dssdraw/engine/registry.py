"""Guard for the OpenDSS settings the official engine keeps in the Windows registry.

The Delphi engine reads ``HKCU\\Software\\OpenDSS\\MainSect`` (BaseFrequency,
DataPath, Editor, ...) when it starts and writes values back (LastFile,
DataPath, ...) when it is unloaded.  Engine workers must not leak our sessions
into the user's own OpenDSS installation, so the parent process snapshots the
key before starting workers and restores it after each worker exits.
"""

from __future__ import annotations

import sys
import threading

_KEY = r"Software\OpenDSS\MainSect"

if sys.platform == "win32":
    import winreg
else:  # pragma: no cover - the official engine is Windows-only
    winreg = None


Snapshot = dict[str, tuple[object, int]] | None


def snapshot() -> Snapshot:
    """Return {name: (value, type)} for MainSect, or None if the key is absent."""
    if winreg is None:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _KEY) as k:
            out: dict[str, tuple[object, int]] = {}
            i = 0
            while True:
                try:
                    name, value, typ = winreg.EnumValue(k, i)
                except OSError:
                    break
                out[name] = (value, typ)
                i += 1
            return out
    except FileNotFoundError:
        return None


def restore(snap: Snapshot) -> None:
    if winreg is None:
        return
    if snap is None:
        # The key did not exist before: remove what the engine created.
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, _KEY)
        except OSError:
            pass
        return
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _KEY) as k:
        current = snapshot() or {}
        for name in current:
            if name not in snap:
                try:
                    winreg.DeleteValue(k, name)
                except OSError:
                    pass
        for name, (value, typ) in snap.items():
            if current.get(name) != (value, typ):
                winreg.SetValueEx(k, name, 0, typ, value)


class RegistryGuard:
    """Process-wide guard: first snapshot wins; restore() is idempotent."""

    _lock = threading.Lock()
    _snap: Snapshot = None
    _taken = False

    @classmethod
    def ensure_snapshot(cls) -> None:
        with cls._lock:
            if not cls._taken:
                cls._snap = snapshot()
                cls._taken = True

    @classmethod
    def current(cls) -> Snapshot:
        cls.ensure_snapshot()
        return cls._snap

    @classmethod
    def restore(cls) -> None:
        with cls._lock:
            if cls._taken:
                restore(cls._snap)
