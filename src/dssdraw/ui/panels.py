"""Dock panels: library, explorer, properties, console, messages, results.

The property panel is generic: one table driven by the schema
(:class:`~dssdraw.schema.model.PropertyInfo`), with no per-class code.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont
from PyQt6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                             QPlainTextEdit, QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)

from ..schema import model as sm

_GROUPS = [
    ("Circuit elements", (sm.PD, sm.PC, sm.SOURCE)),
    ("Controls and meters", (sm.CONTROL, sm.METER)),
    ("Definitions, curves and data", (sm.GENERAL, sm.OTHER)),
]


class LibraryPanel(QTreeWidget):
    """All engine classes, grouped by role (read-only in this milestone)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderHidden(True)

    def set_schema(self, schema: sm.Schema) -> None:
        self.clear()
        for title, cats in _GROUPS:
            top = QTreeWidgetItem([self.tr(title)])
            top.setFlags(Qt.ItemFlag.ItemIsEnabled)
            for cat in cats:
                for ci in sorted((c for c in schema.classes.values() if c.category == cat), key=lambda c: c.name):
                    it = QTreeWidgetItem([ci.name])
                    tip = f"{ci.name} ({ci.category}, {ci.parent}) - {len(ci.properties)} properties"
                    if ci.probe_error and not ci.properties:
                        it.setForeground(0, QBrush(QColor("#d62828")))
                        tip += f"\n{self.tr('Engine failure')}: {ci.probe_error}"
                    it.setToolTip(0, tip)
                    top.addChild(it)
            self.addTopLevelItem(top)
            top.setExpanded(True)


class ExplorerPanel(QWidget):
    """Hierarchical explorer: classes -> objects (children created on expand)."""

    object_selected = pyqtSignal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.filter = QLineEdit(placeholderText=self.tr("Filter objects..."))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([self.tr("Object"), self.tr("Count")])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.filter)
        lay.addWidget(self.tree)
        self._objects: dict[str, list[str]] = {}
        self.tree.itemExpanded.connect(self._fill)
        self.tree.currentItemChanged.connect(self._current)
        self.filter.textChanged.connect(self._refilter)

    def set_objects(self, objects: dict[str, list[str]]) -> None:
        self._objects = objects
        self._refilter()

    def _refilter(self) -> None:
        text = self.filter.text().strip().lower()
        self.tree.clear()
        for cls in sorted(self._objects, key=str.lower):
            names = [n for n in self._objects[cls] if text in n.lower() or text in cls.lower()] if text else \
                self._objects[cls]
            if not names:
                continue
            top = QTreeWidgetItem([cls, str(len(names))])
            top.setData(0, Qt.ItemDataRole.UserRole, ("class", cls, names))
            top.addChild(QTreeWidgetItem(["..."]))
            self.tree.addTopLevelItem(top)
            if text and len(names) <= 200:
                top.setExpanded(True)

    def _fill(self, item: QTreeWidgetItem) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not data or data[0] != "class" or item.childCount() != 1 or item.child(0).text(0) != "...":
            return
        item.takeChildren()
        cls = data[1]
        for n in data[2]:
            ch = QTreeWidgetItem([n])
            ch.setData(0, Qt.ItemDataRole.UserRole, ("object", cls, n))
            item.addChild(ch)

    def _current(self, cur: QTreeWidgetItem, _prev) -> None:
        data = cur.data(0, Qt.ItemDataRole.UserRole) if cur else None
        if data and data[0] == "object":
            self.object_selected.emit(data[1], data[2])

    def reveal(self, cls: str, name: str) -> None:
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if top.text(0).lower() == cls.lower():
                top.setExpanded(True)
                for k in range(top.childCount()):
                    ch = top.child(k)
                    if ch.text(0).lower() == name.lower():
                        self.tree.blockSignals(True)
                        self.tree.setCurrentItem(ch)
                        self.tree.blockSignals(False)
                        self.tree.scrollToItem(ch)
                        return


class PropertyPanel(QWidget):
    """Generic property table: one row per engine property of the object."""

    COLS = ["Property", "Defined", "Operating", "Default", "Unit", "Type"]

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.title = QLabel(self.tr("No selection"))
        f = self.title.font()
        f.setBold(True)
        self.title.setFont(f)
        self.where = QLabel()
        self.where.setWordWrap(True)
        self.where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels([self.tr(c) for c in self.COLS])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setStretchLastSection(True)
        self.help = QPlainTextEdit(readOnly=True)
        self.help.setMaximumHeight(110)
        lay.addWidget(self.title)
        lay.addWidget(self.where)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.help)
        self.table.currentCellChanged.connect(lambda r, *_: self._show_help(r))
        self._infos: list[sm.PropertyInfo] = []

    def clear_object(self) -> None:
        self.title.setText(self.tr("No selection"))
        self.where.clear()
        self.table.setRowCount(0)
        self.help.clear()

    def show_object(self, ci: sm.ClassInfo | None, cls: str, name: str, defined: dict | None,
                    operating: dict | None, locations: list[str]) -> None:
        self.title.setText(f"{cls}.{name}")
        self.where.setText(self.tr("Defined/edited at: ") + (", ".join(locations[:12]) +
                           (" ..." if len(locations) > 12 else "") if locations else self.tr("(engine default object)")))
        if defined is None:
            self.table.setRowCount(0)
            return
        names, values = defined["names"], defined["values"]
        ops = operating["values"] if operating and operating.get("names") == names else None
        self.table.setRowCount(len(names))
        self._infos = []
        bold = QFont()
        bold.setBold(True)
        for r, (n, v) in enumerate(zip(names, values)):
            info = ci.properties[r] if ci and r < len(ci.properties) and ci.properties[r].name == n else None
            self._infos.append(info)
            default = info.default if info else ""
            dk = info.default_kind if info else sm.UNKNOWN
            cells = [n, v, ops[r] if ops is not None else "", default if dk != sm.UNKNOWN else "?",
                     info.unit if info else "", f"{info.kind}" if info else ""]
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                if c in (1, 2, 3) and len(text) > 24:
                    it.setToolTip(text)                       # full value; the cell is elided
                elif info is not None:
                    it.setToolTip(info.help)
                self.table.setItem(r, c, it)
            if info is not None and dk == sm.STATIC and v.strip() != default.strip():
                self.table.item(r, 1).setFont(bold)               # differs from the static default
            if info is not None and dk != sm.STATIC:
                self.table.item(r, 3).setForeground(QBrush(QColor("#888888")))
                self.table.item(r, 3).setToolTip(self.tr("Default is %s (not a fixed value)") % dk)
            if ops is not None and ops[r] != v:
                self.table.item(r, 2).setForeground(QBrush(QColor("#c1121f")))
        self.table.setColumnHidden(2, ops is None)
        self.table.resizeColumnsToContents()
        for c in range(self.table.columnCount()):
            self.table.setColumnWidth(c, min(self.table.columnWidth(c), 170))

    def _show_help(self, row: int) -> None:
        info = self._infos[row] if 0 <= row < len(self._infos) else None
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


class ConsolePanel(QWidget):
    """Native OpenDSS command console (runs on the Study engine)."""

    submitted = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.out = QPlainTextEdit(readOnly=True)
        self.out.setFont(QFont("Consolas", 9))
        self.out.setMaximumBlockCount(5000)
        row = QHBoxLayout()
        row.addWidget(QLabel("DSS>"))
        self.inp = QLineEdit()
        self.inp.setFont(QFont("Consolas", 9))
        row.addWidget(self.inp)
        lay.addWidget(self.out)
        lay.addLayout(row)
        self._history: list[str] = []
        self._pos = 0
        self.inp.returnPressed.connect(self._submit)
        self.inp.installEventFilter(self)

    def _submit(self) -> None:
        text = self.inp.text().strip()
        if not text:
            return
        self._history.append(text)
        self._pos = len(self._history)
        self.out.appendPlainText(f"DSS> {text}")
        self.inp.clear()
        self.submitted.emit(text)

    def show_result(self, res) -> None:
        if res.error_code:
            self.out.appendPlainText(f"[error {res.error_code}] {res.error_text.strip()}")
        elif res.result:
            self.out.appendPlainText(res.result.strip())

    def eventFilter(self, obj, event) -> bool:
        from PyQt6.QtCore import QEvent

        if obj is self.inp and event.type() == QEvent.Type.KeyPress and self._history:
            if event.key() == Qt.Key.Key_Up:
                self._pos = max(0, self._pos - 1)
                self.inp.setText(self._history[self._pos])
                return True
            if event.key() == Qt.Key.Key_Down:
                self._pos = min(len(self._history), self._pos + 1)
                self.inp.setText(self._history[self._pos] if self._pos < len(self._history) else "")
                return True
        return super().eventFilter(obj, event)


class MessagesPanel(QPlainTextEdit):
    COLORS = {"warning": "#d08a2c", "error": "#e5383b"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setMaximumBlockCount(10000)

    def add(self, level: str, text: str) -> None:
        if level == "debug":
            return
        from PyQt6.QtGui import QPalette

        color = self.COLORS.get(level) or self.palette().color(QPalette.ColorRole.Text).name()
        safe = text.replace("&", "&amp;").replace("<", "&lt;")
        self.appendHtml(f'<span style="color:{color}">[{level}] {safe}</span>')


class ResultsPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.summary = QLabel(self.tr("No results. Solve the circuit (F5)."))
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([self.tr("Bus"), self.tr("Min V (pu)"), self.tr("Max V (pu)")])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.summary)
        lay.addWidget(self.table, 1)

    def show_results(self, res: dict, bus_names: list[str], vmin: np.ndarray, vmax: np.ndarray) -> None:
        p, q = (res["total_power"].tolist() + [0, 0])[:2]
        lw, lq = (res["losses"].tolist() + [0, 0])[:2]
        self.summary.setText(
            f"{'Converged' if res['converged'] else 'NOT converged'} - mode {res['mode']}, "
            f"{res['iterations']} iterations | Source power: {-p:,.1f} kW, {-q:,.1f} kvar | "
            f"Losses: {lw / 1000:,.1f} kW, {lq / 1000:,.1f} kvar  (values from the engine; "
            f"limits {res['limits']['norm_min']:.3f}-{res['limits']['norm_max']:.3f} pu)")
        order = np.argsort(np.where(np.isnan(vmin), np.inf, vmin))[:500]
        self.table.setRowCount(len(order))
        for r, j in enumerate(order.tolist()):
            for c, text in enumerate((bus_names[j], f"{vmin[j]:.4f}", f"{vmax[j]:.4f}")):
                self.table.setItem(r, c, QTableWidgetItem(text))


def short_location(path: Path | str, line: int) -> str:
    return f"{Path(path).name}:{line}"
