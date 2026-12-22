"""The connection of an element: bus, phases, wye or delta and kV of each terminal or winding."""

from __future__ import annotations

import re

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QLabel,
                             QLineEdit, QSpinBox, QVBoxLayout)

from ..project.connection import IN_BUS, TWO_ENDS, Connection
from ..project.tables import number

_ALIASES = {"y", "ln", "ll"}                    # other names of wye and delta


class _Row:
    """The widgets of one end."""

    def __init__(self):
        self.bus: QComboBox | None = None
        self.phases: dict[str, QCheckBox] = {}
        self.nodes: QLineEdit | None = None
        self.conn: QComboBox | None = None
        self.kv: QLineEdit | None = None


class ConnectionDialog(QDialog):
    """``submitted`` when OK is clicked; whoever takes ``value`` calls :meth:`finish`."""

    submitted = pyqtSignal()

    def __init__(self, connection: Connection, buses: list[str], parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(self.tr("Connection of %s.%s") % (connection.cls, connection.name))
        self.old = self.value = connection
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
        self.note = QLabel(wordWrap=True)
        self.note.setMinimumWidth(420)
        self.error = QLabel(wordWrap=True)
        self.error.setStyleSheet("color: #d62828")
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.buttons.accepted.connect(self._submit)
        self.buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        for part in (grid, count):
            lay.addLayout(part)
        for w in (self.note, self.error, self.buttons):
            lay.addWidget(w)
        lay.insertStretch(4, 1)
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
        self._filling = False
        self.note.setText(self._describe())
        wrong = self._wrong()
        self.error.setText(wrong)
        self.error.setVisible(bool(wrong))
        self.ok.setEnabled(not wrong)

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

    def _wrong(self) -> str:
        for end in self.value.ends:
            if not end.bus or re.search(r"[\s.,=\"'\[\](){}|!]", end.bus):
                return self.tr("Bus: type a name without spaces or points")
            if any(not n.isdigit() for n in end.nodes):
                return self.tr("Nodes: numbers separated by points, such as 1.2.3")
            if end.kv is not None and (number(end.kv) is None or float(number(end.kv)) <= 0):
                return self.tr("kV: type a number above zero")
        return ""

    def _submit(self) -> None:
        if not self._wrong():
            self.submitted.emit()

    def finish(self, taken: bool, error: str = "") -> None:
        if taken:
            self.accept()
        else:
            self.error.setText(error)
            self.error.setVisible(True)
