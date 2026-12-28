"""The narrow panel at the left of the drawing: Selection, Simulation, Project."""

from __future__ import annotations

from PyQt6.QtCore import QRegularExpression, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QRegularExpressionValidator
from PyQt6.QtWidgets import (QApplication, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                             QSizePolicy, QTabWidget, QToolButton, QVBoxLayout, QWidget)

from ..project.arrangement import Arrangement
from ..project.cables import CLASS as CABLES
from ..project.line_geometry import CLASS as GEOMETRIES
from ..project.line_geometry import Choice, Choices, Line, Stays, Why
from ..sim.studies import StudySpec, defaults, mode_word
from . import settings, theme
from .line_boxes import LineBoxes, told
from .panels import ExplorerPanel
from .search_box import SearchBox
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


class Fold(QToolButton):
    """A title with the arrow of a tree: a click shows the rows below it, or puts them away.  Closed, it says beside the
    title what they have.  ``kept``: the setting that remembers how it was left."""

    def __init__(self, title: str, rows: QWidget, kept: str, tip: str):
        super().__init__(text=title, checkable=True, toolButtonStyle=Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        icon = QIcon()
        icon.addFile("theme:closed.svg", state=QIcon.State.Off)
        icon.addFile("theme:opened.svg", state=QIcon.State.On)
        self.setIcon(icon)
        self.setIconSize(QSize(14, 14))                      # as in the tree, whose titles begin in the same place
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)         # what it says does not widen the bar
        self.setStyleSheet("QToolButton { padding: 1px 0; } QToolButton:checked { background: transparent; border-color: transparent; } "
                           f"QToolButton:hover, QToolButton:focus {{ background: #eef3f7; border-color: {theme.LINE}; }}")
        self.column = 0                                      # where what it says begins
        self._rows, self._kept, self._tip, self._said, self._color = rows, kept, tip, "", theme.TEXT
        self.setChecked(str(settings.store().value(kept, "false")).lower() == "true")
        if not self.isChecked():
            rows.hide()                                      # (not show: it has no parent yet)
        self.toggled.connect(self._toggled)

    def _toggled(self, on: bool) -> None:
        if not on and self._rows.isAncestorOf(QApplication.focusWidget()):
            self.setFocus()                                  # what somebody was typing there counts
        self._rows.setVisible(on)
        settings.store().setValue(self._kept, on)

    def say(self, text: str, color: str) -> None:
        self._said, self._color = text, color
        self.setToolTip(f"{text}\n{self._tip}".strip())                                # (a long name does not fit)
        self.update()

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        if self.isChecked():
            return
        p = QPainter(self)
        p.setPen(QColor(self._color))
        room = self.rect().adjusted(self.column, 0, -2, 0)
        p.drawText(room, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self._said, Qt.TextElideMode.ElideRight, room.width()))


class SelectionPage(QWidget):
    """What to place next: the class, its name, the buses it creates, and the LineCode of the lines, behind an arrow.

    The name and the buses are for one element.  The LineCode stays for the next lines: the one that a geometry and a
    cable give to the letters that are on, or one of the circuit, and then each number of conductors has its own, so that
    a line never gets one of another number: OpenDSS would change the phases of the line.  What was chosen last counts."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tree = SelectionTree()
        self.name = QLineEdit(placeholderText=self.tr("automatic"))
        self.name.setToolTip(self.tr("Name of the next element"))
        self.bus = QLineEdit(placeholderText=self.tr("automatic"))
        self.bus.setToolTip(self.tr("Name of the next new bus. Two names, with a comma, for the two ends of a line"))
        rows = QWidget()
        self.lines = Fold(self.tr("Lines"), rows, "side/lines", self.tr("The geometry and the cable, or the LineCode, of the next lines"))
        self.boxes = LineBoxes(rows, empty=self.tr("none"))
        self.boxes.chosen.connect(self.choose)
        self.code = SearchBox()
        self.code.lineEdit().setPlaceholderText(self.tr("none"))
        self.code.chosen.connect(lambda _name: self._code_typed())
        self.code.lineEdit().editingFinished.connect(self._code_typed)
        self.more = QToolButton(text="...")
        self.more.setToolTip(self.tr("Line code from cables: make one, or change this one"))
        self.made: Choice | None = None                    # the geometry and the cable, if they are the ones that count
        self._chosen: dict[int, str] = {}                  # or the LineCode for so many conductors, in small letters
        self._choices, self._letters = Choices({}, {}, {}), "ABC"
        lay, inside = QGridLayout(self), QGridLayout(rows)
        lay.setContentsMargins(4, 4, 4, 4)
        inside.setContentsMargins(0, 0, 0, 0)
        r = self.boxes.add_to(inside, 0)
        inside.addWidget(QLabel(self.tr("Line code")), r, 0)
        inside.addWidget(self.code, r, 1)
        inside.addWidget(self.more, r, 2)
        lay.addWidget(self.tree, 0, 0, 1, 2)
        for r, (text, w) in enumerate(((self.tr("Name"), self.name), (self.tr("New bus"), self.bus)), 1):
            lay.addWidget(QLabel(text), r, 0)
            lay.addWidget(w, r, 1)
        lay.addWidget(self.lines, 3, 0, 1, 2)
        lay.addWidget(rows, 4, 0, 1, 2)
        titles = max(w.sizeHint().width() for w in self.findChildren(QLabel) if w.text())
        for g in (lay, inside):                              # the boxes stay in line, open or closed
            g.setSpacing(4)
            g.setColumnMinimumWidth(0, titles)
            g.setColumnStretch(1, 1)
        self.lines.column = titles + lay.horizontalSpacing()
        self.set_ready(False)
        self._sync()

    def set_ready(self, on: bool) -> None:
        """There is a circuit."""
        for w in (self.more, self.boxes.more, self.boxes.browse):
            w.setEnabled(on)

    def set_choices(self, choices: Choices, named=None) -> None:
        """What the lines can be made of.  ``named``: how something of before is called now; None: it is another circuit."""
        self._choices = choices
        self.boxes.set_choices(choices)
        if named is None:
            self.made, self._chosen = None, {}
        kept = {n: named(("LineCode", low))[1].lower() for n, low in self._chosen.items()}
        self._chosen = {n: low for n, low in kept.items() if choices.codes.get(low, ("", 0))[1] == n}
        if self.made is not None:
            low = [named((cls, name))[1].lower() for cls, name in zip((GEOMETRIES, CABLES, CABLES), self.made)]
            g = choices.geometries.get(low[0])
            made = Choice(g.name if g else "", *(choices.cables.get(c, "") for c in low[1:]))
            self.made = made if made.geometry or made.cable else None
        self._sync()

    def set_letters(self, letters: str) -> None:
        """The conductors of the next elements."""
        self._letters = letters
        self._sync()

    def choose(self, made: Choice) -> None:
        """A geometry and a cable for the next lines, whatever their letters are."""
        self.made, self._chosen = made if made.geometry or made.cable else None, {}
        self._sync()

    def choose_code(self, name: str) -> None:
        """For the next lines with as many conductors as it has."""
        n = self._choices.codes.get(name.lower(), ("", 0))[1]
        if n and (n == len(self._letters) or self.made is None):
            self._take(name.lower(), n)

    def _take(self, low: str, n: int) -> None:
        """If a geometry and a cable gave it, they go on for the other letters too."""
        m = self._choices.made_of(low)
        one = Choice(*m[:3]) if m else None
        if one is not None and n == len(self._letters) and self._code_of(one).lower() == low:
            self.choose(one)
        else:
            self.made = None
            self._chosen[n] = low
            self._sync()

    def _arranged(self, made: Choice) -> Arrangement | Why:
        return self._choices.of(Line.on(self._letters), made)

    def _code_of(self, made: Choice) -> str:
        a = self._arranged(made)
        return "" if isinstance(a, Why) else a.name

    @property
    def arrangement(self) -> Arrangement | None:
        """The places and the cables of the next line, if the geometry and the cable give them."""
        a = None if self.made is None else self._arranged(self.made)
        return None if isinstance(a, Why) else a

    @property
    def line_code(self) -> str:
        """The one of the next line, "" if none.  The circuit may not have it yet."""
        if self.made is not None:
            return self._code_of(self.made)
        low = self._chosen.get(len(self._letters))
        return self._choices.codes[low][0] if low else ""

    def line_props(self) -> tuple[tuple[str, str], ...]:
        """What the next line gets from one of the circuit: with its unit, because the length would be in the one of the
        LineCode."""
        c = self._choices.codes.get(self.line_code.lower())
        return () if c is None else (("linecode", c.name),) + (("units", c.unit),) * (c.unit not in ("", "none"))

    def _sync(self) -> None:
        self.code.clear()
        self.code.addItems(["", *(c.name for c in self._choices.codes.values() if c.conductors == len(self._letters))])
        self.code.set_text(self.line_code)
        tip = self.tr("LineCode of the next lines: the one of the geometry and the cable, or one of the list, which has those with "
                      "as many conductors as the letters that are on, among A, B, C and N")
        self.code.setToolTip(f"{self.line_code}\n{tip}".strip())                   # (a long name does not fit)
        self.boxes.show_choice(self.made or Choice("", "", ""))
        a = None if self.made is None else self._arranged(self.made)
        stays = [Stays("", a)] if isinstance(a, Why) else []
        self.boxes.tell(stays=stays)
        self.lines.say(told(stays) or self.line_code, theme.ERROR if stays else theme.TEXT)

    def _code_typed(self) -> None:
        """One of the list, or nothing; otherwise it goes back to the one that it was."""
        low, n = self.code.currentText().strip().lower(), len(self._letters)
        if low == self.line_code.lower():
            self.code.set_text(self.line_code)
        elif not low:
            self.made = None
            self._chosen.pop(n, None)
            self._sync()
        elif self._choices.codes.get(low, ("", 0))[1] == n:
            self._take(low, n)
        else:
            self.code.set_text(self.line_code)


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
