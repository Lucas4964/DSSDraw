"""OpenDSS > Voltage bases: the nominal voltages of the circuit, and the colour of each one."""

from __future__ import annotations

from PyQt6.QtCore import QItemSelectionModel, Qt
from PyQt6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem,
                             QWidget)

from ..project.circuit import CircuitInfo, bases_from_text, missing_bases
from ..project.tables import number
from . import theme
from .dialog import Dialog
from .view_options import ColorButton, ViewOptions

KV, COLOR = 0, 1


class _Table(QTableWidget):
    """Enter ends what is being typed, and never closes the window; Del takes the row away."""

    def __init__(self, delete, parent=None):
        super().__init__(0, 2, parent)
        self._delete = delete
        t = QAbstractItemView.EditTrigger
        self.setEditTriggers(t.DoubleClicked | t.EditKeyPressed | t.AnyKeyPressed)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        h, v = self.horizontalHeader(), self.verticalHeader()
        h.setSectionResizeMode(KV, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(COLOR, QHeaderView.ResizeMode.Fixed)
        h.resizeSection(COLOR, 70)
        h.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        h.setHighlightSections(False)
        h.setFixedHeight(theme.ROW)
        v.hide()
        v.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        v.setDefaultSectionSize(theme.ROW)

    def go(self, row: int) -> None:
        if self.rowCount():
            i = self.model().index(min(max(row, 0), self.rowCount() - 1), KV)
            self.selectionModel().setCurrentIndex(i, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            self.scrollTo(i)

    def keyPressEvent(self, event) -> None:
        editing = self.state() == QAbstractItemView.State.EditingState
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not editing:
                self.go(self.currentRow() + 1)
        elif event.key() == Qt.Key.Key_Delete and not editing:
            self._delete()
        else:
            super().keyPressEvent(event)


class BasesDialog(Dialog):
    """``info``: the open circuit.  ``options``: the colours that the bases have now."""

    def __init__(self, info: CircuitInfo, options: ViewOptions, parent=None):
        super().__init__("bases", parent)
        self.setWindowTitle(self.tr("Voltage bases"))
        self.info, self.options = info, options
        self.table = _Table(self.delete)
        self.table.setHorizontalHeaderLabels([self.tr("Base (kV)"), self.tr("Color")])
        self.add_button = self._button(self.tr("Add"), self.add)
        self.delete_button = self._button(self.tr("Delete"), self.delete)
        self.missing_button = self._button(self.tr("Add missing"), self.add_missing)
        self.missing_button.setToolTip(self.tr("Adds the voltages of the source and of the transformers that are missing"))
        low = QHBoxLayout()
        for b in (self.add_button, self.delete_button, self.missing_button):
            low.addWidget(b)
        low.addStretch(1)
        self.note = QLabel(wordWrap=True)
        self.fill(self.table, low, self.note)
        self.layout().setStretchFactor(self.table, 100)
        # without bases in the script, the voltages of the circuit are what one would type
        for kv in info.settings.bases or ["%g" % kv for _who, kv in info.levels]:
            self._insert(kv)
        self.table.go(0)
        self.table.itemChanged.connect(self._typed)
        self._check()
        self.resize(300, 320)

    def _button(self, text: str, action) -> QPushButton:
        b = QPushButton(text, autoDefault=False)
        b.clicked.connect(lambda _on: action())
        return b

    # -------------------------------------------------------------- rows
    def _insert(self, kv: str = "") -> int:
        t = self.table
        blocked, r = t.blockSignals(True), t.rowCount()
        t.insertRow(r)
        t.setItem(r, KV, QTableWidgetItem(kv))
        place = QTableWidgetItem()                              # under the square
        place.setFlags(Qt.ItemFlag.ItemIsEnabled)
        t.setItem(r, COLOR, place)
        square = ColorButton("#ffffff", self.tr("Color of the voltage base"))
        square.setFixedSize(34, 15)
        square.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        square.setToolTip(self.tr("Click to choose another color. It is the same in every circuit"))
        square.own = False                                      # chosen in this window
        square.chosen.connect(lambda _c, b=square: setattr(b, "own", True))
        cell = QWidget()
        lay = QHBoxLayout(cell)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(square, 0, Qt.AlignmentFlag.AlignCenter)
        cell.square = square
        t.setCellWidget(r, COLOR, cell)
        t.blockSignals(blocked)
        self._paint(r)
        return r

    def square(self, r: int) -> ColorButton:
        return self.table.cellWidget(r, COLOR).square

    def _text(self, r: int) -> str:
        return self.table.item(r, KV).text().strip()

    def _kv(self, r: int) -> float | None:
        """The voltage of a row; None if it is not one."""
        v = number(self._text(r))
        return float(v) if v is not None and float(v) > 0 else None

    def _paint(self, r: int) -> None:
        """Until one is chosen here, the square has the colour that the base has on the drawing."""
        kv, square = self._kv(r), self.square(r)
        if not square.own:
            square.set_color("#ffffff" if kv is None else self.options.color_of(kv))

    # ----------------------------------------------------------- actions
    def add(self) -> None:
        empty = next((r for r in range(self.table.rowCount()) if not self._text(r)), None)
        r = self._insert() if empty is None else empty
        self.table.setFocus()
        self.table.go(r)
        self.table.editItem(self.table.item(r, KV))
        self._check()

    def delete(self) -> None:
        r = self.table.currentRow()
        if r >= 0:
            self.table.removeRow(r)
            self.table.go(r)
            self._check()

    def add_missing(self) -> None:
        for _who, kv in self._missing():
            self.table.go(self._insert("%g" % kv))
        self._check()

    def _typed(self, item: QTableWidgetItem) -> None:
        if item.column() == KV:
            self._paint(item.row())
            self._check()

    # ------------------------------------------------------------ values
    def _missing(self) -> list[tuple[str, float]]:
        bases = [kv for r in range(self.table.rowCount()) if (kv := self._kv(r)) is not None]
        return missing_bases(self.info.levels, bases)

    def bases(self) -> list[str]:
        """Highest first, as they go to the script (see ``wrong``)."""
        return bases_from_text(" ".join("%g" % kv for r in range(self.table.rowCount()) if (kv := self._kv(r)) is not None)) or []

    def colors(self) -> dict[float, str]:
        """The colours chosen in this window."""
        return {float("%g" % kv): self.square(r).color for r in range(self.table.rowCount())
                if self.square(r).own and (kv := self._kv(r)) is not None}

    def _problem(self) -> str:
        seen = set()
        for r in range(self.table.rowCount()):
            text, kv = self._text(r), self._kv(r)
            if not text:
                continue                                        # a row that was not filled in is no base
            if kv is None:
                return self.tr("%s: type a number above zero, such as 13.8") % text
            if "%g" % kv in seen:
                return self.tr("%g kV is there twice") % kv
            seen.add("%g" % kv)
        return "" if seen else self.tr("A circuit needs at least one voltage base")

    def _check(self) -> None:
        missing = self._missing()
        self.missing_button.setEnabled(bool(missing))
        self.delete_button.setEnabled(self.table.rowCount() > 0)
        self.note.setText(self.tr("Missing: %s.") % ", ".join(f"{kv:g} kV ({who})" for who, kv in missing[:6]) if missing else
                          self.tr("One line-to-line voltage for each level of the circuit. OpenDSS needs them to give "
                                  "voltages in pu."))
        self.say(self._problem())

    def wrong(self) -> str:
        """OK is always there: what is being typed only counts when it is clicked."""
        self._check()
        return self._problem()
