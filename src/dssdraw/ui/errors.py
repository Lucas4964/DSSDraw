"""Unexpected errors: written to a log and shown, instead of closing the program
(PyQt ends the process when an exception leaves a slot and nobody handles it)."""

from __future__ import annotations

import logging
import sys
import threading
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PyQt6.QtCore import QCoreApplication, Qt
from PyQt6.QtWidgets import QApplication, QMessageBox

from .recovery import data_dir

log = logging.getLogger("dssdraw")
_LEVELS = {"error": logging.ERROR, "warning": logging.WARNING, "info": logging.INFO, "debug": logging.DEBUG}
_told: set[tuple[str, int]] = set()              # places already shown: a paint event would repeat it forever
_box: QMessageBox | None = None


def log_file() -> Path:
    return data_dir() / "logs" / "dssdraw.log"


def install() -> None:
    try:
        log_file().parent.mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(log_file(), maxBytes=1_000_000, backupCount=2, encoding="utf-8", delay=True)
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(h)
    except OSError:
        pass                                     # no log, but still no sudden end
    log.setLevel(logging.DEBUG)
    log.propagate = False
    sys.excepthook = on_error
    threading.excepthook = lambda a: log.error("in thread %s\n%s", a.thread and a.thread.name, "".join(
        traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback)))


def log_message(level: str, text: str) -> None:
    log.log(_LEVELS.get(level, logging.INFO), "%s", text)


def on_error(kind, value, tb) -> None:
    """``sys.excepthook``."""
    global _box
    if issubclass(kind, KeyboardInterrupt):
        sys.__excepthook__(kind, value, tb)
        return
    log.error("unexpected error\n%s", "".join(traceback.format_exception(kind, value, tb)))
    if sys.__stderr__ is not None:
        sys.__excepthook__(kind, value, tb)
    frames = traceback.extract_tb(tb)
    place = (frames[-1].filename, frames[-1].lineno or 0) if frames else ("", 0)
    if QApplication.instance() is None or _box is not None or place in _told:
        return
    _told.add(place)
    tr = QCoreApplication.translate
    _box = QMessageBox(QMessageBox.Icon.Warning, tr("errors", "Unexpected error"),
                       tr("errors", "Something went wrong inside dssdraw. The circuit is still open: save it, and if "
                                    "something looks wrong, close and open it again.\n\n%s: %s\n\nDetails are in %s")
                       % (kind.__name__, value, log_file()), QMessageBox.StandardButton.Ok, QApplication.activeWindow())
    _box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    _box.finished.connect(_closed)
    _box.open()


def _closed(_r) -> None:
    global _box
    _box = None
