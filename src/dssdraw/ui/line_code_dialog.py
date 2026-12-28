"""Tools > Line code from cables: what the LCC window of ATPDraw is for a line, with the cables of the circuit.

Each row of the table is a cable: which one, on which phase, and where.  At its side is the drawing, and below it the
matrices that OpenDSS makes of them, again at every change.  OK puts in the circuit, in one step of Undo, the cables
that it does not have, the LineGeometry and the LineCode.  One arrangement at a time; a CSV file takes it elsewhere.
"""

from __future__ import annotations

from itertools import pairwise
from math import inf
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QLineF, QPointF, QRect, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen
from PyQt6.QtWidgets import (QAbstractItemDelegate, QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog,
                             QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
                             QStyledItemDelegate, QStyleOptionViewItem, QToolButton, QVBoxLayout, QWidget)

from ..project import arrangement as arr
from ..project import cables, tables
from ..project.arrangement import LETTERS, Arrangement, Conductor
from ..schema.model import ClassInfo
from . import icons, settings, table_dialog, theme
from .cables_dialog import FILE
from .dialog import Dialog
from .line_engine import LineEngine
from .search_box import ARROW, SearchBox
from .table_dialog import Copying, Grid, GridView, ticks

CABLE, PHASE, X, Y = range(4)
_FOLDER = "arrangements/folder"                          # of the files, the last time
_RHO = "100"
_ENTER = QAbstractItemDelegate.EndEditHint.SubmitModelCache


def _color(phase: str) -> str:
    return theme.PHASES[LETTERS.index(phase) + 1] if phase else theme.DISABLED


# ---------------------------------------------------------------- the table
class CableGrid(Grid):
    """A row for each cable: the four columns that take values, and three that tell how the cable is."""

    def __init__(self, parent=None):
        super().__init__([], [[], [], [], []], grows=True, parent=parent)
        self.titles = [self.tr("Cable"), self.tr("Phase"), "X [m]", "Y [m]", "R [ohm/km]", self.tr("Diam. [mm]"), "Amps"]
        self.wires: dict[str, arr.Wire] = {}

    def set_wires(self, wires: dict[str, arr.Wire]) -> None:
        self.wires = wires
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(self.rows - 1, self.columnCount() - 1))

    def computed(self, c: int) -> bool:
        return c > Y

    def text(self, r: int, c: int) -> str:
        if not self.computed(c) or r >= self.rows:
            return super().text(r, c) if c <= Y else ""
        w = self.wires.get(self.columns[CABLE][r].lower())
        value = 0.0 if w is None else (w.ohm_km, 2000 * w.radius, w.amps[0])[c - Y - 1]
        return f"{value:.4g}" if value else ""

    def take(self, c: int, text: str) -> str | None:
        if c == CABLE:
            return cables.typed(text)
        if c == PHASE:
            return text.upper() if text.upper() in ("", *LETTERS) else None
        return super().take(c, text)

    def new_row(self) -> list[str]:
        return ["", next((p for p in "ABC" if p not in self.columns[PHASE]), "N"), "", ""]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        r, c = index.row(), index.column()
        if role == Qt.ItemDataRole.TextAlignmentRole and c <= PHASE:
            return Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignLeft if c == CABLE else Qt.AlignmentFlag.AlignHCenter)
        if role == Qt.ItemDataRole.ForegroundRole and r < self.rows:
            if c == PHASE:
                return theme.brush(_color(self.columns[PHASE][r]))
            if c == CABLE and self.columns[CABLE][r].lower() not in self.wires:
                return theme.brush(theme.ERROR)
        return super().data(index, role)


class _Lists(QStyledItemDelegate):
    """The cells of the cable and of the phase, where one searches in a list."""

    def __init__(self, view: "CableView"):
        super().__init__(view)
        self.view, self.box, self.arrow = view, None, QIcon("theme:down.svg")

    def paint(self, painter, option, index) -> None:
        text = QStyleOptionViewItem(option)
        self.initStyleOption(text, index)
        painter.fillRect(option.rect, theme.brush(theme.HOT) if self.view.selectionModel().isSelected(index) else text.palette.base())
        text.rect = option.rect.adjusted(0, 0, -ARROW, 0)
        super().paint(painter, text, index)
        self.arrow.paint(painter, QRect(option.rect.right() - ARROW + 3, option.rect.center().y() - 4, 9, 9))

    def createEditor(self, parent, option, index):
        box = self.box = SearchBox(parent)
        box.addItems(self.view.names if index.column() == CABLE else list(LETTERS))
        box.chosen.connect(lambda _name: (self.commitData.emit(box), self.closeEditor.emit(box, _ENTER)))
        return box

    def setEditorData(self, editor, index) -> None:
        editor.set_text(index.data())
        editor.lineEdit().selectAll()                        # what is typed goes in its place

    def setModelData(self, editor, model, index) -> None:
        self.view.choose(index, editor.currentText())


class CableView(GridView):
    """The keys of the other tables, and the lists of the cables and of the phases.  ``places``: only which phase is
    where, without the cables."""

    def __init__(self, grid: CableGrid, parent=None, places: bool = False):
        super().__init__(grid, parent)
        self.first = PHASE if places else CABLE
        self.names: list[str] = []                           # the cables to choose from
        self._many = False                                   # rows that the last choice changed
        self.lists = _Lists(self)
        for c in (CABLE, PHASE):
            self.setItemDelegateForColumn(c, self.lists)
        h = self.horizontalHeader()
        for c, width in enumerate((0, 46, 0, 0, 0, 0, 0) if places else (0, 46, 58, 58, 72, 72, 48)):
            self.setColumnHidden(c, places and c not in (PHASE, X, Y))
            if width:
                h.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
                h.resizeSection(c, width)
        self.setMinimumWidth(200 if places else 560)

    def go(self, r: int, c: int) -> None:
        super().go(r, max(c, self.first))

    def words(self, p: arr.Problem) -> str:
        """What is wrong with the rows, or with the name that they are going to have."""
        text = {
            "no cable": self.tr("choose the cable"),
            "cable": self.tr("there is no cable %s, neither in the circuit nor in the file"),
            "useless": self.tr("%s has no resistance or no diameter"),
            "no phase": self.tr("choose the phase: A, B or C, or N for a neutral or a shield wire"),
            "phase twice": self.tr("the same phase as in row %s"),
            "no place": self.tr("fill in %s"),
            "ground": self.tr("Y, the height, has to be above zero"),
            "same place": self.tr("in the same place as row %s"),
            "nothing": self.tr("Fill in X, from the middle of the pole, and Y, from the ground, in metres. A row without "
                               "them does not count") if self.first == PHASE else
                       self.tr("Choose a cable for each row: its phase, X from the pole and Y from the ground, in metres"),
            "no phases": self.tr("There are only neutrals: a line has one phase at least"),
            "neutrals": self.tr("Not reduced, there can be only one neutral"),
            "no name": self.tr("Give it a name"),
            "name": self.tr("OpenDSS does not take %s as a name: no . , = ( ) or quotes"),
            "name twice": self.tr("There is another one with the name %s"),
            "name still there": self.tr("The circuit still has another one with the name %s. Give it this name after OK"),
            "other phases": self.tr("The circuit has one with this name and %s conductor(s): choose another name"),
            "other unit": self.tr("The circuit has a LineCode with this name in another unit (%s), and the lengths of its "
                                  "lines are in it: choose another name"),
        }[p.what]
        text = text % p.about if "%s" in text else text
        return self.tr("Row %d: %s") % (p.row + 1, text) if p.row >= 0 else text

    def choose(self, index, text: str) -> None:
        """What was chosen goes to every row that is selected in the column."""
        g, c = self.grid, index.column()
        new = g.take(c, text.strip())
        if new is None:
            self.message.emit(self.tr("'%s' is not a phase: A, B or C, or N for a neutral or a shield wire") % text)
            return
        rows = sorted({i.row() for i in self.selectedIndexes() if i.column() == c and i.row() < g.rows} | {index.row()})
        self._many = len(rows) > 1
        if any(g.text(r, c) != new for r in rows):
            g.fill(rows, c, new)

    def closeEditor(self, editor, hint) -> None:
        stay, self._many = self._many and hint == _ENTER, False
        super().closeEditor(editor, QAbstractItemDelegate.EndEditHint.NoHint if stay else hint)

    def moveCursor(self, action, modifiers):
        """Tab goes from Y to the cable of the next row: the other columns only tell."""
        i, a = super().moveCursor(action, modifiers), self.CursorAction
        if action in (a.MoveNext, a.MovePrevious) and self.grid.computed(i.column()):
            down = action == a.MoveNext
            i = self.grid.index(min(i.row() + down, self.grid.rowCount() - 1), self.first if down else Y)
        return i

    def open_list(self, index) -> None:
        self.edit(index)
        if self.state() == QAbstractItemView.State.EditingState:
            self.lists.box.showPopup()

    def mousePressEvent(self, event) -> None:
        pos = event.position().toPoint()
        i = self.indexAt(pos)
        if event.button() != Qt.MouseButton.LeftButton or not i.isValid() or i.column() > PHASE or \
                pos.x() <= self.visualRect(i).right() - ARROW:
            super().mousePressEvent(event)
            return
        f, s = self.selectionModel().SelectionFlag, self.selectionModel()       # the arrow: the rows stay selected
        s.setCurrentIndex(i, f.NoUpdate if s.isSelected(i) else f.ClearAndSelect)
        self.open_list(i)

    def mouseDoubleClickEvent(self, event) -> None:
        i = self.indexAt(event.position().toPoint())
        if i.isValid() and i.column() <= PHASE and event.button() == Qt.MouseButton.LeftButton:
            self.open_list(i)
        else:
            super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:
        down = event.key() == Qt.Key.Key_Down and event.modifiers() & Qt.KeyboardModifier.AltModifier
        if (down or event.key() == Qt.Key.Key_F4) and self.currentIndex().isValid() and self.currentIndex().column() <= PHASE:
            self.open_list(self.currentIndex())
        else:
            super().keyPressEvent(event)

    def paste(self) -> None:
        """Cells of a spreadsheet, in the order of the columns."""
        g, (r, c) = self.grid, self._current()
        if self.selectedIndexes():                           # the corner of the selection, like Excel
            r, c = min(i.row() for i in self.selectedIndexes()), min(i.column() for i in self.selectedIndexes())
        lines = [ln.split("\t") for ln in table_dialog.clipboard().text().splitlines() if ln.strip()]
        cells = [[g.take(c + j, v.strip()) if c + j <= Y else "" for j, v in enumerate(ln)] for ln in lines]
        wrong = next(((k, ln[row.index(None)]) for k, (row, ln) in enumerate(zip(cells, lines), 1) if None in row), None)
        if wrong is not None:
            self.message.emit(self.tr("Nothing pasted: '%s' does not go in its column (line %d)") % (wrong[1], wrong[0]))
        elif cells:
            left = g.put(r, c, cells)
            self.go(r, c)
            self.message.emit(self.tr("%d row(s) pasted") % len(cells) +
                              (self.tr("; %d column(s) did not fit") % left if left else ""))

    def add_row(self) -> None:
        self.insert_row()
        self.go(self.currentIndex().row(), self.first)

    def copy_row(self) -> None:
        """Another one like the current row, below it, on the next phase that is free."""
        g, (r, _c) = self.grid, self._current()
        if r >= g.rows:
            self.add_row()
            return
        new = [col[r] for col in g.columns]
        new[PHASE] = g.new_row()[PHASE]
        g.replace([col[:r + 1] + [v] + col[r + 1:] for col, v in zip(g.columns, new)])
        self.go(r + 1, X)
        self.setFocus()

    def move_row(self, by: int) -> None:
        g, (r, c) = self.grid, self._current()
        if 0 <= r < g.rows and 0 <= r + by < g.rows:
            order = list(range(g.rows))
            order[r], order[r + by] = order[r + by], order[r]
            g.replace([[col[k] for k in order] for col in g.columns])
            self.go(r + by, c)
        self.setFocus()


# -------------------------------------------------------------- the drawing
class Drawing(QWidget):
    """The cables over the ground, as one sees them along the line, each one in the colour of its phase.  The wheel
    zooms, dragging moves the view, and a click on a cable goes to its row."""

    picked = pyqtSignal(int)                                 # the row of a cable

    def __init__(self, empty: str, parent=None):
        """``empty``: what it says without cables."""
        super().__init__(parent)
        self.empty, self.pointer = empty, QLabel()           # (where the pointer is)
        self.setMouseTracking(True)
        self.setMinimumSize(230, 240)
        self.cables: list[tuple[int, str, float, float]] = []    # row, phase, X, Y
        self.row = -1                                        # the one that stands out
        self.scale, self.middle = 0.0, QPointF()             # pixels in a metre, and the metres in the middle; 0: all of it
        self._drag: tuple[QPointF, QPointF, int] | None = None   # where the button went down, the middle, the row there

    def show_cables(self, found: list[tuple[int, str, float, float]], row: int) -> None:
        self.cables, self.row = found, row
        self.update()

    def with_buttons(self) -> QVBoxLayout:
        """The drawing, and below it what zooms and where the pointer is."""
        below = QHBoxLayout()
        for icon, tip, action in (("zoom_in", self.tr("Zoom in"), lambda: self.zoom(1.25)),
                                  ("zoom_out", self.tr("Zoom out"), lambda: self.zoom(1 / 1.25)),
                                  ("fit", self.tr("All the cables and the ground"), self.fit)):
            b = QToolButton(icon=icons.icon(icon), toolTip=tip)
            b.clicked.connect(lambda _on, action=action: action())
            below.addWidget(b)
        below.addStretch(1)
        below.addWidget(self.pointer)
        lay = QVBoxLayout()
        lay.addWidget(self, 1)
        lay.addLayout(below)
        return lay

    # ---------------------------------------------------------- the view
    def _view(self) -> tuple[float, QPointF]:
        if self.scale:
            return self.scale, self.middle
        xs, ys = [c[2] for c in self.cables] or [0.0], [c[3] for c in self.cables] + [0.0, 1.0]
        left, right, low, high = min(xs) - 0.8, max(xs) + 0.8, min(ys), max(ys)
        room = 0.1 * (high - low) + 0.2                      # above the cables and for the ground
        scale = min(self.width() / (right - left), self.height() / (high - low + 2 * room))
        return scale, QPointF((left + right) / 2, (low + high) / 2)

    def _pixel(self, x: float, y: float) -> QPointF:
        s, m = self._view()
        return QPointF(self.width() / 2 + (x - m.x()) * s, self.height() / 2 - (y - m.y()) * s)

    def _metres(self, at: QPointF) -> QPointF:
        s, m = self._view()
        return QPointF(m.x() + (at.x() - self.width() / 2) / s, m.y() - (at.y() - self.height() / 2) / s)

    def fit(self) -> None:
        self.scale = 0.0
        self.update()

    def zoom(self, by: float, at: QPointF | None = None) -> None:
        """What is at this point of the window stays there."""
        at = QPointF(self.width() / 2, self.height() / 2) if at is None else at
        here, (s, _m) = self._metres(at), self._view()
        s = min(max(s * by, 2.0), 20000.0)
        self.middle = QPointF(here.x() - (at.x() - self.width() / 2) / s, here.y() + (at.y() - self.height() / 2) / s)
        self.scale = s
        self.update()

    def _at(self, pos: QPointF) -> int:
        """The row of the cable that is there, or -1."""
        near = [(QLineF(self._pixel(x, y), pos).length(), row) for row, _p, x, y in self.cables]
        return min((n for n in near if n[0] <= 9), default=(0, -1))[1]

    # --------------------------------------------------------- the mouse
    def wheelEvent(self, event) -> None:
        self.zoom(1.25 ** (event.angleDelta().y() / 120), event.position())

    def mousePressEvent(self, event) -> None:
        self._drag = event.position(), self._view()[1], self._at(event.position())

    def mouseMoveEvent(self, event) -> None:
        if self._drag is not None and event.buttons():
            start, middle, _row = self._drag
            by = event.position() - start
            if self.cursor().shape() == Qt.CursorShape.ClosedHandCursor or by.manhattanLength() >= QApplication.startDragDistance():
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                self.scale = s = self._view()[0]
                self.middle = QPointF(middle.x() - by.x() / s, middle.y() + by.y() / s)
                self.update()
        else:
            self.setCursor(Qt.CursorShape.PointingHandCursor if self._at(event.position()) >= 0 else Qt.CursorShape.ArrowCursor)
        here = self._metres(event.position())
        self.pointer.setText(f"X {here.x():.2f}   Y {here.y():.2f} m")

    def mouseReleaseEvent(self, event) -> None:
        moved, drag, self._drag = self.cursor().shape() == Qt.CursorShape.ClosedHandCursor, self._drag, None
        self.setCursor(Qt.CursorShape.ArrowCursor)
        if not moved and drag is not None and drag[2] >= 0:
            self.picked.emit(drag[2])

    def leaveEvent(self, _event) -> None:
        self.pointer.clear()

    # ------------------------------------------------------------ painting
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor("#ffffff"))
        low, high = self._metres(QPointF(0, h)), self._metres(QPointF(w, 0))
        ground = self._pixel(0, 0).y()
        if ground < h:
            p.fillRect(QRectF(0, max(ground, 0), w, h), QColor(theme.FACE))
        for vertical, a, b, n in ((True, low.x(), high.x(), max(w // 60, 2)), (False, low.y(), high.y(), max(h // 45, 2))):
            for v in ticks(a, b, n):
                at, text = self._pixel(v, v), f"{0.0 if abs(v) < 1e-9 else v:.4g}"
                p.setPen(QColor("#e3ebf1"))
                p.drawLine(*((QPointF(at.x(), 0), QPointF(at.x(), h)) if vertical else (QPointF(0, at.y()), QPointF(w, at.y()))))
                p.setPen(QColor(theme.DISABLED))
                p.drawText(QPointF(at.x() + 2, h - 4) if vertical else QPointF(3, at.y() - 2), text)
        p.setPen(QPen(QColor("#6b5b3e"), 2))
        p.drawLine(QPointF(0, ground), QPointF(w, ground))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bold = p.font()
        bold.setBold(True)
        p.setFont(bold)
        for row, phase, x, y in sorted(self.cables, key=lambda c: c[0] == self.row):          # the current one over the others
            at, color = self._pixel(x, y), QColor(_color(phase))
            if row == self.row:
                p.setPen(QPen(QColor("#b58a1a"), 1))
                p.setBrush(QColor(theme.HOT))
                p.drawEllipse(at, 9, 9)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawEllipse(at, 5, 5)
            p.setPen(color)
            p.drawText(QRectF(at.x() - 10, at.y() - 24, 20, 14), Qt.AlignmentFlag.AlignCenter, phase or "?")
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setPen(QColor(theme.FIELD))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(0, 0, w - 1, h - 1)
        if not self.cables:
            p.setPen(QColor(theme.DISABLED))
            p.setFont(self.font())
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.empty)


# --------------------------------------------------------------- the window
class LineCodeDialog(Dialog):
    """``known``: what the circuit has (``arrangement.Known``).  ``intents`` is what OK puts in it: nothing, if it is
    all as the circuit has it."""

    def __init__(self, ctl, known: arr.Known, ci: ClassInfo, parent=None):
        super().__init__("line_codes", parent)
        self.setWindowTitle(self.tr("Line code from cables"))
        self.ctl, self.known, self.ci, self.engine = ctl, known, ci, LineEngine(ctl)
        self.finished.connect(lambda _r: self.engine.close())
        self.result_of: tuple | None = None                  # what the matrices on the screen are of
        self.matrices: arr.Matrices | None = None
        self._refused = ""                                   # what OpenDSS said instead of them
        self._from: tuple | None = None                      # the window as it came from the circuit
        self._fits = False                                   # and the LineCode there is what these cables give
        self._opening = ""                                   # the one of the circuit that did not come yet
        self._submitting = False                             # OK waits for the matrices

        self.name = SearchBox(free=True)
        self.name.addItems([g[0] for g in known.geometries.values() if g[2]])
        self.name.set_text("")
        self.name.setMinimumWidth(200)
        self.name.lineEdit().setPlaceholderText(self.tr("a new one, or one of the circuit"))
        self.name.setToolTip(self.tr("Name of the LineCode and of its LineGeometry. The list has the ones of the circuit: "
                                     "choose one to change it"))
        self.name.chosen.connect(self.open_arrangement)
        self.name.editTextChanged.connect(lambda _t: self._tell())
        self.name.lineEdit().editingFinished.connect(self._tidy_name)
        self.file = QLabel()
        self.browse = self._button(self.tr("Choose file..."), self.choose_cables)
        self.browse.setToolTip(self.tr("The CSV file with the cables, the same of File > Import cables"))
        top = QHBoxLayout()
        for w, stretch in ((QLabel(self.tr("Name")), 0), (self.name, 2), (QLabel(self.tr("Cables:")), 0), (self.file, 1), (self.browse, 0)):
            top.addWidget(w, stretch)

        self.grid = CableGrid(self)
        self.view = CableView(self.grid, self)
        self.view.message.connect(lambda text: self.status.setText(text))
        self.drawing = Drawing(self.tr("The cables appear here"))
        self.drawing.picked.connect(lambda r: (self.view.go(r, CABLE), self.view.setFocus()))
        rows = QHBoxLayout()
        self.add, self.copy, self.remove, self.up, self.down = (self._button(text, action, rows) for text, action in (
            (self.tr("Add row"), self.view.add_row), (self.tr("Insert copy row"), self.view.copy_row),
            (self.tr("Delete row"), self.view.delete_rows), (self.tr("Up"), lambda: self.view.move_row(-1)),
            (self.tr("Down"), lambda: self.view.move_row(1))))
        self.copy.setToolTip(self.tr("Another cable like this one, on the next phase"))
        rows.addStretch(1)

        self.rho = QLineEdit(_RHO)
        self.rho.setMaximumWidth(56)
        self.rho.setToolTip(self.tr("Resistivity of the soil"))
        self.rho.textChanged.connect(lambda _t: self._changed())
        self.earth = QComboBox()
        self.earth.addItems(arr.EARTH)
        self.earth.setToolTip(self.tr("How the return through the ground is counted. Carson is the one of the books"))
        self.earth.currentIndexChanged.connect(lambda _k: self._changed())
        self.reduce = QCheckBox(self.tr("Reduce the neutral"))
        self.reduce.setChecked(True)
        self.reduce.setToolTip(self.tr("The neutral counts in the calculation, and the LineCode has only the phases. "
                                       "Without this, it is the last conductor: for the lines with A, B, C and N"))
        self.reduce.toggled.connect(lambda _on: self._changed())
        values = QHBoxLayout()
        for w in (QLabel("Rho [ohm*m]"), self.rho, QLabel(self.tr("Earth model")), self.earth, self.reduce):
            values.addWidget(w)
        values.addStretch(1)
        values.addWidget(QLabel(self.tr("Frequency %s Hz") % known.frequency))

        results = QGridLayout()
        results.setVerticalSpacing(2)
        self.tables: list[GridView] = []
        for k, title in enumerate(("R [ohm/km]", "X [ohm/km]", "C [nF/km]")):
            g = Grid([], [], grows=False, square=True, parent=self)
            g.read_only = True
            t = GridView(g)
            t.verticalHeader().hide()
            t.horizontalHeader().setMinimumSectionSize(40)
            t.setFixedHeight(5 * theme.ROW + 2)
            t.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
            Copying(t)
            self.tables.append(t)
            results.addWidget(QLabel(title), 0, k)
            results.addWidget(t, 1, k)
        self.current = QLabel()
        self.current.setToolTip(self.tr("Of the LineCode: the smallest of the cables of the phases"))
        self.status = QLabel(wordWrap=True)
        self.status.setMinimumHeight(2 * self.fontMetrics().lineSpacing())
        self.status.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

        left = QVBoxLayout()
        left.setSpacing(6)
        left.addWidget(self.view, 1)
        for part in (rows, values, results):
            left.addLayout(part)
        left.addWidget(self.current)
        left.addWidget(self.status)
        middle = QHBoxLayout()
        middle.setSpacing(8)
        middle.addLayout(left, 3)
        middle.addLayout(self.drawing.with_buttons(), 2)

        self.load = self._button(self.tr("Import..."), self.import_file)
        self.load.setToolTip(self.tr("Cables and positions from a CSV file: name;cable;phase;x;y"))
        self.save = self._button(self.tr("Export..."), self.export_file)
        self.save.setToolTip(self.tr("Save the table in a CSV file, for other circuits"))
        self.fill(top, middle)
        lay = self.layout()
        lay.setStretch(1, 100)
        lay.removeWidget(self.buttons)
        foot = QHBoxLayout()
        foot.addWidget(self.load)
        foot.addWidget(self.save)
        foot.addWidget(self.buttons, 1)
        lay.addLayout(foot)
        for b in self.buttons.buttons():
            b.setAutoDefault(False)                          # Enter belongs to the table
        for a, b in pairwise((self.load, self.save, *self.buttons.buttons())):
            self.setTabOrder(a, b)                           # as they are on the screen
        self.view.setFocus()                                 # the name can come last: Enter there is OK
        self.resize(900, 500)

        self.grid.edited.connect(self._changed)
        self.view.selectionModel().currentChanged.connect(lambda *_: self._draw())
        self._file_cables: list[cables.Cable] = []
        last = settings.store().value(FILE, "")
        self._use_cables(last if last and Path(last).is_file() else "")
        self.view.go(0, CABLE)
        self._kept = self._state()                           # nothing to lose yet

    def _button(self, text: str, action, bar: QHBoxLayout | None = None) -> QPushButton:
        b = QPushButton(text, autoDefault=False)
        b.clicked.connect(lambda _on: action())
        if bar is not None:
            bar.addWidget(b)
        return b

    # ------------------------------------------------------------- the cables
    def choose_cables(self) -> None:
        store = settings.store()
        path, _ = QFileDialog.getOpenFileName(self, self.tr("File of cables"), store.value(FILE, "") or store.value("last_dir", ""),
                                              self.tr("Cables (*.csv *.txt);;All files (*)"))
        if path:
            self._use_cables(path)

    def _use_cables(self, path: str) -> None:
        """The cables of this file ("": none), besides those of the circuit."""
        if path:
            try:
                found = cables.read(tables.decode(Path(path).read_bytes()), self.ci).cables
            except OSError as e:
                self.say(str(e))
                return
            except ValueError:
                self.say(self.tr("%s has no cables: its first line has to name the columns, and one of them has to be name")
                         % Path(path).name)
                return
            self._file_cables = found
            settings.store().setValue(FILE, str(Path(path)))
        self.file.setText(Path(path).name if path else self.tr("only those of the circuit"))
        self.file.setToolTip(str(Path(path)) if path else "")
        self.grid.set_wires(arr.wires_with(self.known, self._file_cables))
        self.view.names = [w.name for w in self.grid.wires.values()]
        self._changed()

    # -------------------------------------------------------- what is on the screen
    def arrangement(self) -> Arrangement:
        return Arrangement(cables.typed(self.name.currentText()), tuple(Conductor(*c) for c in zip(*self.grid.columns)),
                           self.reduce.isChecked())

    def _rho(self) -> str | None:
        value = tables.number(self.rho.text())
        return value if value is not None and float(value) > 0 else None

    def _state(self) -> tuple:
        return self.arrangement(), self._rho(), self.earth.currentText()

    def _tidy_name(self) -> None:
        """In capitals, as it goes to the circuit."""
        text = cables.typed(self.name.currentText())
        if text != self.name.currentText():
            self.name.set_text(text)

    def _draw(self) -> None:
        at = [(r, p, float(x), float(y)) for r, (_c, p, x, y) in enumerate(zip(*self.grid.columns)) if x and y]
        self.drawing.show_cables(at, self.view.currentIndex().row())

    def _changed(self) -> None:
        """Something that counts for the matrices: calculate them again."""
        self.say("")
        self._draw()
        a, rho, earth = self._state()
        if self._opening:
            return
        self._refused = ""
        ready = rho is not None and arr.check(a, self.grid.wires) is None
        if ready:
            of = self._key()
            self.engine.ask([arr.commands(a, self.grid.wires, self.known.frequency, rho, earth)],
                            lambda got: self._calculated(of, got), newest=True)
        else:
            self._show(None)
        self._tell()
        if self._submitting and not ready:
            self._submit()

    def _key(self) -> tuple:
        """All that the matrices depend on: not the name."""
        a, rho, earth = self._state()
        return a.conductors, a.reduce, rho, earth, tuple(self.grid.wires.get(c.cable.lower()) for c in a.conductors)

    def _calculated(self, of: tuple, got: list) -> None:
        if of != self._key():
            return                                           # it changed meanwhile, and another answer comes
        self._refused = got[0] if isinstance(got[0], str) else ""
        self._show(None if self._refused else got[0])
        self._tell()
        if self._submitting:
            self._submit()

    def _show(self, m: arr.Matrices | None) -> None:
        self.matrices, self.result_of = m, self._key() if m is not None else None
        a = self.arrangement()
        titles = list(a.phases) if m is not None else []
        for t, values in zip(self.tables, m or ([], [], [])):
            t.grid.beginResetModel()
            t.grid.titles, t.grid.columns = titles, [[f"{float(v):.5g}" for v in row] for row in values]
            t.grid.endResetModel()
            t.selectionModel().clear()
        amps = arr.amps(a, self.grid.wires)[0] if m is not None else ""
        self.current.setText("" if m is None else self.tr("Current: %s A") % amps if amps != "0" else
                             self.tr("Current: unknown, because a cable does not say it"))

    # ------------------------------------------------------------- in words
    def _problem(self) -> arr.Problem | str:
        """What is wrong or missing, "" if nothing."""
        a, rho, _earth = self._state()
        found = arr.check(a, self.grid.wires)
        if found is not None:
            return found
        if rho is None:
            return self.tr("Rho has to be a number above zero")
        return self._refused or arr.clash(a, self.known) or ""

    def _tell(self) -> None:
        """The line below the matrices: what is missing, or what OK does to what the circuit has."""
        p, name, untouched = self._problem(), cables.typed(self.name.currentText()), self._from == self._state()
        code, geometry = name.lower() in self.known.codes, name.lower() in self.known.geometries
        if not self.grid.wires:
            text = self.tr("There are no cables to choose from. Choose file... opens a CSV file that has them, the same of "
                           "File > Import cables")
        elif p:
            text = p if isinstance(p, str) else self.view.words(p)
        elif untouched and self._fits or not code and not geometry:
            text = ""
        elif untouched and not code:
            text = self.tr("The circuit has the LineGeometry %s, and no LineCode from it yet") % name
        else:
            text = (self.tr("The circuit has the LineGeometry %s.") if not code else
                    self.tr("The LineCode %s of the circuit is not what these cables give.") if untouched else
                    self.tr("%s is in the circuit.")) % name
            text += " " + self.tr("OK replaces it, and the lines that have it change")
        self.status.setText(text)

    # ---------------------------------------------------------------- opening
    def open_arrangement(self, name: str) -> None:
        """One of the circuit, to change it or to begin another one from it."""
        self._opening = name
        self.ctl.request_arrangement(name, lambda got: sip.isdeleted(self) or self._opening != name or self._opened(got))

    def _opened(self, got: arr.Opened | None) -> None:
        if got is None:
            self._opening = ""
            self._changed()
            return
        a, name = got.arrangement, self._opening
        self._put(a)
        cases = []
        if got.matrices is not None:
            self.rho.setText(got.rho)
            if arr.check(a, self.grid.wires) is None:
                cases = [arr.commands(a, self.grid.wires, got.frequency, self._rho() or _RHO, e) for e in arr.EARTH]
        self.engine.ask(cases, lambda found: self._opening == name and self._recognise(got, found))

    def _recognise(self, got: arr.Opened, found: list) -> None:
        """The earth model is not in the LineCode: it is the one that gives its matrices."""
        self._opening = ""
        far = [inf if isinstance(m, str) else arr.apart(m, got.matrices) for m in found]
        same = min(far, default=inf) < arr.SAME
        if same:
            self.earth.setCurrentIndex(far.index(min(far)))
        self._from = self._kept = self._state()
        self._fits = same and float(got.frequency) == float(self.known.frequency)
        self._changed()

    def _put(self, a: Arrangement) -> None:
        """Fill in the window; Ctrl+Z in the table brings back what it had."""
        self._from = None
        self.name.set_text(a.name)
        self.reduce.setChecked(a.reduce)
        self.grid.replace([list(col) for col in zip(*((c.cable, c.phase, c.x, c.y) for c in a.conductors))] or [[], [], [], []])
        self.view.go(0, CABLE)
        self.drawing.fit()

    # ------------------------------------------------------------- the file
    def import_file(self) -> None:
        store = settings.store()
        path, _ = QFileDialog.getOpenFileName(self, self.tr("Import an arrangement"),
                                              store.value(_FOLDER, "") or store.value("last_dir", ""),
                                              self.tr("Arrangements (*.csv *.txt);;All files (*)"))
        if path:
            self.load_file(path)

    def load_file(self, path: str) -> None:
        name = Path(path).name
        try:
            a = arr.read(tables.decode(Path(path).read_bytes()))
        except OSError as e:
            self.say(str(e))
            return
        except ValueError as e:
            what, about, line = e.args
            text = {
                "columns": self.tr("the first line has to name the columns name;cable;phase;x;y, and these are missing: %s"),
                "phase": self.tr("'%s' is not a phase: A, B or C, or N for a neutral or a shield wire"),
                "number": self.tr("'%s' is not a number"),
                "two": self.tr("there are two arrangements, %s. Each one has a file of its own"),
                "empty": self.tr("it has no cables"),
            }[what]
            self.say(self.tr("%s, line %d: %s") % (name, line, text % about if "%s" in text else text))
            return
        settings.store().setValue(_FOLDER, str(Path(path).parent))
        self._put(a)
        self._kept = self._state()

    def export_file(self) -> None:
        a = self.arrangement()
        if not a.conductors:
            self.say(self.tr("The table is empty"))
            return
        store, name = settings.store(), "".join("-" if ch in '\\/:*?"<>|' else ch for ch in a.name) or "arrangement"
        path, _ = QFileDialog.getSaveFileName(self, self.tr("Export the arrangement"),
                                              str(Path(store.value(_FOLDER, "") or store.value("last_dir", "")) / f"{name}.csv"),
                                              self.tr("Arrangements (*.csv)"))
        if not path:
            return
        path = Path(path) if Path(path).suffix else Path(path + ".csv")
        try:
            path.write_bytes(arr.write(a))
        except OSError as e:
            self.say(str(e))
            return
        store.setValue(_FOLDER, str(path.parent))
        self._kept = self._state()
        self.status.setText(self.tr("Saved in %s") % path)

    # --------------------------------------------------------------- OK, Cancel
    def wrong(self) -> str:
        p = self._problem()
        if isinstance(p, str):
            return p
        if p.row >= 0 or p.column >= 0:
            self.view.go(max(p.row, 0), max(p.column, 0))
            self.view.setFocus()
        else:
            self.name.setFocus()
        return self.view.words(p)

    def _submit(self) -> None:
        self._submitting = False
        self.setEnabled(True)
        self._tidy_name()
        if self._opening or not self._problem() and self.result_of != self._key():
            self._submitting = True                          # what OpenDSS has to say is on its way
            self.setEnabled(False)
            return
        error = self.wrong()
        if error:
            self.status.clear()
            self.say(error)
        else:
            self.submitted.emit()

    def intents(self) -> list:
        a, rho, _earth = self._state()
        if self._fits and self._from == self._state():
            return []
        return arr.intents(a, self.grid.wires, self.matrices, self.known.frequency, rho, self.known,
                           geometry=self._from is None or self._from[0] != a)

    def reject(self) -> None:
        if not self.isEnabled() and not self._submitting:
            return                                           # OpenDSS is reading what OK sent
        if self._state() != self._kept and QMessageBox.question(self, self.windowTitle(), self.tr("Discard the changes?")) != \
                QMessageBox.StandardButton.Yes:
            return
        super().reject()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange and self.isEnabled():
            self.view.setFocus()
