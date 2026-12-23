"""The Elements tab of the results: a class, one of its elements and a quantity, and a table with its values.

With ``(all)`` there is a row for each element; with one of them, a row for each instant of the calculation.  What
is selected on the drawing is shown here too.
"""

from __future__ import annotations

import numpy as np
from PyQt6.QtCore import QAbstractTableModel, QCoreApplication, QEvent, QModelIndex, QSize, QStringListModel, Qt, QTimer
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QListView, QPushButton,
                             QSplitter, QStyle, QStyledItemDelegate, QTableView, QVBoxLayout, QWidget)

from ..results.quantities import BUS, FOR_A_BUS, SUMMARY, Quantity, Sheet, Values
from . import theme
from .recording import NEW, OVER, READY, RUNNING, Recording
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
    """A :class:`Sheet`.  ``names``: what each row is about, in a first column; ``title``: the one of that column;
    ``instants``: they are not elements, but instants of only one."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sheet: Sheet | None = None
        self.names: list[str] | None = None
        self.title, self.instants = "", False
        self.order = np.empty(0, int)                          # the rows as they were sorted

    def show(self, sheet: Sheet | None, names: list[str] | None = None, title: str = "", instants: bool = False) -> None:
        self.beginResetModel()
        self.sheet, self.names, self.title, self.instants = sheet, names, title, instants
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
            side = Qt.AlignmentFlag.AlignLeft if c < 0 and not self.instants else Qt.AlignmentFlag.AlignRight
            return side | Qt.AlignmentFlag.AlignVCenter
        if role == Qt.ItemDataRole.BackgroundRole and c < 0 and self.instants:
            return theme.brush(theme.FACE)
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

    def show_sheet(self, sheet: Sheet | None, names: list[str] | None = None, title: str = "", instants: bool = False) -> None:
        """With the same columns as before, it stays sorted as it was."""
        m, h = self.model(), self.horizontalHeader()
        before = m.columnCount(), m.title, m.sheet.titles if m.sheet else []
        m.show(sheet, names, title, instants)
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
            least = 40 if m.instants and c < m.lead else 0
            need.append(max([title, least] + [cells.horizontalAdvance(t) + 11 for t in m.widest(c)]))
        room = self.viewport().width() - sum(need[:m.lead])
        wide = next((w for w in range(WIDE, 0, -1) if sum(max(n, w) for n in need[m.lead:]) <= room), 0)
        for c, n in enumerate(need):
            h.resizeSection(c, max(n, wide) if c >= m.lead else n)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.fit()


class ElementValues(QWidget):
    """``values`` are those of the last solution, and ``instants`` how to have all of them, if it has more than one.
    What was chosen stays when they change."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.values: Values | None = None
        self.instants: Recording | None = None
        self._held: tuple = ((), None)                         # the last that was asked to them, and the answer
        self._asking = False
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
        self.hour, self.hour_label = QComboBox(), QLabel()
        self.hour.view().setUniformItemSizes(True)             # (a year has 8760)
        self.graph = QPushButton(self.tr("Graph"))
        self.graph.setCheckable(True)
        self.graph.setAutoDefault(False)
        self.graph.setFixedSize(60, 20)
        self.paper, self.curves = QFrame(), None               # made when it is asked for the first time
        self.paper.setObjectName("paper")
        self.paper.hide()
        self.notice = QLabel()
        self.notice.setWordWrap(True)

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
        for w in (self.terminal_label, self.terminal, self.hour_label, self.hour):
            top.addWidget(w)
        top.addStretch(1)
        top.addWidget(self.graph)
        lay = QVBoxLayout(right)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addLayout(top)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.paper, 1)
        lay.addWidget(self.notice)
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
        self.hour.activated.connect(lambda _k: self._fill_table())
        self.graph.toggled.connect(lambda _on: self._fill_table())
        self._fill()

    # ------------------------------------------------------- what to show
    def show_values(self, values: Values | None, instants: Recording | None = None) -> None:
        """Of a new solution; None: another circuit was opened."""
        self.values, self.instants, self._held = values, instants, ((), None)
        if self._ready():
            self._take_instants()
        if values is None:
            self.cls, self.picked, self._asked, self.end = "", {}, None, 0
        self._refresh()

    def follow(self, cls: str = "", name: str = "") -> None:
        """This element, or bus, was selected on the drawing; without a name, nothing or many of them."""
        self._asked = (cls, name) if name else None
        if name:
            self._refresh()

    def go_on(self) -> None:
        """The next calculation was stopped: these values stay, and nothing has to wait for it any more."""
        if self.instants is not None and self.instants.state == NEW:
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
        for w in (self.hour_label, self.hour):
            w.setVisible(one is None and q is not None and self._ready())
        self._fill_table()

    def _fill_table(self) -> None:
        v, q, rec = self.values, self.shown(), self.instants if self._ready() else None
        one = None if v is None else self.element()
        self.graph.setVisible(rec is not None and one is not None and q is not SUMMARY and bool(np.all(np.diff(rec.at) > 0)))
        if q is None:
            self._show(None)
        elif one is None:
            title = self.tr("Bus") if self.cls == BUS else self.tr("Element")
            k = self.hour.currentIndex()
            at = v if rec is None or k == len(rec.texts) - 1 else self._recorded("instant", k)
            if at is not None:
                self._show(at.sheet(q, self.rows, many=True), self.names.stringList()[1:], title)
        else:
            t = self.end if self.terminal.count() else (v.ends[one] or [0])[0] if q.terminal else 0
            raw = self._recorded(*v.place(one)) if rec is not None else None
            if rec is None:
                self._show(v.sheet(q, [one], t))
            elif raw is not None:
                self._show(v.in_time(q, one, t, raw), rec.texts, rec.title, True)
        self._tell()
        if self.instants is not None and v is not None:        # (when it can be seen: only then is it filled)
            self.instants.start(v, self._on_recorded)
            if self.instants.state == RUNNING:
                QTimer.singleShot(500, self._tell)             # (most of them end before)

    def _show(self, sheet: Sheet | None, *names) -> None:
        """In the table, or as curves."""
        curves = self.graph.isChecked() and not self.graph.isHidden()
        if curves:
            if self.curves is None:
                from .chart import Curves

                self.curves = Curves()
                lay = QVBoxLayout(self.paper)
                lay.setContentsMargins(1, 1, 1, 1)
                lay.addWidget(self.curves)
            rec = self.instants
            self.curves.show_sheet(sheet, rec.at, _said(self.shown().title), self.tr("Angle (°)"), rec.title, rec.spectrum)
        self.table.show_sheet(sheet, *names)
        self.table.setVisible(not curves)
        self.paper.setVisible(curves)

    # ------------------------------------------------------------- the instants
    def _ready(self) -> bool:
        return self.instants is not None and self.instants.state == READY

    def _tell(self) -> None:
        """Why there is only the last instant."""
        rec = self.instants
        text = "" if rec is None else rec.why if rec.state == OVER else self.tr("Recording the instants...") if (
            rec.state == RUNNING) else ""
        self.notice.setText(text)
        self.notice.setVisible(bool(text))

    def _on_recorded(self) -> None:
        """The recording ended, well or not."""
        if self._ready():
            self._take_instants()
        self._old = True
        if self.isVisible():
            self._fill()

    def _take_instants(self) -> None:
        rec = self.instants
        self.values, self._held = rec.values, ((), None)
        self.hour.clear()
        self.hour_label.setText(rec.title)
        self.hour.addItems(rec.texts)
        self.hour.setCurrentIndex(len(rec.texts) - 1)
        self.hour.setFixedWidth(max(52, self.hour.fontMetrics().horizontalAdvance(max(rec.texts, key=len)) + 28))

    def _recorded(self, *what):
        """An element in all the instants, or all of them in one.  None: it was asked for, and the table is filled
        again when it comes.  What is not wanted any more by the time the engine is free is never asked."""
        if self._held[0] == what:
            return self._held[1]
        if not self._asking:
            self._asking, rec = True, self.instants

            def came(raw: dict | None) -> None:
                self._asking = False
                if raw is not None and rec is self.instants:
                    self._held = what, self.values.at(raw) if what[0] == "instant" else raw
                self._fill_terminals()

            rec.ask(what[0], what[1:], came)
        return None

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
