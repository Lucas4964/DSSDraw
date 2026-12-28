"""The connection of an element: bus, phases, wye or delta and kV of each terminal or winding, and the LineCode
that a line has on other phases."""

from __future__ import annotations

import re

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QSpinBox

from ..project.connection import IN_BUS, TWO_ENDS, Connection
from ..project.line_geometry import Choices, Line, Stays, Why
from ..project.tables import number
from . import theme
from .dialog import Dialog
from .line_boxes import told
from .search_box import SearchBox

_ALIASES = {"y", "ln", "ll"}                    # other names of wye and delta


class _Row:
    """The widgets of one end."""

    def __init__(self):
        self.bus: QComboBox | None = None
        self.phases: dict[str, QCheckBox] = {}
        self.nodes: QLineEdit | None = None
        self.conn: QComboBox | None = None
        self.kv: QLineEdit | None = None


class ConnectionDialog(Dialog):
    """The connection as it is in the window is ``value``, and ``code`` the LineCode that somebody chose for a line:
    "" is none, and None the one that goes with its phases."""

    def __init__(self, connection: Connection, buses: list[str], choices: Choices, parent=None):
        super().__init__("connection", parent)
        self.setWindowTitle(self.tr("Connection: %s.%s") % (connection.cls, connection.name))
        self.old = self.value = connection
        self.choices, self.code = choices, None
        self._filling = False
        winding = connection.ends[0].winding is not None
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        heads = [self.tr("Winding") if winding else self.tr("Terminal"), self.tr("Bus"), "A", "B", "C", "N",
                 self.tr("Nodes")]
        has_conn, has_kv = any(e.conn for e in connection.ends), any(e.kv for e in connection.ends)
        heads += [self.tr("Connection")] * has_conn + [self.tr("kV")] * has_kv
        for c, text in enumerate(heads):
            grid.addWidget(QLabel(text), 0, c, Qt.AlignmentFlag.AlignHCenter if text in "ABCN" else Qt.AlignmentFlag.AlignLeft)
        self.rows: list[_Row] = []
        for k, end in enumerate(connection.ends):
            row = _Row()
            grid.addWidget(QLabel(end.label), k + 1, 0)
            row.bus = QComboBox(editable=True, minimumContentsLength=12)
            row.bus.addItems(sorted(buses, key=str.lower))
            row.bus.editTextChanged.connect(lambda text, k=k: self._change(k, bus=text.strip()))
            grid.addWidget(row.bus, k + 1, 1)
            for c, letter in enumerate("ABCN"):
                box = row.phases[letter] = QCheckBox()
                box.setToolTip(self.tr("Neutral conductor (node 4)") if letter == "N" else
                               self.tr("Phase %s (node %d)") % (letter, c + 1))
                box.clicked.connect(lambda _on, k=k: self._on_phases(k))
                grid.addWidget(box, k + 1, 2 + c, Qt.AlignmentFlag.AlignHCenter)
            row.nodes = QLineEdit(maximumWidth=90)
            row.nodes.setPlaceholderText(self.tr("automatic"))
            row.nodes.setToolTip(self.tr("The nodes of OpenDSS, in the order of the conductors, such as 2.3 or 1.2.3.0. "
                                         "0 is the ground"))
            row.nodes.textEdited.connect(lambda _text, k=k: self._on_nodes(k))
            grid.addWidget(row.nodes, k + 1, 6)
            c = 7
            if has_conn:
                if end.conn:
                    row.conn = QComboBox()
                    names = [n for n in connection.conns if n.lower() not in _ALIASES]
                    row.conn.addItems(names + [end.conn] * (end.conn.lower() not in (n.lower() for n in names)))
                    row.conn.currentTextChanged.connect(lambda text, k=k: self._change(k, conn=text))
                    grid.addWidget(row.conn, k + 1, c)
                c += 1
            if has_kv and end.kv:
                row.kv = QLineEdit(maximumWidth=80)
                row.kv.textEdited.connect(lambda text, k=k: self._change(k, kv=number(text) or text.strip()))
                grid.addWidget(row.kv, k + 1, c)
            self.rows.append(row)
        grid.setColumnStretch(1, 1)
        self.phases = QSpinBox(minimum=1, maximum=99)
        self.phases.valueChanged.connect(self._on_count)
        count = QHBoxLayout()
        count.addWidget(QLabel(self.tr("Number of phases")))
        count.addWidget(self.phases)
        count.addStretch(1)
        self.codes, self.code_label = SearchBox(), QLabel(self.tr("Line code"))
        self.codes.setToolTip(self.tr("The LineCodes for as many conductors as the line has now"))
        self.codes.lineEdit().setPlaceholderText(self.tr("choose one"))
        self.codes.chosen.connect(lambda _name: self._on_code())
        self.codes.lineEdit().editingFinished.connect(self._on_code)
        line = QHBoxLayout()
        line.addWidget(self.code_label)
        line.addWidget(self.codes, 1)
        self.note = QLabel(wordWrap=True)
        self.note.setMinimumWidth(420)
        self.fill(grid, count, line, self.note)
        self._show()

    # ------------------------------------------------------------ changes
    def _on_phases(self, k: int) -> None:
        on = [c for c, box in self.rows[k].phases.items() if box.isChecked()]
        before = self.value.letters(k) or ""
        if list(before) != sorted(before, key="ABCN".index):       # another order: it stays, new ones go last
            on = [c for c in before if c in on] + [c for c in on if c not in before]
        if on and (k or on != ["N"]):
            self.value = self.value.with_letters(k, "".join(on))
        self._show()                                       # (the last phase cannot be taken off)

    def _on_nodes(self, k: int) -> None:
        nodes = tuple(n for n in re.split(r"[.,\s]+", self.rows[k].nodes.text().strip()) if n)
        self._change(k, nodes=nodes)

    def _on_count(self, phases: int) -> None:
        if not self._filling:
            self.value = self.value.with_phases(phases)
            self._show()

    def _on_code(self) -> None:
        """One of the list; anything else goes back to what it was."""
        text = self.codes.currentText().strip()
        if self.codes.isHidden() or text.lower() not in (n.lower() for n in self.codes.names()):
            self._show()
            return
        code = "" if text == self.tr("none") else text
        self.code = None if code == self._goes_on() else code
        self._show()

    def _change(self, k: int, **values) -> None:
        if not self._filling:
            self.value = self.value.with_end(k, **values)
            self._show()

    def _show(self) -> None:
        """Everything as it is in ``value``; what the user is typing is not rewritten."""
        self._filling = True
        focus = self.focusWidget()
        v = self.value
        for k, (row, end) in enumerate(zip(self.rows, v.ends)):
            if row.bus.currentText().strip() != end.bus:
                row.bus.setEditText(end.bus)
            letters = v.letters(k)
            for c, box in row.phases.items():
                box.setChecked(letters is not None and c in letters)
            for w in (row.bus, *row.phases.values(), row.nodes):
                w.setEnabled(v.used(k))
            if row.nodes is not focus:
                row.nodes.setText(".".join(end.nodes))
            if row.conn is not None:
                i = row.conn.findText(end.conn, Qt.MatchFlag.MatchFixedString)
                row.conn.setCurrentIndex(max(i, 0))
            if row.kv is not None and row.kv is not focus:
                row.kv.setText(end.kv)
        self.phases.setValue(v.phases)
        self._show_code()
        self._filling = False
        self.note.setText(self._describe())
        self.say(self.wrong())
        self.ok.setEnabled(not self.wrong())

    def _follow(self):
        """What takes the place of the LineCode of a line on these phases, or why it cannot go on.  None: it can."""
        def line(c: Connection) -> Line:
            return Line(c.ends[0].spec, str(c.phases), "Yes" if c.switch else "No", c.code)

        return self.choices.follow(line(self.old), line(self.value)) if self.old.code else None

    def _goes_on(self) -> str | None:
        """The LineCode that the geometry and the cable of the line give on these phases; None: somebody has to choose."""
        a = self._follow()
        return None if a is None or isinstance(a, Why) else a.name

    def _show_code(self) -> None:
        """It is there when the LineCode of the line changes with the phases."""
        shown, n = self._follow() is not None, self.value.phases
        if not shown or self.code and not self.choices.fits(self.code, n):       # it was chosen for other phases
            self.code = None
        for w in (self.code_label, self.codes):
            w.setVisible(shown)
        if not shown:
            return
        made = self._goes_on()
        names = [c.name for low, c in self.choices.codes.items() if self.choices.fits(low, n)]
        self.codes.set_names([self.tr("none"), *[made] * (made is not None and made not in names), *names])
        self.codes.set_text(self.tr("none") if self.code == "" else self.code or made or "")
        self.codes.setStyleSheet(f"color: {theme.TYPED}; font-weight: bold" if self.codes.currentText() else "")

    def _describe(self) -> str:
        """In words, where a table of nodes says little."""
        v = self.value
        letters, back = v.letters(0), v.letters(1) if v.kind == TWO_ENDS else None
        if v.kind == TWO_ENDS and back == "":
            return self.tr("Terminal 2 is at the ground (node 0).")
        if v.kind not in (IN_BUS, TWO_ENDS) or not letters or v.phases != 1 or v.ends[0].winding:
            return ""
        a, to = letters[0], letters[1:] if v.kind == IN_BUS else back
        if not to:
            return self.tr("One phase: from %s to the ground.") % a
        if to == "N":
            return self.tr("One phase: from %s to the neutral conductor.") % a
        text = self.tr("One phase, connected between %s and %s.") % (a, to)
        return text + (" " + self.tr("Check N to connect each one to the neutral.") if v.kind == IN_BUS else "")

    def wrong(self) -> str:
        for end in self.value.ends:
            if not end.bus or re.search(r"[\s.,=\"'\[\](){}|!]", end.bus):
                return self.tr("Bus: type a name without spaces or points")
            if any(not n.isdigit() for n in end.nodes):
                return self.tr("Nodes: numbers separated by points, such as 1.2.3")
            if end.kv is not None and (number(end.kv) is None or float(number(end.kv)) <= 0):
                return self.tr("kV: type a number above zero")
        a = self._follow() if self.code is None else None
        return self.tr("%s. Choose another one, or none") % told([Stays("", a)]) if isinstance(a, Why) else ""
