"""The Elements tab of the results: a class, one of its elements and a quantity, and a table with its values.

With ``(all)`` there is a row for each element.  What is selected on the drawing is shown here too.
"""

from __future__ import annotations

import numpy as np
from PyQt6.QtCore import QAbstractTableModel, QCoreApplication, QEvent, QModelIndex, QSize, QStringListModel, Qt
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QListView, QSplitter,
                             QStyle, QStyledItemDelegate, QTableView, QVBoxLayout, QWidget)

from ..results.quantities import BUS, FOR_A_BUS, SUMMARY, Quantity, Sheet, Values
from . import theme
from .table_dialog import Copying

_TITLE, _INSIDE = Qt.ItemDataRole.UserRole + 1, Qt.ItemDataRole.UserRole + 2
NAME_ROW = 18                                                 # height of a row in the list of the elements
WIDE = 68                                                     # columns with numbers, while there is room for all of them


def _said(text: str) -> str:
    return QCoreApplication.translate("Quantities", text)


class _Names(QStringListModel):
    """The list of the elements; the names that do not fit are shown whole when the pointer stops at them."""

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.SizeHintRole:
            return QSize(10, NAME_ROW)
        if role == Qt.ItemDataRole.ToolTipRole:
            view, name = self.parent(), super().data(index, Qt.ItemDataRole.DisplayRole)
            return name if view.fontMetrics().horizontalAdvance(name) > view.viewport().width() - 8 else None
        return super().data(index, role)


class _Entries(QStyledItemDelegate):
    """The titles of the groups in bold, and what they have a little to the right."""

    def initStyleOption(self, o, index) -> None:
        super().initStyleOption(o, index)
        if index.data(_TITLE):
            o.font.setBold(True)
            o.state |= QStyle.StateFlag.State_Enabled          # (it cannot be chosen, but it is not grey)
        elif index.data(_INSIDE):
            o.text = "    " + o.text


class GroupedBox(QComboBox):
    """A combobox with entries in groups.  The titles of the groups cannot be chosen: a click on one does nothing
    (Qt would take the entry that the pointer crossed last)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setItemDelegate(_Entries(self))
        self.setMaxVisibleItems(50)
        self.view().viewport().installEventFilter(self)

    def add(self, group: str, text: str, data) -> None:
        """``group``: "" for an entry before all of them."""
        if group and self.findData(group, _TITLE) < 0:
            self.addItem(group)
            k = self.count() - 1
            self.setItemData(k, group, _TITLE)
            self.model().item(k).setEnabled(False)
        self.addItem(text, data)
        if group:
            self.setItemData(self.count() - 1, True, _INSIDE)

    def eventFilter(self, o, event) -> bool:
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease) and not (
                self.view().indexAt(event.position().toPoint()).flags() & Qt.ItemFlag.ItemIsEnabled):
            return True
        return super().eventFilter(o, event)


class SheetModel(QAbstractTableModel):
    """A :class:`Sheet`.  ``names``: what each row is about, in a first column; ``title``: the one of that column."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sheet: Sheet | None = None
        self.names: list[str] | None = None
        self.title = ""
        self.order = np.empty(0, int)                          # the rows as they were sorted

    def show(self, sheet: Sheet | None, names: list[str] | None = None, title: str = "") -> None:
        self.beginResetModel()
        self.sheet, self.names, self.title = sheet, names, title
        self.order = np.arange(0 if sheet is None else len(sheet.data))
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.order)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() or self.sheet is None else len(self.sheet.titles) + self.lead

    @property
    def lead(self) -> int:
        """Columns before those of the values."""
        return int(self.names is not None)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        c = index.column() - self.lead
        if role == Qt.ItemDataRole.DisplayRole:
            r = int(self.order[index.row()])
            return self.names[r] if c < 0 else self.sheet.text(r, c)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            side = Qt.AlignmentFlag.AlignLeft if c < 0 else Qt.AlignmentFlag.AlignRight
            return side | Qt.AlignmentFlag.AlignVCenter
        return None

    def headerData(self, k, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole or orientation != Qt.Orientation.Horizontal or self.sheet is None:
            return None
        return self.title if k < self.lead else self.sheet.titles[k - self.lead]

    def sort(self, column: int, order=Qt.SortOrder.AscendingOrder) -> None:
        """What has no value stays at the end."""
        if self.sheet is None or not 0 <= column < self.columnCount():
            return
        down, rows = order == Qt.SortOrder.DescendingOrder, np.arange(len(self.sheet.data))
        x = rows if column < self.lead else self.sheet.data[:, column - self.lead]
        self.beginResetModel()
        self.order = np.argsort(-x if down else x, kind="stable")
        self.endResetModel()

    def widest(self, column: int) -> list[str]:
        """The texts of a column that may be the widest."""
        if column < self.lead:
            return sorted(self.names, key=len)[-20:]
        x = self.sheet.data[:, column - self.lead]
        if not np.isfinite(x).any():
            return []
        return [self.sheet.text(int(k), column - self.lead) for k in (np.nanargmin(x), np.nanargmax(x))]


class SheetView(QTableView):
    """The table: a click on a title sorts it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setModel(SheetModel(self))
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setWordWrap(False)
        self.copying = Copying(self)
        h, v = self.horizontalHeader(), self.verticalHeader()
        v.setVisible(False)
        v.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        v.setDefaultSectionSize(theme.ROW)
        h.setFixedHeight(theme.ROW)
        h.setHighlightSections(False)
        h.setMinimumSectionSize(20)
        h.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.setSortingEnabled(True)
        h.sortIndicatorChanged.connect(lambda *_: self.fit())

    def show_sheet(self, sheet: Sheet | None, names: list[str] | None = None, title: str = "") -> None:
        """With the same columns as before, it stays sorted as it was."""
        m, h = self.model(), self.horizontalHeader()
        before = m.columnCount(), m.title, m.sheet.titles if m.sheet else []
        m.show(sheet, names, title)
        if before == (m.columnCount(), m.title, m.sheet.titles if m.sheet else []):
            if h.sortIndicatorSection() >= 0:
                m.sort(h.sortIndicatorSection(), h.sortIndicatorOrder())
        else:
            h.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.fit()

    def fit(self) -> None:
        """Every column at least as wide as its widest text."""
        m, h = self.model(), self.horizontalHeader()
        cells, titles = self.fontMetrics(), h.fontMetrics()
        need = []
        for c in range(m.columnCount()):
            title = titles.horizontalAdvance(m.headerData(c, Qt.Orientation.Horizontal)) + 12
            if c == h.sortIndicatorSection():
                title += 14                                                   # its arrow
            need.append(max([title] + [cells.horizontalAdvance(t) + 11 for t in m.widest(c)]))
        room = self.viewport().width() - sum(need[:m.lead])
        wide = next((w for w in range(WIDE, 0, -1) if sum(max(n, w) for n in need[m.lead:]) <= room), 0)
        for c, n in enumerate(need):
            h.resizeSection(c, max(n, wide) if c >= m.lead else n)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.fit()


class ElementValues(QWidget):
    """``values`` are those of the last solution.  What was chosen stays when they change."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.values: Values | None = None
        self.cls = ""                                          # shown now: a class, or "" for all of them
        self.picked: dict[str, str] = {}                       # class -> its element that was chosen; "" for (all)
        self.wanted = SUMMARY.title                            # quantity chosen; the one shown may be another
        self.end = 0                                           # the terminal
        self._asked: tuple[str, str] | None = None             # selected on the drawing, and not shown yet
        self._filling = self._old = False
        self.classes, self.list = QComboBox(), QListView()
        self.quantity, self.terminal = GroupedBox(), QComboBox()
        self.table = SheetView()
        self.names = _Names(self.list)
        self.list.setModel(self.names)
        self.list.setUniformItemSizes(True)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.quantity.setFixedWidth(168)
        self.terminal.setFixedWidth(96)
        self.terminal_label = QLabel(self.tr("Terminal"))

        left, right, top = QWidget(), QWidget(), QHBoxLayout()
        lay = QVBoxLayout(left)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(self.classes)
        lay.addWidget(self.list, 1)
        left.setMinimumWidth(80)
        top.setSpacing(6)
        top.addWidget(QLabel(self.tr("Quantity")))
        top.addWidget(self.quantity)
        top.addSpacing(8)
        top.addWidget(self.terminal_label)
        top.addWidget(self.terminal)
        top.addStretch(1)
        lay = QVBoxLayout(right)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addLayout(top)
        lay.addWidget(self.table, 1)
        split = self.split = QSplitter()
        split.addWidget(left)
        split.addWidget(right)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(4)
        split.setStretchFactor(1, 1)
        split.setSizes([112, 560])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addWidget(split)

        self.classes.activated.connect(self._on_class)
        self.list.selectionModel().currentChanged.connect(self._on_name)
        self.quantity.activated.connect(self._on_quantity)
        self.terminal.activated.connect(self._on_terminal)
        self._fill()

    # ------------------------------------------------------- what to show
    def show_values(self, values: Values | None) -> None:
        """Of a new solution; None: another circuit was opened."""
        self.values = values
        if values is None:
            self.cls, self.picked, self._asked, self.end = "", {}, None, 0
        self._refresh()

    def follow(self, cls: str = "", name: str = "") -> None:
        """This element, or bus, was selected on the drawing; without a name, nothing or many of them."""
        self._asked = (cls, name) if name else None
        if name:
            self._refresh()

    def _refresh(self) -> None:
        """At once if it can be seen, or when it is opened."""
        self._old = True
        if self.isVisible():
            self._find_asked()
            self._fill()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._old:
            self._refresh()

    def _find_asked(self) -> None:
        """Go to what was selected on the drawing.  A control or a meter has nothing to show here."""
        v = self.values
        row = None if v is None or self._asked is None else v.index.get(".".join(self._asked).lower())
        if row is None:
            return
        self._asked = None
        cls, _, name = v.names[row].partition(".")
        if self.cls or cls == BUS:                             # (all classes) stays, unless it is a bus
            self.cls = cls
        self._pick(name if self.cls else v.names[row])

    def _pick(self, name: str) -> None:
        if self.picked.get(self.cls, "") != name:
            self.end = 0
        self.picked[self.cls] = name

    def element(self) -> int | None:
        """The row, among the values, of the element that is shown; None: all of the list."""
        name = self.picked.get(self.cls, "")
        return self.values.index.get((f"{self.cls}.{name}" if self.cls else name).lower()) if name else None

    # ------------------------------------------------------------ filling
    def _fill(self) -> None:
        self._old, v = False, self.values
        if v is not None and self.cls and self.cls not in v.of_class:
            self.cls = ""
        self.classes.clear()
        for cls in [""] + (v.classes() if v is not None else []):
            self.classes.addItem(cls or self.tr("(all classes)"), cls)
        self.classes.setCurrentIndex(max(self.classes.findData(self.cls), 0))
        rows = self.rows = v.rows(self.cls) if v is not None else []
        texts = [v.names[r].partition(".")[2] if self.cls else v.names[r] for r in rows]
        name = self.picked.get(self.cls, "")
        at = next((k for k, t in enumerate(texts) if t.lower() == name.lower()), -1) if name else -1
        if at < 0:                                             # it is gone
            self.picked[self.cls] = ""
        self._filling = True
        if self.names.stringList()[1:] != texts:
            self.names.setStringList([self.tr("(all)")] + texts if rows else [])
        index = self.names.index(at + 1)
        self.list.setCurrentIndex(index)
        self.list.scrollTo(index)
        self._filling = False
        self._fill_quantities()

    def shown(self) -> Quantity | None:
        """The quantity of the table."""
        return self.quantity.currentData()

    def _fill_quantities(self) -> None:
        """Those that the element has.  The one that was chosen is shown again wherever it exists."""
        v, one, box = self.values, None if self.values is None else self.element(), self.quantity
        rows = self.rows if one is None else [one]
        have = v.quantities(rows, every=one is None and not self.cls) if rows else []
        plain = SUMMARY if one is None and self.cls != BUS else FOR_A_BUS
        now = next((q for q in have if q.title == self.wanted), next((q for q in have if q.title == plain.title), None))
        box.clear()
        for q in have:
            box.add(_said(q.group) if q.group else "", _said(q.title), q)
            if q is now:
                box.setCurrentIndex(box.count() - 1)
        self._fill_terminals()

    def _fill_terminals(self) -> None:
        one, q = None if self.values is None else self.element(), self.shown()
        ends = self.values.terminals(one, q) if one is not None and q is not None else []
        if q is None or not q.terminal:
            ends = []
        elif ends and self.end not in ends:
            self.end = ends[0]
        self.terminal.clear()
        for t in ends:
            self.terminal.addItem(f"{t + 1}: {self.values.buses[one][t]}", t)
        self.terminal.setCurrentIndex(self.terminal.findData(self.end))
        for w in (self.terminal_label, self.terminal):
            w.setVisible(bool(ends))
        self._fill_table()

    def _fill_table(self) -> None:
        one, q = None if self.values is None else self.element(), self.shown()
        if q is None:
            self.table.show_sheet(None)
        elif one is None:
            title = self.tr("Bus") if self.cls == BUS else self.tr("Element")
            self.table.show_sheet(self.values.sheet(q, self.rows, many=True), self.names.stringList()[1:], title)
        else:
            t = self.end if self.terminal.count() else (self.values.ends[one] or [0])[0] if q.terminal else 0
            self.table.show_sheet(self.values.sheet(q, [one], t))

    # ------------------------------------------------------------- choosing
    def _on_class(self, _k: int) -> None:
        self.cls, self._asked, self.end = self.classes.currentData(), None, 0
        self._fill()

    def _on_name(self, index: QModelIndex, _before: QModelIndex) -> None:
        if self._filling or not index.isValid():
            return
        self._asked = None
        self._pick(index.data() if index.row() else "")
        self._fill_quantities()

    def _on_quantity(self, _k: int) -> None:
        self.wanted = self.shown().title
        self._fill_terminals()

    def _on_terminal(self, _k: int) -> None:
        self.end = self.terminal.currentData()
        self._fill_table()
