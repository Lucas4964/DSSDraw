"""The narrow panel at the left of the drawing: Selection, Simulation, Project."""

from __future__ import annotations

from PyQt6.QtCore import QRegularExpression, Qt
from PyQt6.QtGui import QRegularExpressionValidator
from PyQt6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTabWidget,
                             QVBoxLayout, QWidget)

from ..sim.studies import StudySpec, defaults, mode_word
from . import settings
from .panels import ExplorerPanel
from .selection import SelectionTree

WIDTH = 200
(COLOR_BLACK, COLOR_LEVELS, COLOR_VOLTAGE, COLOR_LOADING, COLOR_FLOW, COLOR_LOSSES, COLOR_UNBALANCE) = range(7)
LABELS = ("names", "values", "phases", "none")          # in the order of the box


def _seconds(value: str | float) -> str:
    """'3600' -> '1h': the step as one writes it in OpenDSS."""
    s = float(value)
    for size, unit in ((3600, "h"), (60, "m")):
        if s >= size and (s / size).is_integer():
            return f"{s / size:g}{unit}"
    return f"{s:g}s"


def _numbers(pattern: str) -> QLineEdit:
    """A field for one number, with a point or a comma whatever the language of Windows."""
    w = QLineEdit()
    w.setValidator(QRegularExpressionValidator(QRegularExpression(pattern), w))
    return w


class SelectionPage(QWidget):
    """What to place next: the class, its name and the buses it creates."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tree = SelectionTree()
        self.name = QLineEdit(placeholderText=self.tr("automatic"))
        self.name.setToolTip(self.tr("Name of the next element"))
        self.bus = QLineEdit(placeholderText=self.tr("automatic"))
        self.bus.setToolTip(self.tr("Name of the next new bus. Two names, with a comma, for the two ends of a line"))
        lay = QGridLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)
        lay.addWidget(self.tree, 0, 0, 1, 2)
        for r, (text, w) in enumerate(((self.tr("Name"), self.name), (self.tr("New bus"), self.bus)), 1):
            lay.addWidget(QLabel(text), r, 0)
            lay.addWidget(w, r, 1)


class SimulationPage(QWidget):
    """How Solve calculates, and what the drawing shows of it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.settings_button, self.results_button = QPushButton(self.tr("Settings")), QPushButton(self.tr("Results"))
        self.mode = QComboBox()
        self.mode.addItem(self.tr("As in the script"), "")
        self.mode.setItemData(0, self.tr("Solve once, with the options the script sets"), Qt.ItemDataRole.ToolTipRole)
        for word, what in (("Snapshot", self.tr("One power flow")),
                           ("Daily", self.tr("A day in steps of one hour: the daily curves")),
                           ("Yearly", self.tr("A year in steps of one hour: the yearly curves")),
                           ("PeakDay", self.tr("The day of the peak load")),
                           ("DutyCycle", self.tr("Short steps: the duty curves")),
                           ("Time", self.tr("Steps in time, without a curve of its own")),
                           ("Dynamic", self.tr("Electromechanical dynamics, from a power flow")),
                           ("FaultStudy", self.tr("Short-circuit currents at every bus")),
                           ("Harmonic", self.tr("Every harmonic of the spectra, from a power flow")),
                           ("HarmonicT", self.tr("Harmonics along time")),
                           ("Direct", self.tr("Loads as admittances, without iterations")),
                           ("M1", self.tr("Monte Carlo 1: every load at random")),
                           ("M2", self.tr("Monte Carlo 2: days with a random peak")),
                           ("M3", self.tr("Monte Carlo 3: a random load level")),
                           ("MF", self.tr("Monte Carlo of faults: one of the Fault elements at a time")),
                           ("LD1", self.tr("Load-duration curve, each point with the day")),
                           ("LD2", self.tr("Load-duration curve, at one hour of the day"))):
            self.mode.addItem(word, word)
            self.mode.setItemData(self.mode.count() - 1, what, Qt.ItemDataRole.ToolTipRole)
        self.number = _numbers(r"\d{0,8}")
        self.number.setToolTip(self.tr("How many solutions, one for each step"))
        self.stepsize = QLineEdit()
        self.stepsize.setToolTip(self.tr("Time from one solution to the next: 1h, 15m, 1s"))
        self.hour = _numbers(r"\d{0,6}([.,]\d*)?")
        self.hour.setToolTip(self.tr("Hour of the first step"))
        self.loadmult = _numbers(r"\d{0,6}([.,]\d*)?")
        self.loadmult.setToolTip(self.tr("Multiplies every load"))
        self.controlmode = QComboBox()
        self.controlmode.addItem(self.tr("As in the script"), "")
        for word in ("Static", "Event", "Time", "Off"):
            self.controlmode.addItem(word, word)
        self.controlmode.setToolTip(self.tr("When the regulators, capacitor controls and relays act"))
        self.color, self.labels = QComboBox(), QComboBox()
        self.color.addItems([self.tr("Black"), self.tr("Voltage level (kV base)"), self.tr("Voltage (results)"),
                             self.tr("Loading (results)"), self.tr("Power flow (results)"),
                             self.tr("Losses (results)"), self.tr("Unbalance VUF (results)")])
        for text, tip in ((self.tr("Names"), self.tr("Buses and elements, with the phases of those that do not use the three")),
                          (self.tr("Values"), self.tr("After Solve (F2): voltage in pu, power and loading")),
                          (self.tr("Phases"), self.tr("Only the phases")), (self.tr("None"), "")):
            self.labels.addItem(text)
            self.labels.setItemData(self.labels.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
        self.labels.setToolTip(self.tr("Texts on the drawing. Those that do not fit are left out: zoom in to see them"))
        kept = settings.store().value("labels", "names")
        self.labels.setCurrentIndex(LABELS.index(kept) if kept in LABELS else 0)

        buttons = QHBoxLayout()
        for b in (self.settings_button, self.results_button):
            buttons.addWidget(b)
        times = QGridLayout()
        times.setHorizontalSpacing(6)
        times.setVerticalSpacing(2)
        for k, (text, w) in enumerate(((self.tr("Number"), self.number), (self.tr("Step size"), self.stepsize),
                                       (self.tr("Start hour"), self.hour), (self.tr("Load mult."), self.loadmult))):
            times.addWidget(QLabel(text), 2 * (k // 2), k % 2)
            times.addWidget(w, 2 * (k // 2) + 1, k % 2)
        line = QFrame(frameShape=QFrame.Shape.HLine, frameShadow=QFrame.Shadow.Plain)
        line.setStyleSheet("color: #a1b6c4")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(2)
        lay.addLayout(buttons)
        for text, w in ((self.tr("Mode"), self.mode), ("", times), (self.tr("Control mode"), self.controlmode), ("", line),
                        (self.tr("Color"), self.color), (self.tr("Labels"), self.labels)):
            lay.addSpacing(4)
            if text:
                lay.addWidget(QLabel(text))
            lay.addLayout(w) if w is times else lay.addWidget(w)
        lay.addStretch(1)
        self._script: tuple[str, ...] = ()
        self.mode.currentIndexChanged.connect(self._sync)
        self._sync()

    def show_script(self, options: tuple[str, ...]) -> None:
        """What the script leaves set (mode, number, step, hour, load multiplier, control mode)."""
        self._script = options
        self._sync()

    def _sync(self) -> None:
        """The values in grey are those the calculation uses if nothing is typed."""
        word = self.mode.currentData()
        said, number, step, hour, mult, control = self._script or ("",) * 6
        self.mode.setItemText(0, self.tr("As in the script (%s)") % mode_word(said) if said else self.tr("As in the script"))
        used = defaults(word or mode_word(said), number)
        if word:
            number, step = used
        for w, value, counts in ((self.number, number, used[0]), (self.stepsize, step, used[1]), (self.hour, hour, True),
                                 (self.loadmult, mult, True)):
            text = "" if counts is None or value == "" else _seconds(value) if w is self.stepsize else str(value)
            w.setPlaceholderText(text)
            w.setEnabled(bool(word) and counts is not None)
        self.controlmode.setEnabled(bool(word))
        control = "" if word in ("DutyCycle", "Dynamic", "Harmonic", "HarmonicT") else control      # these choose it
        self.controlmode.setItemText(0, control.capitalize() if control else self.tr("Automatic"))

    def spec(self) -> StudySpec | None:
        """The study to run; None: a plain Solve, with what the script sets."""
        word = self.mode.currentData()
        if not word:
            return None

        def real(w: QLineEdit) -> float | None:
            text = w.text().replace(",", ".")
            return float(text) if text.strip(".") else None

        # number and step go also when they are the ones in grey: what one sees is what is used
        number, step = ((w.text().strip() or w.placeholderText()) if w.isEnabled() else "" for w in (self.number, self.stepsize))
        return StudySpec(mode=word, number=int(number or 0) or None, stepsize=step or None, hour=real(self.hour),
                         loadmult=real(self.loadmult), controlmode=self.controlmode.currentData() or None)


class SideBar(QTabWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.selection = SelectionPage()
        self.simulation = SimulationPage()
        self.project = ExplorerPanel()
        self.addTab(self.selection, self.tr("Selection"))
        self.addTab(self.simulation, self.tr("Simulation"))
        self.addTab(self.project, self.tr("Project"))
        self.setMinimumWidth(170)
