"""Generic, editable property panel.

One table for every class, driven by the schema (no per-class dialogs).  The
"Defined" column is editable with an editor chosen by the property kind;
committing an edit emits ``edit_requested`` - the value shown is only updated
after the engine has accepted it (transaction + rebuild).
"""

from __future__ import annotations

import re

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QPalette
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                             QPlainTextEdit, QSpinBox, QStyledItemDelegate, QTableWidget, QTableWidgetItem,
                             QToolButton, QVBoxLayout, QWidget)

from ..schema import curated
from ..schema import model as sm

# per-winding property -> array property holding all windings
_PW_ARRAY = {"bus": "buses", "conn": "conns", "kv": "kvs", "kva": "kvas", "tap": "taps", "%r": "%rs"}

COL_NAME, COL_DEFINED, COL_OPERATING, COL_DEFAULT, COL_UNIT, COL_TYPE = range(6)


def split_array(value: str) -> list[str]:
    inner = value.strip().strip("[](){}\"'")
    return [x for x in re.split(r"[\s,]+", inner) if x]


class _Delegate(QStyledItemDelegate):
    def __init__(self, panel: "PropertyPanel"):
        super().__init__(panel)
        self.panel = panel

    def createEditor(self, parent, option, index):
        info = self.panel.info_at(index.row())
        if info is None:
            return None
        if info.kind == sm.K_BOOL:
            w = QComboBox(parent)
            w.addItems(["Yes", "No"])
            return w
        if info.kind == sm.K_ENUM and info.enum:
            w = QComboBox(parent)
            w.setEditable(True)
            w.addItems(info.enum)
            return w
        if info.kind == sm.K_REF:
            w = QComboBox(parent)
            w.setEditable(True)
            w.addItem("")
            for cls in info.ref_classes:
                names = self.panel.objects.get(cls) or next(
                    (v for k, v in self.panel.objects.items() if k.lower() == cls.lower()), [])
                w.addItems(sorted(names, key=str.lower))
            return w
        return QLineEdit(parent)

    def setEditorData(self, editor, index):
        text = index.data() or ""
        if isinstance(editor, QComboBox):
            if self.panel.info_at(index.row()).kind == sm.K_BOOL:
                editor.setCurrentIndex(0 if text.strip().lower() in ("yes", "true", "y", "t") else 1)
            else:
                i = editor.findText(text, Qt.MatchFlag.MatchFixedString)
                if i >= 0:
                    editor.setCurrentIndex(i)
                else:
                    editor.setEditText(text)
        else:
            editor.setText(text)

    def setModelData(self, editor, model, index):
        value = editor.currentText() if isinstance(editor, QComboBox) else editor.text()
        self.panel.commit_edit(index.row(), value)        # the engine decides; do not write the cell


class PropertyPanel(QWidget):
    edit_requested = pyqtSignal(str, str, str, str, object)   # cls, name, prop, value, winding|None
    dock_requested = pyqtSignal()                             # the dock / float button
    close_requested = pyqtSignal()                            # Esc
    values_requested = pyqtSignal(str, str)                   # cls, name: edit its lists in a grid

    COLS = ["Property", "Defined", "Operating", "Default", "Unit", "Type"]

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.title = QLabel(self.tr("No selection"))
        f = self.title.font()
        f.setBold(True)
        self.title.setFont(f)
        self.dock_button = QToolButton()
        self.dock_button.clicked.connect(self.dock_requested)
        head = QHBoxLayout()
        head.addWidget(self.title, 1)
        head.addWidget(self.dock_button)
        self.where = QLabel()
        self.where.setWordWrap(True)
        self.where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        wrow = QHBoxLayout()
        self.winding_label = QLabel(self.tr("Winding:"))
        self.winding = QSpinBox(minimum=1, maximum=1)
        wrow.addWidget(self.winding_label)
        wrow.addWidget(self.winding)
        self.values_button = QToolButton()
        self.values_button.setText(self.tr("Edit values..."))
        self.values_button.setToolTip(self.tr("Edit the lists or matrices of this object in a table"))
        self.values_button.clicked.connect(lambda: self.current and self.values_requested.emit(*self.current))
        self.values_button.hide()
        wrow.addWidget(self.values_button)
        wrow.addStretch(1)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels([self.tr(c) for c in self.COLS])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked |
                                   QAbstractItemView.EditTrigger.EditKeyPressed |
                                   QAbstractItemView.EditTrigger.AnyKeyPressed)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.table.setItemDelegateForColumn(COL_DEFINED, _Delegate(self))
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setStretchLastSection(True)
        self.help = QPlainTextEdit(readOnly=True)
        self.help.setMaximumHeight(110)
        lay.addLayout(head)
        lay.addWidget(self.where)
        lay.addLayout(wrow)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.help)
        self.table.currentCellChanged.connect(lambda r, *_: self._show_help(r))
        self.winding.valueChanged.connect(lambda _v: self._refill())
        self._infos: list[sm.PropertyInfo | None] = []
        self._ci: sm.ClassInfo | None = None
        self._defined: dict | None = None
        self._operating: dict | None = None
        self.current: tuple[str, str] | None = None
        self.objects: dict[str, list[str]] = {}
        self.read_only = False
        self._set_winding_visible(False)
        self.set_floating(True)

    # -------------------------------------------------------------- state
    def set_floating(self, floating: bool) -> None:
        self.floating = floating
        self.dock_button.setText(self.tr("Dock on the right") if floating else self.tr("Float"))
        self.dock_button.setToolTip(self.tr("Keep the properties at the right side of the main window") if floating
                                    else self.tr("Show the properties in a window of their own"))

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape and self.floating:       # (an open cell editor takes its own Esc)
            self.close_requested.emit()
            return
        super().keyPressEvent(event)

    def set_objects(self, objects: dict[str, list[str]]) -> None:
        self.objects = objects

    def set_read_only(self, on: bool, why: str = "") -> None:
        self.read_only = on
        self.table.setToolTip(why if on else "")
        self.values_button.setEnabled(not on)
        self._refill()

    def clear_object(self, title: str = "", where: str = "") -> None:
        """No table: nothing is selected, or a bus (``title`` and ``where`` describe it)."""
        self.current = None
        self._defined = self._operating = None
        self.title.setText(title or self.tr("No selection"))
        self.where.setText(where)
        self.table.setRowCount(0)
        self.help.clear()
        self.values_button.hide()
        self._set_winding_visible(False)

    def _set_winding_visible(self, on: bool) -> None:
        self.winding_label.setVisible(on)
        self.winding.setVisible(on)

    def info_at(self, row: int) -> sm.PropertyInfo | None:
        return self._infos[row] if 0 <= row < len(self._infos) else None

    # --------------------------------------------------------------- show
    def show_object(self, ci: sm.ClassInfo | None, cls: str, name: str, defined: dict | None,
                    operating: dict | None, locations: list[str]) -> None:
        same = self.current == (cls, name)
        self.current = (cls, name)
        self._ci, self._defined, self._operating = ci, defined, operating
        self.title.setText(f"{cls}.{name}")
        self.where.setText(self.tr("Defined/edited at: ") + (", ".join(locations[:12]) +
                           (" ..." if len(locations) > 12 else "") if locations else self.tr("(engine default object)")))
        pw = curated.per_winding().get(cls.lower()) if ci else None
        if pw and defined:
            vals = dict(zip((n.lower() for n in defined["names"]), defined["values"]))
            try:
                n = int(float(vals.get("windings", "2")))
            except ValueError:
                n = 2
            self.winding.blockSignals(True)
            self.winding.setMaximum(max(n, 1))
            if not same:
                self.winding.setValue(1)
            self.winding.blockSignals(False)
        self._set_winding_visible(bool(pw))
        self.values_button.setVisible(bool(defined) and cls.lower() in curated.tables())
        row = self.table.currentRow()
        self._refill()
        if same and 0 <= row < self.table.rowCount():
            self.table.setCurrentCell(row, COL_DEFINED)

    def _per_winding_value(self, names_low: list[str], values: list[str], pn: str) -> str | None:
        arr = _PW_ARRAY.get(pn)
        if arr is None or arr not in names_low:
            return None
        items = split_array(values[names_low.index(arr)])
        k = self.winding.value() - 1
        return items[k] if 0 <= k < len(items) else ""

    def _refill(self) -> None:
        ci, defined, operating = self._ci, self._defined, self._operating
        if defined is None:
            self.table.setRowCount(0)
            return
        names, values = defined["names"], defined["values"]
        names_low = [n.lower() for n in names]
        ops = operating["values"] if operating and operating.get("names") == names else None
        pw = curated.per_winding().get(self.current[0].lower()) if self.current else None
        self.table.setRowCount(len(names))
        self._infos = []
        bold = QFont()
        bold.setBold(True)
        italic = QFont()
        italic.setItalic(True)
        faint = QBrush(self.palette().color(QPalette.ColorRole.PlaceholderText))      # follows the theme
        for r, (n, v) in enumerate(zip(names, values)):
            info = ci.properties[r] if ci and r < len(ci.properties) and ci.properties[r].name == n else None
            self._infos.append(info)
            per_w = bool(pw and n.lower() in pw["names"])
            if per_w:
                v = self._per_winding_value(names_low, values, n.lower()) or v
                if ops is not None:
                    ops_v = self._per_winding_value(names_low, ops, n.lower())
            default = info.default if info else ""
            dk = info.default_kind if info else sm.UNKNOWN
            op = (ops_v if per_w and ops is not None and ops_v is not None else (ops[r] if ops is not None else ""))
            cells = [n + (f"  [w{self.winding.value()}]" if per_w else ""), v, op,
                     default if dk != sm.UNKNOWN else "?", info.unit if info else "", info.kind if info else ""]
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                editable = (c == COL_DEFINED and info is not None and not self.read_only
                            and info.kind != sm.K_ACTION and not info.read_fault)
                if not editable:
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if c in (COL_DEFINED, COL_OPERATING, COL_DEFAULT) and len(text) > 24:
                    it.setToolTip(text)
                elif info is not None:
                    it.setToolTip(info.help)
                self.table.setItem(r, c, it)
            if info is not None and dk == sm.STATIC and v.strip() != default.strip() and not per_w:
                self.table.item(r, COL_DEFINED).setFont(bold)
            self.table.item(r, COL_DEFAULT).setForeground(faint)
            if info is not None and dk != sm.STATIC:
                self.table.item(r, COL_DEFAULT).setFont(italic)
                self.table.item(r, COL_DEFAULT).setToolTip(self.tr("Default is %s (not a fixed value)") % dk)
            if ops is not None and op != v:
                self.table.item(r, COL_OPERATING).setForeground(QBrush(QColor("#c1121f")))
        self.table.setColumnHidden(COL_OPERATING, ops is None)
        self.table.resizeColumnsToContents()
        for c in range(self.table.columnCount()):
            self.table.setColumnWidth(c, min(self.table.columnWidth(c), 170))

    # ------------------------------------------------------------- editing
    def commit_edit(self, row: int, value: str) -> None:
        info = self.info_at(row)
        if info is None or self.current is None or self.read_only:
            return
        old = self.table.item(row, COL_DEFINED).text()
        if value == old:
            return
        pw = curated.per_winding().get(self.current[0].lower())
        winding = self.winding.value() if pw and info.name.lower() in pw["names"] else None
        self.edit_requested.emit(self.current[0], self.current[1], info.name, value, winding)

    def _show_help(self, row: int) -> None:
        info = self.info_at(row)
        if info is None:
            self.help.clear()
            return
        extra = []
        if info.enum:
            extra.append(self.tr("Values: ") + ", ".join(info.enum))
        if info.ref_classes:
            extra.append(self.tr("References: ") + ", ".join(info.ref_classes))
        extra.append(self.tr("Type: %s (%s)") % (info.kind, info.kind_source))
        if info.roles:
            extra.append(self.tr("Roles: ") + ", ".join(info.roles))
        self.help.setPlainText(info.help + "\n\n" + "  |  ".join(extra))
