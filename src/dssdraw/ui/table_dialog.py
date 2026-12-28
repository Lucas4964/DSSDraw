"""A grid for the lists and matrices of an object ("Edit values..." in the properties).

It works like a spreadsheet: type, Enter goes down, copy and paste from Excel, Ctrl+Z.
Nothing reaches the circuit before OK, which makes one single edit.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
from PyQt6.QtCore import (QAbstractTableModel, QEvent, QItemSelectionModel, QLocale, QModelIndex, QObject, QPointF, QRectF, Qt,
                          pyqtSignal)
from PyQt6.QtGui import QColor, QGuiApplication, QKeySequence, QPainter, QPalette, QPen, QPolygonF
from PyQt6.QtWidgets import (QAbstractItemDelegate, QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QFileDialog,
                             QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QSizePolicy, QTableView,
                             QTabWidget, QVBoxLayout, QWidget)

from ..project import tables
from . import help, settings, theme


def clipboard():
    """The clipboard of the system (the tests use one of their own)."""
    return QGuiApplication.clipboard()


_NUMBER = re.compile(r"-?(\d{1,3}(,\d{3})+|\d*)(\.\d*)?(e[+-]?\d+)?")


def copy_cells(view: QTableView, titles: bool = False, rows: int | None = None) -> None:
    """The selection as a spreadsheet expects it: tabs, and the decimal sign of the system.  ``titles``: with
    those of the columns.  ``rows``: how many have values, if not all."""
    model, point = view.model(), QLocale.system().decimalPoint()
    lines, cols = set(), set()
    for block in view.selectionModel().selection():
        lines.update(range(block.top(), block.bottom() + 1))
        cols.update(c for c in range(block.left(), block.right() + 1) if not view.isColumnHidden(c))

    def text(r: int, c: int) -> str:
        said = str(model.index(r, c).data() or "")
        return said.replace(",", "").replace(".", point) if _NUMBER.fullmatch(said) else said

    out = ["\t".join(text(r, c) for c in sorted(cols)) for r in sorted(lines) if rows is None or r < rows]
    if titles and out:
        out.insert(0, "\t".join(str(model.headerData(c, Qt.Orientation.Horizontal) or "") for c in sorted(cols)))
    if out:
        clipboard().setText("\n".join(out))


class Copying(QObject):
    """Ctrl+C and the right button of a table that is only read."""

    def __init__(self, view: QTableView):
        super().__init__(view)
        self.view, self.menu = view, QMenu(view)
        self.menu.addAction(self.tr("Copy") + "\tCtrl+C", lambda: copy_cells(view))
        self.menu.addAction(self.tr("Copy with titles"), lambda: copy_cells(view, titles=True))
        view.installEventFilter(self)
        view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        view.customContextMenuRequested.connect(self._open)

    def _open(self, pos) -> None:
        for a in self.menu.actions():
            a.setEnabled(self.view.selectionModel().hasSelection())
        self.menu.popup(self.view.viewport().mapToGlobal(pos))

    def eventFilter(self, _view, event) -> bool:
        if event.type() == QEvent.Type.KeyPress and event.matches(QKeySequence.StandardKey.Copy):
            copy_cells(self.view)
            return True
        return False


class Grid(QAbstractTableModel):
    """Columns of numbers, as texts.  ``grows``: a blank row at the end takes new values.
    ``square``: a symmetric matrix, where a cell also sets its mirror image.
    ``step`` > 0: the first column is not data, it shows the hour (row x step)."""

    edited = pyqtSignal()

    def __init__(self, titles: list[str], columns: list[list[str]], grows: bool, square: bool = False, parent=None):
        super().__init__(parent)
        self.titles, self.grows, self.square = titles, grows, square
        self.step = 0.0
        self.read_only = False
        n = max((len(c) for c in columns), default=0)
        self.columns = [c + [""] * (n - len(c)) for c in columns]
        self._undo: list[tuple[list[list[str]], float]] = []
        self._redo: list[tuple[list[list[str]], float]] = []

    @property
    def rows(self) -> int:
        return len(self.columns[0]) if self.columns else 0

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else self.rows + (self.grows and not self.read_only)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.titles)

    def computed(self, c: int) -> bool:
        return c == 0 and self.step > 0

    def take(self, c: int, text: str) -> str | None:
        """What a cell of this column keeps of a text; None: it does not take it."""
        return tables.number(text) if text else ""

    def new_row(self) -> list[str]:
        """What a row begins with."""
        return [""] * len(self.columns)

    def text(self, r: int, c: int) -> str:
        if r >= self.rows:
            return ""
        return tables.fmt((r + 1) * self.step) if self.computed(c) else self.columns[c][r]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        r, c = index.row(), index.column()
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            return self.text(r, c)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignHCenter if self.square else Qt.AlignmentFlag.AlignRight)
        if role == Qt.ItemDataRole.BackgroundRole and (self.computed(c) or self.read_only or self.square and c > r):
            return theme.brush(theme.FACE)
        return None

    def headerData(self, k, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return self.titles[k]
        return str(k + 1) if k < self.rows else "*"

    def flags(self, index):
        f = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        return f if self.read_only or self.computed(index.column()) else f | Qt.ItemFlag.ItemIsEditable

    # --------------------------------------------------------- changing
    def _remember(self) -> None:
        self._undo.append(([list(c) for c in self.columns], self.step))
        self._redo.clear()

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole) -> bool:
        r, c = index.row(), index.column()
        new = self.take(c, str(value).strip())
        if role != Qt.ItemDataRole.EditRole or new is None or new == self.text(r, c):
            return False
        self.fill([r], c, new)
        return True

    def fill(self, rows: list[int], c: int, new: str) -> None:
        """The same value in these rows of a column, as one step to undo."""
        self._remember()
        for r in rows:
            if r >= self.rows:                               # typed in the blank row: there is another one below
                self.beginInsertRows(QModelIndex(), r + 1, r + 1)
                for col, v in zip(self.columns, self.new_row()):
                    col.append(v)
                self.endInsertRows()
            self.columns[c][r] = new
            if self.square:
                self.columns[r][c] = new
            self.headerDataChanged.emit(Qt.Orientation.Vertical, r, r)
        self.dataChanged.emit(self.index(0, 0), self.index(self.rowCount() - 1, self.columnCount() - 1))
        self.edited.emit()

    def replace(self, columns: list[list[str]], step: float | None = None) -> None:
        """All the values at once, as one step to undo."""
        self._remember()
        self._set(columns, self.step if step is None else step)

    def load(self, columns: list[list[str]]) -> None:
        """The values of something else: there is nothing to undo."""
        self._undo.clear()
        self._redo.clear()
        self._set(columns, self.step)

    def _set(self, columns: list[list[str]], step: float) -> None:
        self.beginResetModel()
        n = max((len(c) for c in columns), default=0)
        self.columns, self.step = [c + [""] * (n - len(c)) for c in columns], step
        self.endResetModel()
        self.edited.emit()

    def undo(self, forward: bool = False) -> None:
        source, other = (self._redo, self._undo) if forward else (self._undo, self._redo)
        if source:
            other.append((self.columns, self.step))
            self._set(*source.pop())

    def put(self, r: int, c: int, cells: list[list[str]]) -> int:
        """Write a block with its corner at (r, c); returns how many of its columns did not fit."""
        new = [list(col) for col in self.columns]
        if self.grows:
            for col in new:
                col += [""] * (r + len(cells) - len(col))
        for i, row in enumerate(cells):
            for j, v in enumerate(row):
                if r + i < len(new[0]) and c + j < len(new) and not self.computed(c + j):
                    new[c + j][r + i] = v
                    if self.square:
                        new[r + i][c + j] = v
        self.replace(new)
        return max(0, c + max(map(len, cells)) - len(new))


class GridView(QTableView):
    """A table with the keys of a spreadsheet."""

    message = pyqtSignal(str)

    def __init__(self, grid: Grid, parent=None):
        super().__init__(parent)
        self.setModel(grid)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed |
                             QAbstractItemView.EditTrigger.AnyKeyPressed)
        h, v = self.horizontalHeader(), self.verticalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        h.setMinimumSectionSize(50)
        v.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        v.setDefaultSectionSize(theme.ROW)
        h.setFixedHeight(theme.ROW)
        for w in (h, v):
            w.setHighlightSections(False)
        self.take_hours = None                    # called with pasted rows that begin with their hour
        self._at = (0, 0)
        grid.modelAboutToBeReset.connect(lambda: setattr(self, "_at", self._current()))
        grid.modelReset.connect(lambda: self.go(*self._at))

    @property
    def grid(self) -> Grid:
        return self.model()

    def _current(self) -> tuple[int, int]:
        i = self.currentIndex()
        return (i.row(), i.column()) if i.isValid() else (0, 0)

    def go(self, r: int, c: int) -> None:
        g = self.grid
        if g.rowCount():
            c = max(c, 1 if g.computed(0) and g.columnCount() > 1 else 0)
            i = g.index(min(max(r, 0), g.rowCount() - 1), min(c, g.columnCount() - 1))
            # not setCurrentIndex: with Ctrl still down (Ctrl+V) it would add to the selection
            self.selectionModel().setCurrentIndex(i, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            self.scrollTo(i)

    def closeEditor(self, editor, hint) -> None:
        super().closeEditor(editor, hint)
        if hint == QAbstractItemDelegate.EndEditHint.SubmitModelCache:           # Enter
            r, c = self._current()
            self.go(r + 1, c)

    def commitData(self, editor) -> None:
        text = editor.text().strip() if isinstance(editor, QLineEdit) else ""
        if text and tables.number(text) is None:
            self.message.emit(self.tr("'%s' is not a number") % text)
        super().commitData(editor)

    def keyPressEvent(self, event) -> None:
        editing = self.state() == QAbstractItemView.State.EditingState
        if event.matches(QKeySequence.StandardKey.Paste):
            self.paste()
        elif event.matches(QKeySequence.StandardKey.Copy):
            self.copy()
        elif event.matches(QKeySequence.StandardKey.Undo):
            self.grid.undo()
        elif event.matches(QKeySequence.StandardKey.Redo):
            self.grid.undo(forward=True)
        elif event.key() == Qt.Key.Key_Delete and not editing:
            self.clear_cells()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not editing:
            r, c = self._current()
            self.go(r + 1, c)
        else:
            super().keyPressEvent(event)

    def copy(self) -> None:
        copy_cells(self, rows=self.grid.rows)

    def paste(self) -> None:
        g = self.grid
        if g.read_only:
            return
        try:
            cells = tables.parse_rows(clipboard().text())
        except ValueError as e:
            self.message.emit(self.tr("Nothing pasted: '%s' is not a number (line %d)") % (e.args[1], e.args[0]))
            return
        if not cells:
            self.message.emit(self.tr("Nothing pasted: there are no numbers in the clipboard"))
            return
        r, c = self._current()
        picked = self.selectedIndexes()
        if picked:                                                       # the corner of the selection, like Excel
            r, c = min(i.row() for i in picked), min(i.column() for i in picked)
        width = min(map(len, cells))
        if g.computed(0):                                                # the hours of a fixed interval are not data
            c = max(c, 1)
            if width > 1 and tables.rising([row[0] for row in cells]):
                if r == 0 and self.take_hours is not None and self.take_hours(cells):
                    return
                cells = [row[1:] for row in cells]
        if len(cells) == 1 and len(cells[0]) > g.columnCount() - c:
            cells = [[v] for v in cells[0]]                              # a list on one line
        left = g.put(r, c, cells)
        self.go(r, c)
        self.message.emit(self.tr("%d row(s) pasted") % len(cells) +
                          (self.tr("; %d column(s) did not fit") % left if left else ""))

    def clear_cells(self) -> None:
        g = self.grid
        picked = [(i.row(), i.column()) for i in self.selectedIndexes() if i.row() < g.rows and not g.computed(i.column())]
        if g.read_only or g.square or not picked:
            return
        new = [list(c) for c in g.columns]
        for r, c in picked:
            new[c][r] = ""
        g.replace(new)

    def insert_row(self) -> None:
        g, (r, c) = self.grid, self._current()
        at = min(r + 1, g.rows)
        g.replace([col[:at] + [v] + col[at:] for col, v in zip(g.columns, g.new_row())])
        self.go(at, c)
        self.setFocus()

    def delete_rows(self) -> None:
        g, (r, c) = self.grid, self._current()
        gone = {i.row() for i in self.selectedIndexes()} or {r}
        if any(k < g.rows for k in gone):
            g.replace([[v for k, v in enumerate(col) if k not in gone] for col in g.columns])
            self.go(min(gone), c)
        self.setFocus()


class Plot(QWidget):
    """The curve being edited; the current row stands out."""

    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.kind, self.row = kind, 0
        self.x, self.ys, self.label = np.empty(0), [np.empty(0)], ""
        self.setMinimumSize(380, 260)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def show_data(self, x: np.ndarray, ys: list[np.ndarray], label: str) -> None:
        self.x, self.ys, self.label = x, ys, label
        self.update()

    def show_row(self, row: int) -> None:
        self.row = row
        self.update()

    def _shown(self) -> tuple[np.ndarray, list[np.ndarray]]:
        """Finite points (positive ones, on logarithmic axes)."""
        if self.kind != "loglog":
            return self.x, self.ys
        def log(v):
            return np.log10(np.where(v > 0, v, np.nan))
        return log(self.x), [log(y) for y in self.ys]

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = self.palette()
        dark = pal.color(QPalette.ColorRole.Base).lightness() < 128
        p.fillRect(self.rect(), pal.color(QPalette.ColorRole.Base))
        grey = pal.color(QPalette.ColorRole.PlaceholderText)
        area = QRectF(self.rect()).adjusted(56, 16, -16, -42)
        x, ys = self._shown()
        good = [np.isfinite(x) & np.isfinite(y) for y in ys]
        if not any(g.any() for g in good) or area.width() < 20 or area.height() < 20:
            p.setPen(grey)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.tr("The curve appears here"))
            return
        steps, bars = self.kind == "steps", self.kind == "bars"
        width = float(x[0]) if steps and len(x) and x[0] > 0 else 0.0         # each value lasts one interval
        allx = np.concatenate([x[g] for g in good])
        ally = np.concatenate([y[g] for y, g in zip(ys, good)])
        x0, x1 = float(allx.min()) - width, float(allx.max())
        if bars:
            x0, x1 = x0 - 1, x1 + 1
        y0, y1 = float(ally.min()), float(ally.max())
        if self.kind != "loglog":
            y0, y1 = min(y0, 0.0), max(y1, 0.0)
        if x1 <= x0:
            x0, x1 = x0 - 0.5, x1 + 0.5
        if y1 <= y0:
            y0, y1 = y0 - 0.5, y1 + 0.5
        y1 += 0.05 * (y1 - y0)
        sx, sy = area.width() / (x1 - x0), area.height() / (y1 - y0)

        def at(u, v):
            return area.left() + (u - x0) * sx, area.bottom() - (v - y0) * sy

        line = QColor(grey)
        line.setAlpha(60)
        for v in ticks(y0, y1, max(2, int(area.height() // 45)), self.kind == "loglog"):
            _, py = at(x0, v)
            p.setPen(QPen(line, 1))
            p.drawLine(QPointF(area.left(), py), QPointF(area.right(), py))
            p.setPen(grey)
            p.drawText(QRectF(0, py - 9, 50, 18), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self._name(v))
        marks = ticks(x0, x1, max(2, int(area.width() // 70)), self.kind == "loglog")
        for u in x[good[0]].tolist() if bars and len(x) <= area.width() // 30 else marks:
            px, _ = at(u, y0)
            p.setPen(grey)
            p.drawText(QRectF(px - 34, area.bottom() + 4, 68, 16), Qt.AlignmentFlag.AlignCenter, self._name(u))
        p.drawText(QRectF(area.left(), area.bottom() + 21, area.width(), 18), Qt.AlignmentFlag.AlignCenter, self.label)

        colors = [QColor("#4cc2ff" if dark else "#0067c0"), QColor("#ffb454" if dark else "#c75300")]
        for color, y, g in list(zip(colors, ys, good))[::-1]:
            u, v = x[g], y[g]
            if not len(u):
                continue
            here = self.row < len(g) and g[self.row]
            px, py = at(u, v)
            _, base = at(x0, 0.0 if self.kind != "loglog" else y0)
            wash = QColor(color)
            wash.setAlpha(110)
            if bars:
                w = max(2.0, min(14.0, 0.6 * sx))
                for k, (a, b) in enumerate(zip(px.tolist(), py.tolist())):
                    p.fillRect(QRectF(QPointF(a - w / 2, min(b, base)), QPointF(a + w / 2, max(b, base))),
                               color if here and k == int(g[:self.row].sum()) else wash)
                continue
            if here:
                cx, cy = at(x[self.row], y[self.row])
                if width:
                    p.fillRect(QRectF(QPointF(cx - max(width * sx, 2.0), min(cy, base)), QPointF(cx, max(cy, base))), wash)
                else:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(wash)
                    p.drawEllipse(QPointF(cx, cy), 7, 7)
            if width:
                px, py = np.column_stack((px - width * sx, px)).ravel(), np.repeat(py, 2)
            dense = len(px) > 4 * area.width()                      # a wide smooth line would take half a second
            px, py = _thin(px, py, int(area.width()))
            p.setRenderHint(QPainter.RenderHint.Antialiasing, not dense)
            p.setPen(QPen(color, 0 if dense else 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolyline(QPolygonF([QPointF(a, b) for a, b in zip(px.tolist(), py.tolist())]))
            if not width and len(u) <= 200:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(color)
                for a, b in zip(px.tolist(), py.tolist()):
                    p.drawEllipse(QPointF(a, b), 3, 3)

    def _name(self, v: float) -> str:
        return f"{10 ** v:.4g}" if self.kind == "loglog" else f"{0.0 if abs(v) < 1e-12 else v:.6g}"


def ticks(a: float, b: float, n: int, log: bool = False) -> list[float]:
    """About ``n`` round values between two; ``log``: of the logarithms."""
    if log:
        decades = range(int(np.floor(a)), int(np.floor(b)) + 1)
        for parts in ((1,), (1, 3), (1, 2, 5)):                  # as many as fit
            out = [v for k in decades for m in parts if a <= (v := k + float(np.log10(m))) <= b]
            if len(out) >= 3:
                break
        if len(out) >= 2:
            return out
    raw = (b - a) / n
    mag = 10.0 ** np.floor(np.log10(raw))
    step = float(next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw * 0.999))
    return [k * step for k in range(int(np.ceil(a / step - 1e-9)), int(np.floor(b / step + 1e-9)) + 1)]


def _thin(x: np.ndarray, y: np.ndarray, pixels: int) -> tuple[np.ndarray, np.ndarray]:
    """At most a few points per pixel, keeping every peak."""
    k = len(x) // (2 * max(pixels, 1))
    if k < 2:
        return x, y
    n = len(x) // k * k
    low, high = y[:n].reshape(-1, k).min(axis=1), y[:n].reshape(-1, k).max(axis=1)
    return np.repeat(x[:n:k], 2), np.column_stack((low, high)).ravel()


def _curve_view(t: tables.Table, parent: QWidget) -> GridView:
    """The columns of a curve."""
    grid = Grid([c.prop for c in t.columns], [c.values for c in t.columns], grows=True, parent=parent)
    grid.step = float(t.interval) if t.interval is not None else 0.0
    view = GridView(grid)
    view.verticalHeader().setVisible(t.interval is None)
    for k, c in enumerate(t.columns):
        view.setColumnHidden(k, c.optional and not c.values)
    return view


def _matrix_tabs(t: tables.Table, parent: QWidget) -> tuple[QTabWidget, list[GridView]]:
    """One tab for each matrix."""
    tabs, views = QTabWidget(), []
    for m in t.matrices:
        n = len(m.values)
        grid = Grid([str(k + 1) for k in range(n)], [list(r) for r in m.values], grows=False, square=True, parent=parent)
        grid.read_only = m.locked
        views.append(GridView(grid))
        tabs.addTab(views[-1], m.column.prop)
    return tabs, views


def _draw(plot: Plot, t: tables.Table, g: Grid) -> list[np.ndarray]:
    """Show the numbers of the grid as a curve; the columns, as numbers."""
    num = [np.array([float(v) if v else np.nan for v in c]) for c in g.columns]
    x = (np.arange(g.rows) + 1) * g.step if g.step > 0 else num[0]
    plot.kind = "line" if t.plot == "steps" and g.step <= 0 else t.plot
    ys = num[1:2] if t.plot == "bars" else num[1:]                 # a spectrum shows its magnitudes
    plot.show_data(x, ys, QGuiApplication.translate("TableDialog", "hour") if t.interval is not None else t.columns[0].prop)
    return num


class Characteristic(QWidget):
    """The curve or the matrices of an object, to look at: a tab of the component window."""

    opened = pyqtSignal()                                    # double click on the numbers: to edit them

    def __init__(self, parent=None):
        super().__init__(parent)
        self.table: tables.Table | None = None
        self.views: list[GridView] = []
        self.plot: Plot | None = None
        self._body: QWidget | None = None
        QVBoxLayout(self).setContentsMargins(0, 0, 0, 0)

    def show_table(self, t: tables.Table | None) -> None:
        if self._body is not None:
            self.layout().removeWidget(self._body)
            self._body.deleteLater()
        self.table, self.views, self.plot, self._body = t, [], None, None
        if t is None:
            return
        if t.matrices:
            self._body, self.views = _matrix_tabs(t, self)
        else:
            self._body = QWidget()
            lay = QHBoxLayout(self._body)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(10)
            self.views, self.plot = [_curve_view(t, self)], Plot(t.plot)
            self.plot.setMinimumSize(160, 120)
            lay.addWidget(self.views[0], 2)
            lay.addWidget(self.plot, 3)
            _draw(self.plot, t, self.views[0].grid)
            self.views[0].selectionModel().currentChanged.connect(lambda i, _: self.plot.show_row(i.row()))
        for v in self.views:
            v.grid.beginResetModel()
            v.grid.read_only = True
            v.grid.endResetModel()
            v.doubleClicked.connect(lambda _i: self.opened.emit())
        self.layout().addWidget(self._body)


class TableDialog(QDialog):
    """Edits a :class:`~dssdraw.project.tables.Table`; ``accepted_edits`` carries what OK writes."""

    accepted_edits = pyqtSignal(list)

    def __init__(self, table: tables.Table, parent=None):
        super().__init__(parent)
        self.table = table
        theme.plain(self)
        self.setWindowTitle(self.tr("Edit values: %s.%s") % (table.cls, table.name))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setModal(True)
        self.interval: str | None = table.interval
        self.plot: Plot | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        note = "\n".join(self._note(*n) for n in table.notes)
        self.note = QLabel(note, wordWrap=True, visible=bool(note))
        lay.addWidget(self.note)
        self.views = self._matrices(lay) if table.matrices else self._curve(lay)

        bar = QHBoxLayout()
        self.paste_button = self._button(bar, self.tr("Paste from Excel"), lambda: (self.view.paste(), self.view.setFocus()))
        if not table.matrices:
            self.import_button = self._button(bar, self.tr("Import CSV..."), self.import_file)
            self.add_button = self._button(bar, self.tr("Add row"), lambda: self.view.insert_row())
            self.delete_button = self._button(bar, self.tr("Delete row"), lambda: self.view.delete_rows())
        bar.addStretch(1)
        self.summary = QLabel()
        bar.addWidget(self.summary)
        lay.addLayout(bar)
        self.status = QLabel(wordWrap=True)
        self.status.setMinimumHeight(self.status.sizeHint().height())
        lay.addWidget(self.status)
        kinds = QDialogButtonBox.StandardButton
        self.buttons = QDialogButtonBox(kinds.Ok | kinds.Cancel | kinds.Help)
        self.buttons.accepted.connect(self.save)
        self.buttons.rejected.connect(self.reject)
        self.buttons.helpRequested.connect(lambda: help.show_topic("values", self))
        for b in self.buttons.buttons():
            b.setAutoDefault(False)                       # Enter belongs to the grid
        self.preview = QLabel(enabled=False)
        self.preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        foot = QHBoxLayout()
        foot.addWidget(self.preview, 1)
        foot.addWidget(self.buttons)
        lay.addLayout(foot)
        for v in self.views:
            v.message.connect(self.say)
            v.grid.edited.connect(self._edited)
        self._edited()
        self.view.go(0, 0)
        self.view.setFocus()

    # -------------------------------------------------------- building
    def _button(self, bar: QHBoxLayout, text: str, action) -> QPushButton:
        b = QPushButton(text, autoDefault=False)
        b.clicked.connect(lambda _on: action())
        bar.addWidget(b)
        return b

    def _note(self, what: str, about: str) -> str:
        return {
            "file": self.tr("The values come from the file %s. OK writes them in the script and leaves the file as it is."),
            "expression": self.tr("The script has an expression in %s. OK replaces it with these numbers."),
            "changed later": self.tr("These are the values of %s in the script, which changes them afterwards "
                                     "(for example with action=normalize or Kron)."),
            "reduced": self.tr("%s cannot be edited here: its size in the script is not the one OpenDSS uses."),
        }[what] % about

    def _curve(self, lay: QVBoxLayout) -> list[GridView]:
        t = self.table
        top = QHBoxLayout()
        if t.interval is not None:
            top.addWidget(QLabel(self.tr("Interval (h):")))
            self.interval_edit = QLineEdit(t.interval)
            self.interval_edit.setMaximumWidth(80)
            self.interval_edit.setToolTip(self.tr("Hours between two rows. 0: each row has its own hour"))
            self.interval_edit.editingFinished.connect(self._interval_typed)
            top.addWidget(self.interval_edit)
        for k, c in enumerate(t.columns):
            if c.optional and not c.values:
                self.extra = QCheckBox(self.tr("Add %s") % c.prop)
                self.extra.toggled.connect(lambda on, k=k: self.view.setColumnHidden(k, not on))
                top.addWidget(self.extra)
        top.addStretch(1)
        lay.addLayout(top)
        view = _curve_view(t, self)
        view.setMinimumWidth(80 * min(len(t.columns), 3) + 40)
        self.plot = Plot(t.plot)
        view.take_hours = self._paste_hours if t.interval is not None else None
        view.selectionModel().currentChanged.connect(lambda i, _: self.plot.show_row(i.row()))
        mid = QHBoxLayout()
        mid.setSpacing(10)
        mid.addWidget(view, 2)
        mid.addWidget(self.plot, 4)
        lay.addLayout(mid, 1)
        self.resize(720, 480)
        return [view]

    def _matrices(self, lay: QVBoxLayout) -> list[GridView]:
        self.tabs, views = _matrix_tabs(self.table, self)
        self.tabs.currentChanged.connect(lambda _k: self._preview())
        lay.addWidget(self.tabs, 1)
        lay.addWidget(QLabel(self.tr("The matrices are symmetric: the blue-grey cells repeat the others."), enabled=False))
        self.resize(480, 300)
        return views

    # ----------------------------------------------------------- state
    @property
    def view(self) -> GridView:
        return self.tabs.currentWidget() if self.table.matrices else self.views[0]

    def say(self, text: str, error: bool = False) -> None:
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {theme.ERROR}" if error else "")

    def _used(self) -> list[int]:
        """Columns with data to write: not the hours of a fixed interval nor an unused optional one."""
        g = self.views[0].grid
        return [k for k, c in enumerate(self.table.columns)
                if not g.computed(k) and (not c.optional or c.values or any(g.columns[k]))]

    def _preview(self) -> None:
        """How OpenDSS will read it: the start of the list, or the matrix of this tab."""
        g = self.view.grid
        if self.table.matrices:
            c = self.table.matrices[self.tabs.currentIndex()].column
            text = tables.triangle(g.columns)
        else:
            c = next(c for c in self.table.columns if not c.hours)
            values = g.columns[self.table.columns.index(c)]
            text = " ".join(values[:8]) + (" ..." if len(values) > 8 else "")
        self.preview.setText(self.tr("In the script:") + f"  {c.prop}=({text})" if g.rows else "")
        self.preview.setToolTip(self.preview.text())

    def _edited(self) -> None:
        self.say("")
        self._preview()
        if self.plot is None:
            return
        t, g = self.table, self.views[0].grid
        if t.interval is not None:
            self.interval = tables.fmt(g.step)
            if not self.interval_edit.hasFocus() or tables.number(self.interval_edit.text()) is None:
                self.interval_edit.setText(self.interval)
        if any(c.optional and not c.values and any(g.columns[k]) for k, c in enumerate(t.columns)):
            self.extra.setChecked(True)                               # never data in a hidden column
        num = _draw(self.plot, t, g)
        y = num[1][np.isfinite(num[1])]
        text = self.tr("%d point(s)") % g.rows
        if len(y):
            text += "   " + self.tr("max %s   mean %s") % (f"{y.max():.4g}", f"{y.mean():.4g}")
        self.summary.setText(text)

    def _interval_typed(self) -> None:
        g, text = self.views[0].grid, tables.number(self.interval_edit.text())
        if text is None or float(text) < 0:
            self.interval_edit.setText(tables.fmt(g.step))
            self.say(self.tr("The interval must be a number of hours (0: each row has its own hour)"), error=True)
            return
        step = float(text)
        if step == g.step:
            return
        columns = [list(c) for c in g.columns]
        if step == 0 and not any(columns[0]):                       # start from the hours it had
            columns[0] = [tables.fmt((k + 1) * g.step) for k in range(g.rows)]
        g.replace(columns, step)

    # --------------------------------------------------------- actions
    def import_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, self.tr("Import values"), settings.store().value("last_dir", ""),
                                              self.tr("Values (*.csv *.txt *.dat);;All files (*)"))
        if path:
            self.load_file(path)

    def load_file(self, path: str) -> None:
        g, name = self.views[0].grid, Path(path).name
        try:
            rows = tables.parse_rows(tables.decode(Path(path).read_bytes()))
        except OSError as e:
            self.say(str(e), error=True)
            return
        except ValueError as e:
            self.say(self.tr("%s, line %d: '%s' is not a number") % (name, e.args[0], e.args[1]), error=True)
            return
        try:
            columns, interval = tables.arrange(self.table, rows)
        except ValueError as e:
            found, wanted = e.args
            self.say(self.tr("%s has no values") % name if found == 0 else
                     self.tr("%s: the lines do not have the same number of columns") % name if found < 0 else
                     self.tr("%s has %d columns, and this table takes up to %d") % (name, found, wanted), error=True)
            return
        g.replace(columns, float(interval) if interval is not None else 0.0)
        self.view.go(0, 0)
        self.say(self.tr("%d row(s) read from %s") % (len(rows), name))

    def _paste_hours(self, rows: list[list[str]]) -> bool:
        """Pasted at the top with its hours: a whole curve, as if it came from a file."""
        try:
            columns, interval = tables.arrange(self.table, rows)
        except ValueError:
            return False
        self.views[0].grid.replace(columns, float(interval))
        self.view.go(0, 1)
        self.say(self.tr("%d row(s) pasted, with their hours") % len(rows))
        return True

    def _missing(self) -> tuple[int, int] | None:
        g = self.views[0].grid
        return next(((r, k) for k in self._used() for r, v in enumerate(g.columns[k]) if not v), None)

    def edits(self) -> list:
        if self.table.matrices:
            return tables.matrix_edits(self.table, [v.grid.columns for v in self.views])
        return tables.curve_edits(self.table, self.views[0].grid.columns, self.interval)

    def save(self) -> None:
        """OK: check, and hand the edits over.  The dialog closes when the engine takes them."""
        if self.table.matrices:
            for k, v in enumerate(self.views):
                if any(not x for c in v.grid.columns for x in c):
                    self.tabs.setCurrentIndex(k)
                    self.say(self.tr("Fill in every cell of the matrix"), error=True)
                    return
        else:
            at = self._missing()
            if at is not None:
                self.view.go(*at)
                self.view.setFocus()
                self.say(self.tr("Row %d has no %s. Fill it in, or delete the row") %
                         (at[0] + 1, self.table.columns[at[1]].prop), error=True)
                return
            if not self.views[0].grid.rows and self.table.rows:
                self.say(self.tr("A curve needs at least one row"), error=True)
                return
        edits = self.edits()
        if not edits:
            self.accept()
            return
        self.set_busy(True)
        self.accepted_edits.emit(edits)

    def set_busy(self, on: bool) -> None:
        for w in (*self.views, self.buttons):
            w.setEnabled(not on)
        self.say(self.tr("OpenDSS is reading the new values...") if on else "")

    def finish(self, ok: bool, why: str = "") -> None:
        """The answer of the engine: refused edits stay on the screen to be corrected."""
        if ok:
            self.accept()
            return
        self.set_busy(False)
        self.say(self.tr("OpenDSS did not take the values, nothing was changed. %s") % why, error=True)

    def reject(self) -> None:
        if not self.buttons.isEnabled():
            return                                                  # the engine is answering
        if self.edits() and QMessageBox.question(self, self.tr("Edit values"), self.tr("Discard the changes?")) != \
                QMessageBox.StandardButton.Yes:
            return
        super().reject()
