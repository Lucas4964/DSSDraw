"""The geometry and the cable of a line, chosen by name: in the window of the line, and in the side bar for the next ones.

The phases of each line choose the places (:mod:`..project.line_geometry`), and the LineCode comes from there.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from html import escape

from PyQt6.QtCore import QCoreApplication, QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import QGridLayout, QLabel, QToolButton, QWidget

from ..project import line_geometry as geo
from ..project.line_geometry import Choice
from . import theme
from .search_box import SearchBox


def _tr(text: str) -> str:
    return QCoreApplication.translate("LineBoxes", text)


def why(w: geo.Why) -> str:
    """Why a line, or a LineCode, stays as it is."""
    text = {
        "switch": _tr("it is a switch"),
        "nodes": _tr("it is on %s with %s conductor(s): only A, B, C and N, the nodes 1 to 4, have a place"),
        "no geometry": _tr("the geometry is missing"),
        "no cable": _tr("the cable is missing"),
        "geometry": _tr("there is no geometry %s"),
        "cable": _tr("there is no cable %s, neither in the circuit nor in the file"),
        "phases": _tr("the geometry %s has %s phase(s)"),
        "no neutral": _tr("the geometry %s has no neutral"),
        "neutrals": _tr("the geometry %s has more than one neutral"),
        "taken": _tr("the LineCode %s of the circuit has %s conductor(s)"),
        "useless": _tr("the cable %s has no resistance or no diameter"),
        "same place": _tr("two cables of the geometry %s touch each other"),
        "ground": _tr("a conductor of the geometry %s is not above the ground"),
        "engine": _tr("OpenDSS did not calculate it (%s)"),
        "own": _tr("its own impedance stays in the script (%s)"),
        "conductors": _tr("the LineCode %s is for %s conductor(s), and the line has %s"),
        "name": _tr("the circuit has another LineCode with the name %s"),
    }[w.what]
    return text % w.about if "%s" in text else text


def told(stays: Sequence[geo.Stays]) -> str:
    """The first ones, each with its reason."""
    texts = [f"{x.name}: {why(x.why)}" if x.name else (text := why(x.why))[:1].upper() + text[1:] for x in stays[:2]]
    return "; ".join(texts) + (_tr(", and %d more") % (len(stays) - 2) if len(stays) > 2 else "")


class LineBoxes(QObject):
    """Three lists to search in, and below them the LineCode that they give.  ``chosen``: what they say now."""

    chosen = pyqtSignal(object)                              # Choice
    geometries_requested = pyqtSignal(str)                   # its window, with this one
    cables_requested = pyqtSignal()                          # another file of cables

    def __init__(self, parent: QWidget, empty: str = ""):
        """``empty``: what a list says without a name."""
        super().__init__(parent)
        self.shown, self._empty = Choice("", "", ""), empty
        self.geometry, self.cable, self.neutral = self.boxes = tuple(SearchBox(parent) for _ in Choice._fields)
        self.geometry.setToolTip(_tr("Where the phases and the neutral are. The phases of each line choose the places"))
        self.cable.setToolTip(_tr("The same cable in all the phases. The list has the ones of the circuit, and then the ones of "
                                  "the file of cables"))
        self.neutral.setToolTip(_tr("The cable of the neutral, if it is another one"))
        for k, box in enumerate(self.boxes):
            box.chosen.connect(lambda _name, k=k: self._typed(k))
            box.lineEdit().editingFinished.connect(lambda k=k: self._typed(k))
        self.more, self.browse = QToolButton(parent, text="..."), QToolButton(parent, text="...")
        self.more.setToolTip(_tr("Line geometries: make one, or change this one"))
        self.more.clicked.connect(lambda: self.geometries_requested.emit(self.geometry.currentText().strip()))
        self.browse.setToolTip(_tr("Choose the CSV file with the cables"))
        self.browse.clicked.connect(self.cables_requested)
        self.result = QLabel(parent, wordWrap=True, textFormat=Qt.TextFormat.RichText)
        self.result.hide()

    def add_to(self, lay: QGridLayout, row: int) -> int:
        """The names, the lists and the buttons, in the first three columns; the row that comes next."""
        for r, (text, box, button) in enumerate(((_tr("Geometry"), self.geometry, self.more), (_tr("Cable"), self.cable, self.browse),
                                                 (_tr("Neutral"), self.neutral, None)), row):
            lay.addWidget(QLabel(text), r, 0)
            lay.addWidget(box, r, 1, 1, 1 if button else 2)
            if button:
                lay.addWidget(button, r, 2)
        lay.addWidget(self.result, row + 3, 0, 1, 3)
        return row + 4

    def set_choices(self, choices: geo.Choices) -> None:
        """What there is to choose from."""
        names = list(choices.cables.values())
        for box, found in zip(self.boxes, (sorted((g.name for g in choices.geometries.values()), key=str.lower), names,
                                           [_tr("same cable"), *names])):
            if box.names() != found:
                box.set_names(found)

    def show_choice(self, now: Choice, base: Choice | None = None) -> None:
        """None: the lines are not alike.  In blue, what is not as in ``base``: it waits for OK."""
        self.shown = now
        for k, (box, name) in enumerate(zip(self.boxes, now)):
            text = _tr("same cable") if box is self.neutral and name == "" else name or ""
            if box.currentText() != text and not (box.hasFocus() and box.lineEdit().isModified()):       # (somebody is typing)
                box.set_text(text)
            box.lineEdit().setPlaceholderText(_tr("(several)") if name is None else self._empty)
            typed = base is not None and name != base[k]
            box.setStyleSheet(f"color: {theme.TYPED}; font-weight: bold" if typed else "")

    def tell(self, codes: Iterable[str] = (), stays: Sequence[geo.Stays] = ()) -> None:
        """The LineCodes, and the lines that do not get one."""
        names = list(dict.fromkeys(codes))
        text = ", ".join(names[:3]) + (_tr(", and %d more") % (len(names) - 3) if len(names) > 3 else "")
        parts = [(theme.TYPED, text)] * bool(names) + [(theme.ERROR, told(stays))] * bool(stays)
        self.result.setText("<br>".join(f'<span style="color: {color}">{escape(t)}</span>' for color, t in parts))
        self.result.setVisible(bool(parts))

    def commit(self, keep: bool = True) -> None:
        """What somebody is typing counts now, or not at all."""
        for k, box in enumerate(self.boxes):
            if box.lineEdit().isModified() and keep:
                self._typed(k)
            box.lineEdit().setModified(False)

    def choose(self, **names: str) -> None:
        """As if somebody chose it: ``geometry="N1"``."""
        self.chosen.emit(self.shown._replace(**names))

    def _typed(self, k: int) -> None:
        box, was = self.boxes[k], self.shown[k]
        box.set_text(box.currentText().strip())              # as the list writes it, if it is one of them
        box.lineEdit().setModified(False)
        text = box.currentText()
        if box is self.neutral and text == _tr("same cable"):
            if was != "":
                self.chosen.emit(self.shown._replace(neutral=""))
        elif text != (was or ""):
            self.chosen.emit(self.shown._replace(**{Choice._fields[k]: text}))
