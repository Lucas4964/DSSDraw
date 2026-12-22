"""The properties window, laid out like the component dialog of ATPDraw: the data on
the left, the connections on the right, OK, Cancel and Help below.

The same two tables serve every class, driven by the schema (no per-class dialogs).
Only the white cells take values, with an editor chosen by the property kind.  A typed
value waits in the window (``pending``) until OK, or until something else needs the
circuit (see ``flush``); then all of them go out in one ``edit_requested``, in the order
they were typed.  Whoever applies them answers with ``finished``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from PyQt6.QtCore import QEvent, QPersistentModelIndex, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QPalette
from PyQt6.QtWidgets import (QAbstractItemDelegate, QAbstractItemView, QBoxLayout, QButtonGroup, QCheckBox, QComboBox,
                             QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QStyle,
                             QStyledItemDelegate, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from ..project.tables import number
from ..schema import curated
from ..schema import model as sm
from . import settings

# per-winding property -> array property holding all windings
_PW_ARRAY = {"bus": "buses", "conn": "conns", "kv": "kvs", "kva": "kvas", "tap": "taps", "%r": "%rs"}

COL_NAME, COL_UNIT, COL_VALUE = range(3)         # then one value column per winding, Operating, Default
TERM_NAME, TERM_PHASES, TERM_BUS = range(3)
SIDE_BY_SIDE = 520                               # narrower than this, the connections go below the data
MIN_VALUE = 80                                   # width of a value column
_YES, _NO = ("yes", "true", "y", "t"), ("no", "false", "n", "f")


def split_array(value: str) -> list[str]:
    inner = value.strip().strip("[](){}\"'")
    return [x for x in re.split(r"[\s,]+", inner) if x]


def phase_names(bus: str, phases: str, delta: bool = False) -> str:
    """The phases a connection uses: "646.2.3" -> "B C".  Without nodes OpenDSS takes the
    first ones, as many as the phases (two for a single-phase delta)."""
    if not bus.strip():
        return ""
    nodes = [int(n) for n in bus.split(".")[1:] if n.strip().isdigit()]
    try:
        count = int(float(phases))
    except ValueError:
        count = 0
    if not nodes:
        nodes = list(range(1, (2 if delta and count == 1 else count) + 1))
    letters = {1: "A", 2: "B", 3: "C", 4: "N"} if count <= 3 and max(nodes, default=0) <= 4 else {}
    out: list[str] = []
    for n in nodes:
        t = "gnd" if n == 0 else letters.get(n, str(n))
        if t != "gnd" or t not in out:
            out.append(t)
    return " ".join(out)


def same_value(info: sm.PropertyInfo, a: str, b: str) -> bool:
    a, b = a.strip(), b.strip()
    if info.kind == sm.K_BOOL or a.lower() in _YES + _NO and b.lower() in _YES + _NO:
        return (a.lower() in _YES) == (b.lower() in _YES)
    return a == b


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(*(round(x + (y - x) * t) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3])))


@dataclass(frozen=True)
class Cell:
    """What a white cell edits."""
    info: sm.PropertyInfo
    winding: int | None = None


class _Delegate(QStyledItemDelegate):
    def __init__(self, table: "_Table"):
        super().__init__(table)
        self.table = table

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.state &= ~(QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_HasFocus)
        if (index.row(), index.column()) == (self.table.currentRow(), self.table.currentColumn()) and \
                (index.row(), index.column()) in self.table.cells:
            option.backgroundBrush = QBrush(self.table.current_color)

    def createEditor(self, parent, option, index):
        cell = self.table.cells.get((index.row(), index.column()))
        if cell is None:
            return None
        info, panel = cell.info, self.table.panel
        if info.kind == sm.K_BOOL:
            w = QComboBox(parent)
            w.addItems(["Yes", "No"])
        elif info.kind == sm.K_ENUM and info.enum:
            w = QComboBox(parent)
            w.setEditable(True)
            w.addItems(info.enum)
        elif info.kind == sm.K_REF:
            w = QComboBox(parent)
            w.setEditable(True)
            w.addItem("")
            for cls in info.ref_classes:
                names = panel.objects.get(cls) or next(
                    (v for k, v in panel.objects.items() if k.lower() == cls.lower()), [])
                w.addItems(sorted(names, key=str.lower))
        else:
            w = QLineEdit(parent)
        self.table.editor = w
        return w

    def setEditorData(self, editor, index):
        text = (index.data() or "").strip()
        if not isinstance(editor, QComboBox):
            editor.setText(text)
        elif not editor.isEditable():
            editor.setCurrentIndex(0 if text.lower() in _YES else 1)
        else:
            i = editor.findText(text, Qt.MatchFlag.MatchFixedString)
            if i >= 0:
                editor.setCurrentIndex(i)
            else:
                editor.setEditText(text)

    def setModelData(self, editor, model, index):
        cell = self.table.cells.get((index.row(), index.column()))
        if cell is not None:
            value = editor.currentText() if isinstance(editor, QComboBox) else editor.text()
            self.table.panel.set_value(cell.info.name, value, cell.winding)


class _Table(QTableWidget):
    """Grey cells tell, white cells take a value; Enter and Tab go to the next one down."""

    def __init__(self, panel: "PropertyPanel"):
        super().__init__(0, 0)
        self.panel = panel
        self.cells: dict[tuple[int, int], Cell] = {}
        self.current_color = QColor()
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
        v.setDefaultSectionSize(self.fontMetrics().height() + 8)
        h.setHighlightSections(False)
        h.setSectionsClickable(False)
        h.setMinimumSectionSize(30)
        h.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.currentCellChanged.connect(self._moved)
        self.cellClicked.connect(self._clicked)

    def _moved(self, row: int, _col: int, old_row: int, _old_col: int) -> None:
        self.viewport().update()
        self.panel.show_help(self)

    def _clicked(self, row: int, col: int) -> None:
        """A click on a value opens it for typing; on the name of the property, it selects the value."""
        if (row, col) in self.cells:
            self.edit(self.model().index(row, col))
        elif (first := self._first(row)) is not None:
            self.setCurrentCell(row, first)

    def _first(self, row: int, col: int = -1) -> int | None:
        cols = [c for r, c in self.cells if r == row]
        return col if col in cols else min(cols, default=None)

    def closeEditor(self, editor, hint) -> None:
        h = QAbstractItemDelegate.EndEditHint
        step = {h.SubmitModelCache: 1, h.EditNextItem: 1, h.EditPreviousItem: -1}.get(hint, 0)
        super().closeEditor(editor, h.NoHint if step else hint)
        self.editor = None
        if step:
            self.step(step, edit=hint != h.SubmitModelCache)

    def step(self, by: int, edit: bool = False) -> None:
        r, c = self.currentRow() + by, self.currentColumn()
        while 0 <= r < self.rowCount():
            if not self.isRowHidden(r) and (to := self._first(r, c)) is not None:
                self.setCurrentCell(r, to)
                if edit:
                    self.edit(self.currentIndex())
                return
            r += by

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
        out = (cell.info.name, cell.winding, w.currentText() if isinstance(w, QComboBox) else w.text(),
               (line.cursorPosition(), line.selectionStart(), len(line.selectedText())) if line else None)
        self.commit_editor(keep=False)
        return out

    def resume(self, typing: tuple) -> None:
        name, winding, text, place = typing
        at = next((k for k, c in self.cells.items() if (c.info.name, c.winding) == (name, winding)), None)
        if at is None or self.isRowHidden(at[0]):
            self.panel.set_value(name, text, winding)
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

    def put(self, r: int, c: int, text: str, cell: Cell | None = None, tip: str = "") -> QTableWidgetItem:
        it = QTableWidgetItem(text)
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if cell is not None:
            self.cells[r, c] = cell
            flags |= Qt.ItemFlag.ItemIsEditable
        else:
            it.setBackground(QBrush(self.panel.fixed_color))
        it.setFlags(flags)
        it.setToolTip(tip)
        self.setItem(r, c, it)
        return it


class PropertyPanel(QWidget):
    edit_requested = pyqtSignal(str, str, object)             # cls, name, [(prop, value, winding|None), ...]
    dock_requested = pyqtSignal()                             # the dock / float button
    close_requested = pyqtSignal()                            # OK, Cancel or Esc in the floating window
    values_requested = pyqtSignal(str, str)                   # cls, name: edit its lists in a grid

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ci: sm.ClassInfo | None = None
        self._defined: dict | None = None
        self._operating: dict | None = None
        self._written: frozenset[str] = frozenset()
        self._pw: dict | None = None                          # curated per-winding names, if the class has windings
        self.windings = 0
        self.current: tuple[str, str] | None = None
        self.objects: dict[str, list[str]] = {}
        self.read_only = False
        # (property, winding) -> (property name, value), in the order typed
        self._pending: dict[tuple[str, int | None], tuple[str, str]] = {}
        self._sent: dict[tuple[str, int | None], tuple[str, str]] = {}      # accepted, until the engine's values arrive
        self._waiting = self._closing = False
        self._ends: list[tuple[str, sm.PropertyInfo, int | None]] = []       # the rows of the connections
        self._refused: tuple | None = None                    # (cls, name, edits, error) to show again

        self.title = QLabel(self.tr("No selection"))
        f = self.title.font()
        f.setBold(True)
        self.title.setFont(f)
        self.essentials_button = QPushButton(self.tr("Essentials"), checkable=True)
        self.essentials_button.setToolTip(self.tr("The main properties, and those the script sets"))
        self.all_button = QPushButton(self.tr("All"), checkable=True)
        self.all_button.setToolTip(self.tr("Every property OpenDSS has for this class"))
        self.mode = QButtonGroup(self)
        for b in (self.essentials_button, self.all_button):
            b.setAutoDefault(False)
            self.mode.addButton(b)
        self.count = QLabel()
        self.show_all = str(settings.store().value("properties/all", "false")).lower() == "true"
        (self.all_button if self.show_all else self.essentials_button).setChecked(True)
        self.all_button.toggled.connect(self.set_show_all)
        self.dock_button = QToolButton()
        self.dock_button.clicked.connect(self.dock_requested)
        head = QHBoxLayout()
        head.addWidget(self.title, 1)
        for w in (self.essentials_button, self.all_button, self.count, self.dock_button):
            head.addWidget(w)
        self.where = QLabel()
        self.where.setWordWrap(True)
        self.where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self._colors()
        self.table = _Table(self)
        self.terminals = _Table(self)
        self.terminals.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.help = QPlainTextEdit(readOnly=True)
        side = QVBoxLayout()
        side.addWidget(self.terminals)
        side.addWidget(self.help, 1)
        side.addStretch(0)
        self.body = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.body.addWidget(self.table, 5)
        self.body.addLayout(side, 4)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: #e5383b")
        self.status.hide()
        self.enabled = QCheckBox(self.tr("Enabled"))
        self.enabled.setToolTip(self.tr("Off: OpenDSS ignores this element"))
        self.enabled.clicked.connect(lambda on: self.set_value("enabled", "Yes" if on else "No"))
        self.values_button = QPushButton(self.tr("Edit values..."))
        self.values_button.setToolTip(self.tr("Edit the lists or matrices of this object in a table"))
        self.values_button.clicked.connect(self._edit_values)
        self.ok_button = QPushButton(self.tr("OK"))
        self.ok_button.clicked.connect(self.ok)
        self.cancel_button = QPushButton(self.tr("Cancel"))
        self.cancel_button.clicked.connect(self.cancel)
        self.help_button = QPushButton(self.tr("Help"))
        self.help_button.setToolTip(self.tr("Show or hide what OpenDSS says about the property"))
        self.help_button.clicked.connect(self._toggle_help)
        self.help.setVisible(str(settings.store().value("properties/help", "true")).lower() == "true")
        for b in (self.values_button, self.cancel_button, self.help_button):
            b.setAutoDefault(False)
        self.ok_button.setDefault(True)
        foot = QHBoxLayout()
        foot.addWidget(self.enabled)
        foot.addWidget(self.values_button)
        foot.addStretch(1)
        for b in (self.ok_button, self.cancel_button, self.help_button):
            foot.addWidget(b)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 8)
        lay.addLayout(head)
        lay.addWidget(self.where)
        lay.addLayout(self.body, 1)
        lay.addWidget(self.status)
        lay.addLayout(foot)
        self.set_floating(True)
        self.clear_object()

    # ---------------------------------------------------------- appearance
    def _colors(self) -> None:
        """Grey, white and yellow as in ATPDraw, from the theme in use."""
        base, text = (self.palette().color(r) for r in (QPalette.ColorRole.Base, QPalette.ColorRole.Text))
        dark = base.lightness() < 128
        self.fixed_color = _mix(base, text, 0.16 if dark else 0.09)
        self._yellow = QColor("#6b5d14" if dark else "#fff0a0")
        self._changed = QColor("#ff9d9d" if dark else "#c1121f")      # operating, not as defined
        self._ink = QColor("#7fb4ff" if dark else "#0b57d0")           # typed, not in the circuit yet

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "ok_button"):
            self._colors()
            self._refill()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        d = QBoxLayout.Direction
        self.body.setDirection(d.LeftToRight if self.width() >= SIDE_BY_SIDE else d.TopToBottom)
        if self.table.columnCount():
            self.layout().activate()
            self._fit_columns(COL_VALUE + max(1, self.windings))

    def set_floating(self, floating: bool) -> None:
        self.floating = floating
        self.dock_button.setText(self.tr("Dock on the right") if floating else self.tr("Float"))
        self.dock_button.setToolTip(self.tr("Keep the properties at the right side of the main window") if floating
                                    else self.tr("Show the properties in a window of their own"))

    def set_show_all(self, on: bool) -> None:
        self.show_all = on
        settings.store().setValue("properties/all", on)
        for t in (self.table, self.terminals):
            t.commit_editor()
        self._refill()

    def _toggle_help(self) -> None:
        on = self.help.isHidden()
        self.help.setVisible(on)
        settings.store().setValue("properties/help", on)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:                         # (an open cell editor takes its own Esc)
            self.cancel()
            return
        super().keyPressEvent(event)

    # -------------------------------------------------------------- state
    def set_objects(self, objects: dict[str, list[str]]) -> None:
        self.objects = objects

    def set_read_only(self, on: bool, why: str = "") -> None:
        self.read_only = on
        for t in (self.table, self.terminals):
            t.setToolTip(why if on else "")
        self.values_button.setEnabled(not on)
        self._refill()

    def clear_object(self, title: str = "", where: str = "") -> None:
        """No tables: nothing is selected, or a bus (``title`` and ``where`` describe it)."""
        self._leave()
        self.current = self._ci = self._defined = self._operating = self._pw = None
        self.title.setText(title or self.tr("No selection"))
        self.title.setToolTip("")
        self.where.setText(where)
        self.where.setVisible(bool(where))
        self._refill()

    def show_object(self, ci: sm.ClassInfo | None, cls: str, name: str, defined: dict | None,
                    operating: dict | None, locations: list[str], written=frozenset()) -> None:
        """``written``: lower-case names of the properties the script sets for this object."""
        same = self.current == (cls, name)
        if not same:
            self._leave()
        self.current = (cls, name)
        self._ci, self._defined, self._operating, self._written = ci, defined, operating, frozenset(written)
        self._sent = {}
        self.title.setText(f"{cls}: {name}")
        self.title.setToolTip(self.tr("Defined/edited at: ") + (", ".join(locations[:12]) +
                              (" ..." if len(locations) > 12 else "") if locations else self.tr("(engine default object)")))
        self.where.hide()
        self._pw = curated.per_winding().get(cls.lower()) if ci else None
        self.windings = 0
        if self._pw and defined:
            try:
                self.windings = max(1, int(float(self._raw(defined, "windings") or 2)))
            except ValueError:
                self.windings = 2
        if self._refused is not None and self._refused[:2] == self.current:
            _c, _n, edits, error = self._refused
            self._refused = None
            self._pending = {(p.lower(), w): (p, v) for p, v, w in edits}
            self.say(error)
        at = (self.table.currentRow(), self.table.currentColumn()) if same else (-1, -1)
        self._refill()
        if not same:                                                 # ready to type, like the first cell of ATPDraw
            at = min((k for k in self.table.cells if not self.table.isRowHidden(k[0])), default=(-1, -1))
            self.terminals.setCurrentCell(-1, -1)
        if at in self.table.cells and self.table.editor is None:
            self.table.setCurrentCell(*at)

    def _leave(self) -> None:
        """The window goes to something else: nothing typed may be lost on the way."""
        self.flush()
        self._pending, self._sent = {}, {}
        if self._waiting:                                            # its answer comes to ``finished``
            self._set_busy(False)
        self._waiting = self._closing = False
        self.say("")

    def say(self, error: str) -> None:
        self.status.setText(error)
        self.status.setVisible(bool(error))

    # ------------------------------------------------------------- values
    @staticmethod
    def _raw(props: dict, low: str) -> str:
        return next((v for n, v in zip(props["names"], props["values"]) if n.lower() == low), "")

    def _from(self, props: dict | None, info: sm.PropertyInfo, winding: int | None) -> str:
        """The engine's value (of one winding)."""
        if props is None:
            return ""
        low = info.name.lower()
        if winding is not None:
            per = props.get("windings", {}).get(low)
            if per is not None:
                return per[winding - 1].strip() if winding <= len(per) else ""
            if low in _PW_ARRAY:
                items = split_array(self._raw(props, _PW_ARRAY[low]))
                return items[winding - 1] if winding <= len(items) else ""
            return "?"                                               # the engine tells it of one winding only
        return self._raw(props, low)

    def _of(self, prop: str, winding: int | None) -> tuple[sm.PropertyInfo, int | None]:
        info = self._ci.resolve(prop)
        per = self._pw is not None and info.name.lower() in self._pw["names"]
        return info, (winding or 1) if per else None

    def value(self, prop: str, winding: int | None = None) -> str:
        """What the window shows for a property."""
        info, w = self._of(prop, winding)
        key = info.name.lower(), w
        got = self._pending.get(key) or self._sent.get(key)
        return got[1] if got else self._from(self._defined, info, w)

    def set_value(self, prop: str, value: str, winding: int | None = None) -> None:
        """Type a value: it waits here until OK."""
        if self.current is None or self._ci is None or self.read_only or self._waiting:
            return
        info, w = self._of(prop, winding)
        key = info.name.lower(), w
        if info.kind in (sm.K_INT, sm.K_FLOAT) and "," in value:
            value = number(value) or value                           # 0,38: OpenDSS would read 38
        self._pending.pop(key, None)                                 # typed again: the last one counts, and comes last
        if not same_value(info, value, self.value(prop, w)):
            self._pending[key] = info.name, value.strip()
        self.say("")
        self._update_cells()

    @property
    def pending(self) -> list[tuple[str, str, int | None]]:
        return [(name, value, w) for (_low, w), (name, value) in self._pending.items()]

    def has_pending(self) -> bool:
        """Typed values that are not in the circuit, also in a cell still being edited."""
        for t in (self.table, self.terminals):
            t.commit_editor()
        return bool(self._pending) and not self._waiting

    def undo_typing(self) -> None:
        self._pending.popitem()
        self._update_cells()

    # ------------------------------------------------------------ actions
    def flush(self) -> bool:
        """Send what was typed to the circuit; False if there was nothing."""
        if not self.has_pending() or self.current is None:
            return False
        self._waiting = True
        self._set_busy(True)
        self.edit_requested.emit(*self.current, self.pending)
        return True

    def ok(self) -> None:
        if self._waiting:
            return
        self._closing = True
        if not self.flush():
            self._close()

    def cancel(self) -> None:
        self.discard()
        self._close()

    def discard(self) -> None:
        for t in (self.table, self.terminals):
            t.commit_editor(keep=False)
        if not self._waiting:
            self._pending = {}
            self.say("")
            self._update_cells()

    def _close(self) -> None:
        self._closing = False
        if self.floating:
            self.close_requested.emit()

    def _edit_values(self) -> None:
        self.flush()
        if self.current:
            self.values_requested.emit(*self.current)

    def _set_busy(self, on: bool) -> None:
        for w in (self.table, self.terminals, self.enabled, self.ok_button):
            w.setEnabled(not on)

    def finished(self, cls: str, name: str, edits: list, error: str, moved_on: bool) -> bool:
        """The answer to ``edit_requested`` ("" when OpenDSS took the values).  ``moved_on``:
        something else is selected now.  False: the values were refused after that - select
        that object again, and they come back with it."""
        here = self.current == (cls, name)
        if here:
            self._waiting = False
            self._set_busy(False)
        if error and (moved_on or not here):
            self._refused = (cls, name, edits, error)
            if here:
                self._pending = {}
            return False
        if not here:
            return True
        if error:
            self._closing = False
            self.say(error)
        else:
            if self._pending:
                self._sent, self._pending = self._pending, {}
            self.say("")
            if self._closing:
                self._close()
        return True

    # ---------------------------------------------------------------- show
    def _main(self) -> set[str] | None:
        """Lower-case names shown in Essentials; None if the class has no list."""
        names = curated.essentials().get(self.current[0].lower()) if self.current else None
        if names is None:
            return None
        written = set(self._written)
        if self._pw:                                                 # the columns of the windings show these
            back = {v: k for k, v in _PW_ARRAY.items()}
            written = {back.get(n, n) for n in written if n != "wdg"}
        return {n.lower() for n in names} | written

    def _refill(self) -> None:
        ci, defined, t, x = self._ci, self._defined, self.table, self.terminals
        at = {w: (w.currentRow(), w.currentColumn()) for w in (t, x)}
        typing = [(w, w.interrupt()) for w in (t, x)]                # the engine's values may come while typing
        for w in (t, x):
            w.blockSignals(True)
            w.cells = {}
            w.current_color = self._yellow
            w.clearSpans()
            w.setRowCount(0)
        main = self._main()
        for w in (self.essentials_button, self.all_button, self.count):
            w.setVisible(main is not None and defined is not None)
        self.values_button.setVisible(bool(defined) and self.current[0].lower() in curated.tables())
        if ci is None or defined is None:
            self.enabled.hide()
            x.hide()
            for w in (t, x):
                w.blockSignals(False)
            self.help.clear()
            return
        everything = self.show_all or main is None
        infos = [ci.properties[r] if r < len(ci.properties) and ci.properties[r].name == n else None
                 for r, n in enumerate(defined["names"])]
        total = len(infos)
        n_val = max(1, self.windings)
        op, default = COL_VALUE + n_val, COL_VALUE + n_val + 1
        t.setColumnCount(default + 1)
        t.setHorizontalHeaderLabels([self.tr("Property"), self.tr("Unit")] +
                                    ([self.tr("Winding %d") % (k + 1) for k in range(n_val)] if self.windings
                                     else [self.tr("Value")]) + [self.tr("Operating"), self.tr("Default")])
        t.setRowCount(total)
        ends: list[tuple[str, sm.PropertyInfo, int | None]] = []
        shown = 0
        differs = False
        for r, info in enumerate(infos):
            if info is None:                                         # not in the schema: show it, no more
                t.put(r, COL_NAME, defined["names"][r])
                t.put(r, COL_VALUE, defined["values"][r])
                shown += 1
                continue
            low = info.name.lower()
            here = everything or low in main
            per = self._pw is not None and low in self._pw["names"]
            if "terminal" in info.roles and not (self._pw and not per):          # (buses= stays with the data)
                if here:
                    shown += 1
                    ends += [(str(w), info, w) for w in range(1, self.windings + 1)] if per else [
                        (info.name[3:] or info.name, info, None)]
                t.put(r, COL_NAME, info.name)                        # (row = index of the property)
                t.setRowHidden(r, True)
                continue
            if low == "enabled" and not everything:
                here = False
                t.setRowHidden(r, True)
            else:
                t.setRowHidden(r, not here)
                shown += here
            differs |= self._fill_row(r, info, per, op, default) and here
            if here and self.windings > 1 and not per:               # (Qt also paints the spans of hidden rows)
                t.setSpan(r, COL_VALUE, 1, self.windings)
        for c in range(t.columnCount()):
            t.setColumnHidden(c, c == op and not differs or c == default and not everything)
        self._fill_terminals(ends)
        self.count.setText(self.tr("%d of %d") % (shown, total))
        on = next((i for i in infos if i is not None and i.name.lower() == "enabled"), None)
        self.enabled.setVisible(on is not None)
        if on is not None:
            self.enabled.setChecked(self.value("enabled").strip().lower() in _YES)
            self.enabled.setEnabled(not self.read_only and not self._waiting)
        self._fit_columns(op)
        for w in (t, x):
            r, c = at[w]
            if (r, c) in w.cells and not w.isRowHidden(r):
                w.setCurrentCell(r, c)
            w.blockSignals(False)
        for w, was in typing:
            if was is not None:
                w.resume(was)
        self.show_help(x if x.hasFocus() else t)

    def _fit_columns(self, op: int) -> None:
        """The values take the room that is left; if there is too little, the table scrolls."""
        t, h = self.table, self.table.horizontalHeader()
        rest = [c for c in range(t.columnCount()) if not COL_VALUE <= c < op and not t.isColumnHidden(c)]
        for c in rest:
            h.setSectionResizeMode(c, h.ResizeMode.Interactive)
            t.resizeColumnToContents(c)
            t.setColumnWidth(c, min(t.columnWidth(c) + 6, 130))
        room = (t.viewport().width() - sum(t.columnWidth(c) for c in rest)) / max(1, op - COL_VALUE)
        for c in range(COL_VALUE, op):
            h.setSectionResizeMode(c, h.ResizeMode.Stretch if room >= MIN_VALUE else h.ResizeMode.Interactive)
            if room < MIN_VALUE:
                t.setColumnWidth(c, MIN_VALUE)

    def _editable(self, info: sm.PropertyInfo) -> bool:
        return not self.read_only and info.kind != sm.K_ACTION and not info.read_fault

    def _value_cell(self, t: _Table, r: int, c: int, info: sm.PropertyInfo, w: int | None) -> None:
        self._write(t.put(r, c, "", Cell(info, w) if self._editable(info) else None), info, w)

    def _write(self, it: QTableWidgetItem, info: sm.PropertyInfo, w: int | None) -> None:
        text = self.value(info.name, w)
        if info.kind == sm.K_BOOL and text:
            text = "Yes" if text.strip().lower() in _YES else "No"
        it.setText(text)
        it.setToolTip(text if len(text) > 16 else info.help)
        typed = (info.name.lower(), w) in self._pending
        not_default = (self.show_all and w is None and info.default_kind == sm.STATIC and "terminal" not in info.roles
                       and not same_value(info, text, info.default))
        it.setFont(self._bold() if typed or not_default else self.font())
        it.setForeground(QBrush(self._ink) if typed else QBrush())

    def _update_cells(self) -> None:
        """Show the typed values, in the same table: a cell may be open in it."""
        for t in (self.table, self.terminals):
            for (r, c), cell in t.cells.items():
                self._write(t.item(r, c), cell.info, cell.winding)
        self._phases()
        if not self.enabled.isHidden():
            self.enabled.setChecked(self.value("enabled").strip().lower() in _YES)

    def _bold(self) -> QFont:
        f = QFont(self.font())
        f.setBold(True)
        return f

    def _fill_row(self, r: int, info: sm.PropertyInfo, per: bool, op: int, default: int) -> bool:
        """One property; True if its operating value is not the defined one."""
        t = self.table
        t.put(r, COL_NAME, info.name, tip=info.help)
        t.put(r, COL_UNIT, info.unit, tip=info.help)
        if per:
            for w in range(1, self.windings + 1):
                self._value_cell(t, r, COL_VALUE + w - 1, info, w)
        else:
            self._value_cell(t, r, COL_VALUE, info, None)
        known = info.default_kind != sm.UNKNOWN
        d = t.put(r, default, info.default if known else "?", tip=info.default if len(info.default) > 16 else info.help)
        d.setForeground(QBrush(self.palette().color(QPalette.ColorRole.PlaceholderText)))
        if info.default_kind != sm.STATIC:
            f = QFont(self.font())
            f.setItalic(True)
            d.setFont(f)
            d.setToolTip(self.tr("Default is %s (not a fixed value)") % info.default_kind)
        windings = range(1, self.windings + 1) if per else (None,)
        now = [self._from(self._operating, info, w) for w in windings]
        was = [self._from(self._defined, info, w) for w in windings]
        differs = self._operating is not None and "?" not in now and now != was
        text = ", ".join(now) if self._operating is not None and "?" not in now else ""
        it = t.put(r, op, text, tip=text if len(text) > 16 else info.help)
        if differs:
            it.setForeground(QBrush(self._changed))
        return differs

    def _fill_terminals(self, ends: list[tuple[str, sm.PropertyInfo, int | None]]) -> None:
        x = self.terminals
        x.setVisible(bool(ends))
        if not ends:
            return
        x.setColumnCount(3)
        x.setHorizontalHeaderLabels([self.tr("Winding") if self.windings else self.tr("Terminal"), self.tr("Phases"),
                                     self.tr("Bus")])
        x.setRowCount(len(ends))
        for r, (label, info, w) in enumerate(ends):
            x.put(r, TERM_NAME, label, tip=info.help)
            x.put(r, TERM_PHASES, "", tip=self.tr("The phases this connection uses (gnd: the ground)"))
            self._value_cell(x, r, TERM_BUS, info, w)
        self._ends = ends
        self._phases()
        h = x.horizontalHeader()
        for c in range(3):
            h.setSectionResizeMode(c, h.ResizeMode.Stretch if c == TERM_BUS else h.ResizeMode.ResizeToContents)
        rows = min(len(ends), 6) * x.verticalHeader().defaultSectionSize()
        x.setFixedHeight(h.sizeHint().height() + rows + 2 * x.frameWidth())

    def _phases(self) -> None:
        if self.terminals.isHidden():
            return
        has = {p.name.lower() for p in self._ci.properties}
        phases = self.value("phases") if "phases" in has else ""
        for r, (_label, info, w) in enumerate(self._ends):
            delta = "conn" in has and self.value("conn", w).strip()[:1].lower() in ("d", "l")
            self.terminals.item(r, TERM_PHASES).setText(phase_names(self.value(info.name, w), phases, delta))

    def show_help(self, table: _Table) -> None:
        cell = table.cells.get((table.currentRow(), table.currentColumn()))
        if cell is None:
            if not self.table.cells and not self.terminals.cells:
                self.help.clear()
            return
        info = cell.info
        extra = []
        if info.enum:
            extra.append(self.tr("Values: ") + ", ".join(info.enum))
        if info.ref_classes:
            extra.append(self.tr("References: ") + ", ".join(info.ref_classes))
        extra.append(self.tr("Type: %s (%s)") % (info.kind, info.kind_source))
        if info.roles:
            extra.append(self.tr("Roles: ") + ", ".join(info.roles))
        self.help.setPlainText(info.name + "\n" + info.help + "\n\n" + "\n".join(extra))
