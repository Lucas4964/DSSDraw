"""Dock panels: library, explorer, properties, console, messages, results.

The property panel is generic: one table driven by the schema
(:class:`~dssdraw.schema.model.PropertyInfo`), with no per-class code.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PyQt6.QtCore import QPoint, Qt, pyqtSignal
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
    object_activated = pyqtSignal(str, str)              # double click
    object_menu = pyqtSignal(str, str, QPoint)           # right click, global position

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
        self.tree.itemDoubleClicked.connect(lambda item, _c: self._emit(item, self.object_activated))
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(
            lambda p: self._emit(self.tree.itemAt(p), self.object_menu, self.tree.viewport().mapToGlobal(p)))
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
        self._emit(cur, self.object_selected)

    @staticmethod
    def _emit(item: QTreeWidgetItem | None, signal, *args) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if data and data[0] == "object":
            signal.emit(data[1], data[2], *args)

    def clear_current(self) -> None:
        self.tree.blockSignals(True)
        self.tree.setCurrentItem(None)
        self.tree.blockSignals(False)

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
