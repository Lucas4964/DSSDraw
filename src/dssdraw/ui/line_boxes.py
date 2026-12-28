"""The geometry and the cable of a line, chosen by name."""

from __future__ import annotations

from PyQt6.QtCore import QCoreApplication

from ..project import line_geometry as geo


def why(w: geo.Why) -> str:
    """Why a line, or a LineCode, stays as it is."""
    def tr(text: str) -> str:
        return QCoreApplication.translate("LineBoxes", text)

    text = {
        "switch": tr("it is a switch"),
        "nodes": tr("it is on %s with %s conductor(s): only A, B, C and N, the nodes 1 to 4, have a place"),
        "no geometry": tr("the geometry is missing"),
        "no cable": tr("the cable is missing"),
        "geometry": tr("there is no geometry %s"),
        "cable": tr("there is no cable %s, neither in the circuit nor in the file"),
        "phases": tr("the geometry %s has %s phase(s)"),
        "no neutral": tr("the geometry %s has no neutral"),
        "neutrals": tr("the geometry %s has more than one neutral"),
        "taken": tr("the LineCode %s of the circuit has %s conductor(s)"),
        "useless": tr("the cable %s has no resistance or no diameter"),
        "same place": tr("two cables of the geometry %s touch each other"),
        "ground": tr("a conductor of the geometry %s is not above the ground"),
        "engine": tr("OpenDSS did not calculate it (%s)"),
        "own": tr("its own impedance stays in the script (%s)"),
        "name": tr("the circuit has another LineCode with the name %s"),
    }[w.what]
    return text % w.about if "%s" in text else text
