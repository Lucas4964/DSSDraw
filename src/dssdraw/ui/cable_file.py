"""The CSV file of cables that every window uses: the last one, for any circuit."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QFileDialog, QWidget

from ..project import cables
from ..project.tables import decode
from ..schema.model import ClassInfo
from . import settings

FILE = "cables/file"                                 # where the settings have it
_last: tuple[tuple, list[cables.Cable]] = (), []     # which one was read, and what it has


def current() -> str:
    """"" if there is none, or if it is not there any more."""
    path = settings.store().value(FILE, "")
    return path if path and Path(path).is_file() else ""


def choose(parent: QWidget, title: str) -> str:
    """The user chooses another one; "": or not.  It is the last one when somebody can read it."""
    store = settings.store()
    return QFileDialog.getOpenFileName(parent, title, store.value(FILE, "") or store.value("last_dir", ""),
                                       QCoreApplication.translate("CableFile", "Cables (*.csv *.txt);;All files (*)"))[0]


def keep(path: str) -> None:
    settings.store().setValue(FILE, str(Path(path)))


def read(path: str, ci: ClassInfo) -> list[cables.Cable]:
    """Its cables, also the ones that do not serve; and it is the one of every window now.  ValueError: why it has none."""
    try:
        found = cables.read(decode(Path(path).read_bytes()), ci).cables
    except OSError as e:
        raise ValueError(str(e)) from e
    except ValueError as e:
        raise ValueError(QCoreApplication.translate(
            "CableFile", "%s has no cables: its first line has to name the columns, and one of them has to be name")
            % Path(path).name) from e
    keep(path)
    return found


def remembered(ci: ClassInfo) -> list[cables.Cable]:
    """The cables of the last one, which is read again only if it changed.  Nothing if it is not there."""
    global _last
    if not (path := current()):
        return []
    try:
        key = path, Path(path).stat().st_mtime_ns
        if _last[0] != key:
            _last = key, read(path, ci)
    except (OSError, ValueError):
        return []
    return _last[1]
