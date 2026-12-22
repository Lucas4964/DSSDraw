"""User preferences (last folder, properties window), in one place."""

from __future__ import annotations

import os

from PyQt6.QtCore import QSettings


def store() -> QSettings:
    """The user's settings; ``DSSDRAW_SETTINGS`` names an .ini file to use instead."""
    path = os.environ.get("DSSDRAW_SETTINGS")
    return QSettings(path, QSettings.Format.IniFormat) if path else QSettings("dssdraw", "dssdraw")
