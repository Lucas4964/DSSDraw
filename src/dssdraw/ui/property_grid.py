"""The grids of the component window, as in ATPDraw: the blue-grey cells tell, the white ones take
a value, and the gold one is where the keyboard is.

The editor of a cell depends on the kind of its property: a line of text, the words OpenDSS knows
for it, or the names of the objects it may refer to, which are searched as one types.
"""

from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import (QAbstractItemDelegate, QAbstractItemView, QComboBox, QHeaderView, QLineEdit, QStyle,
                             QStyledItemDelegate, QStyleOptionViewItem, QTableWidget, QTableWidgetItem, QWidget)

from ..schema import model as sm
from . import theme
from .search_box import SearchBox

HINT = Qt.ItemDataRole.UserRole                              # a text for an empty cell, in grey: not a value
_ENTER = QAbstractItemDelegate.EndEditHint.SubmitModelCache


@dataclass(frozen=True)
class Cell:
    """What a white cell edits."""
    info: sm.PropertyInfo
    winding: int | None = None


class _Delegate(QStyledItemDelegate):
    def __init__(self, grid: "PropertyGrid"):
        super().__init__(grid)
        self.grid = grid

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.state &= ~(QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_HasFocus)
        at = index.row(), index.column()
        if at in self.grid.cells and at == (self.grid.currentRow(), self.grid.currentColumn()):
            option.backgroundBrush = theme.brush(theme.CURRENT)
        if not option.text and (hint := index.data(HINT)):
            option.text = hint
            option.features |= QStyleOptionViewItem.ViewItemFeature.HasDisplay
            option.palette.setColor(QPalette.ColorRole.Text, QColor(theme.DISABLED))

    def createEditor(self, parent, option, index):
        cell = self.grid.cells.get((index.row(), index.column()))
        if cell is None:
            return None
        info = cell.info
        if info.kind == sm.K_BOOL:
            w = QComboBox(parent)
            w.addItems([""] * (not index.data()) + ["Yes", "No"])
        elif info.kind == sm.K_ENUM and info.enum:
            w = QComboBox(parent)
            w.setEditable(True)
            w.addItems(info.enum)
        elif info.kind == sm.K_REF:
            w = SearchBox(parent)
            w.chosen.connect(lambda _name: (self.commitData.emit(w), self.closeEditor.emit(w, _ENTER)))
            w.addItem("")
            serve = self.grid.serve.get(info.name.lower())
            for cls in info.ref_classes:
                names = next((v for k, v in self.grid.objects.items() if k.lower() == cls.lower()), [])
                w.addItems(sorted((n for n in names if serve is None or n.lower() in serve), key=str.lower))
        else:
            w = QLineEdit(parent)
        self.grid.editor = w
        return w

    def setEditorData(self, editor, index):
        text = (index.data() or "").strip()
        if not isinstance(editor, QComboBox):
            editor.setText(text)
            return
        if isinstance(editor, SearchBox):
            editor.set_text(text)
            editor.lineEdit().selectAll()                    # what is typed goes in its place
            return
        i = editor.findText(text, Qt.MatchFlag.MatchFixedString)
        if i >= 0 or not editor.isEditable():
            editor.setCurrentIndex(max(i, 0))
        else:
            editor.setEditText(text)

    def setModelData(self, editor, model, index):
        cell = self.grid.cells.get((index.row(), index.column()))
        if cell is not None:
            self.grid.typed.emit(cell, editor.currentText() if isinstance(editor, QComboBox) else editor.text())


class PropertyGrid(QTableWidget):
    """Enter and Tab go to the next white cell down."""

    typed = pyqtSignal(object, str)                          # Cell, text
    moved = pyqtSignal()                                     # another cell is the current one
    widened = pyqtSignal()                                   # or made narrower

    def __init__(self):
        super().__init__(0, 0)
        self.cells: dict[tuple[int, int], Cell] = {}
        self.objects: dict[str, list[str]] = {}              # class -> names, for the lists of the references
        self.serve: dict[str, set[str]] = {}                 # property -> the only ones that serve, all in small letters
        self.editor: QWidget | None = None
        self.setItemDelegate(_Delegate(self))
        t = QAbstractItemView.EditTrigger
        self.setEditTriggers(t.EditKeyPressed | t.AnyKeyPressed)     # and a click, see _clicked
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setTabKeyNavigation(False)
        v, h = self.verticalHeader(), self.horizontalHeader()
        v.setVisible(False)
        v.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        v.setDefaultSectionSize(theme.ROW)
        h.setHighlightSections(False)
        h.setSectionsClickable(False)
        h.setMinimumSectionSize(30)
        h.setFixedHeight(theme.ROW)
        h.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.currentCellChanged.connect(self._moved)
        self.cellClicked.connect(self._clicked)

    def set_columns(self, titles: list[str]) -> None:
        """Start again, without rows."""
        self.cells = {}
        self.clearSpans()
        self.setRowCount(0)
        self.setColumnCount(len(titles))
        self.setHorizontalHeaderLabels(titles)

    def put(self, r: int, c: int, text: str, cell: Cell | None = None, tip: str = "") -> QTableWidgetItem:
        it = QTableWidgetItem(text)
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if cell is not None:
            self.cells[r, c] = cell
            flags |= Qt.ItemFlag.ItemIsEditable
        else:
            it.setBackground(theme.brush(theme.FACE))
        it.setFlags(flags)
        it.setToolTip(tip)
        self.setItem(r, c, it)
        return it

    def rows_height(self, rows: int) -> int:
        """The height of the grid with so many rows in sight."""
        return self.horizontalHeader().height() + rows * theme.ROW + 2 * self.frameWidth()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.widened.emit()

    # ------------------------------------------------------------ moving
    def _moved(self, *_cells) -> None:
        self.viewport().update()
        self.moved.emit()

    def _clicked(self, row: int, col: int) -> None:
        """A click on a value opens it for typing; on the name of the property, it selects the value."""
        if (row, col) in self.cells:
            self.edit(self.model().index(row, col))
        elif (first := self._first(row)) is not None:
            self.setCurrentCell(row, first)

    def _first(self, row: int, col: int = -1) -> int | None:
        cols = [c for r, c in self.cells if r == row]
        return col if col in cols else min(cols, default=None)

    def step(self, by: int, edit: bool = False) -> None:
        r, c = self.currentRow() + by, self.currentColumn()
        while 0 <= r < self.rowCount():
            if (to := self._first(r, c)) is not None:
                self.setCurrentCell(r, to)
                if edit:
                    self.edit(self.currentIndex())
                return
            r += by

    # ------------------------------------------------------------ typing
    def closeEditor(self, editor, hint) -> None:
        h = QAbstractItemDelegate.EndEditHint
        step = {h.SubmitModelCache: 1, h.EditNextItem: 1, h.EditPreviousItem: -1}.get(hint, 0)
        super().closeEditor(editor, h.NoHint if step else hint)
        self.editor = None
        if step:
            self.step(step, edit=hint != h.SubmitModelCache)

    def commit_editor(self, keep: bool = True) -> None:
        """Close the open editor, taking what is typed in it (or not)."""
        w, self.editor = self.editor, None
        if w is not None and self.state() == QAbstractItemView.State.EditingState:
            if keep:
                self.commitData(w)
            super().closeEditor(w, QAbstractItemDelegate.EndEditHint.NoHint)

    def interrupt(self) -> tuple | None:
        """Close the open editor for a moment; what :meth:`resume` needs to go on with it."""
        w, cell = self.editor, self.cells.get((self.currentRow(), self.currentColumn()))
        if w is None or cell is None or self.state() != QAbstractItemView.State.EditingState:
            return None
        line = w.lineEdit() if isinstance(w, QComboBox) else w
        out = (cell, w.currentText() if isinstance(w, QComboBox) else w.text(),
               (line.cursorPosition(), line.selectionStart(), len(line.selectedText())) if line else None)
        self.commit_editor(keep=False)
        return out

    def resume(self, typing: tuple) -> None:
        cell, text, place = typing
        at = next((k for k, c in self.cells.items() if (c.info.name, c.winding) == (cell.info.name, cell.winding)), None)
        if at is None:
            self.typed.emit(cell, text)
            return
        self.setCurrentCell(*at)
        self.edit(self.currentIndex())
        w = self.editor
        if not isinstance(w, QComboBox):
            w.setText(text)
        elif w.isEditable():
            w.setEditText(text)
        else:
            w.setCurrentText(text)
        line = w.lineEdit() if isinstance(w, QComboBox) else w
        if line is not None and place is not None:
            cursor, start, length = place
            line.setCursorPosition(cursor)
            if start >= 0:
                line.setSelection(start, length)
