"""The page of a bus in the component window ("Node: 671"): its voltage base, the voltage of each
of its nodes after Solve, and what is connected to it."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QBoxLayout, QGridLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from ..model.circuit import CircuitModel, phase_names
from .property_grid import PropertyGrid


class NodePage(QWidget):
    opened = pyqtSignal(str, str)                             # double click on an element: class, name

    def __init__(self, parent=None):
        super().__init__(parent)
        self.name, self.base = QLineEdit(readOnly=True), QLineEdit(readOnly=True)
        self.base.setToolTip(self.tr("Set in OpenDSS > Settings, for the whole circuit"))
        top = QGridLayout()
        top.setHorizontalSpacing(6)
        for c, (text, w) in enumerate(((self.tr("Name"), self.name), (self.tr("Voltage base"), self.base))):
            top.addWidget(QLabel(text), 0, 2 * c)
            top.addWidget(w, 0, 2 * c + 1)
            top.setColumnStretch(2 * c + 1, 1)
        self.volts, self.elements = PropertyGrid(), PropertyGrid()
        self.elements.cellDoubleClicked.connect(self._open)
        self.elements.setToolTip(self.tr("Double click opens the element"))
        self.body = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.body.setSpacing(10)
        self.body.addWidget(self.volts, 1)
        self.body.addWidget(self.elements, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addLayout(top)
        lay.addLayout(self.body, 1)

    def show_node(self, m: CircuitModel, j: int, volts: dict[int, tuple[float, float]]) -> None:
        """``volts``: node -> its voltage in pu (NaN if the bus has no base) and in kV, after a solution."""
        kv, bus = float(m.bus_kv[j]), m.bus_names[j]
        self.name.setText(bus)
        self.base.setText(self.tr("%s kV between lines") % f"{kv:.4g}" if kv > 0 else self.tr("no voltage base"))
        t = self.volts
        t.set_columns([self.tr("NODE"), self.tr("PHASE"), "V (pu)", "V (kV)"])
        nodes = sorted(set(m.bus_nodes[j]) | set(volts))
        t.setRowCount(len(nodes))
        tip = self.tr("From the node to the ground") if volts else self.tr("The voltages appear after Solve (F2)")
        for r, n in enumerate(nodes):
            pu, real = volts.get(n, (None, None))
            for c, text in enumerate((str(n), phase_names(f"x.{n}", 1), "" if pu is None else "?" if pu != pu else f"{pu:.4f}",
                                      "" if real is None else f"{real:.4g}")):
                t.put(r, c, text, tip=tip if c > 1 else "")
        e = self.elements
        rows = [(i, k) for i in m.elements_at_bus(j) for k, b in enumerate(m.elem_buses[i]) if b == j]
        e.set_columns([self.tr("ELEMENT"), self.tr("TERMINAL"), self.tr("PHASES")])
        e.setRowCount(len(rows))
        for r, (i, k) in enumerate(rows):
            for c, text in enumerate((m.elem_names[i], str(k + 1), phase_names(m.elem_specs[i][k], int(m.elem_phases[i])))):
                e.put(r, c, text, tip=m.elem_specs[i][k])
        for w, wide in ((t, 3), (e, 0)):
            h = w.horizontalHeader()
            for c in range(w.columnCount()):
                h.setSectionResizeMode(c, h.ResizeMode.Stretch if w is t or c == wide else h.ResizeMode.ResizeToContents)

    def _open(self, row: int, _col: int) -> None:
        self.opened.emit(*self.elements.item(row, 0).text().split(".", 1))
