"""The window of what is selected, laid out like the component dialog of ATPDraw: the data on the
left, the connections and the help on the right, OK, Cancel and Help below.

It shows an element ("Component: Load.671"), several of them ("Group: 3 elements", with the values
that those of one class have in common) or a bus ("Node: 671").  The same grids serve every class,
driven by the schema: there are no dialogs of their own.

Only what is white takes values.  A typed value waits in the window (``pending``) until OK, or
until something else needs the circuit (see ``flush``); then all of them go out in one
``edit_requested``, in the order they were typed.  Whoever applies them answers with ``finished``.
Another name is a value too, of the property "", and so are the geometry and the cable of a line
(``MADE``): they give the LineCode of its phases, also when it is the phases that change.
"""

from __future__ import annotations

import re

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (QBoxLayout, QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QPlainTextEdit, QPushButton, QTableWidgetItem, QTabWidget, QToolButton, QVBoxLayout, QWidget)

from ..model.circuit import CircuitModel, phase_names
from ..project import connection
from ..project import line_geometry as geo
from ..project.tables import number
from ..schema import curated
from ..schema import model as sm
from . import icons, settings, theme
from .line_boxes import LineBoxes
from .node_page import NodePage
from .property_grid import HINT, Cell, PropertyGrid
from .table_dialog import Characteristic

# per-winding property -> array property holding all windings
_PW_ARRAY = {"bus": "buses", "conn": "conns", "kv": "kvs", "kva": "kvas", "tap": "taps", "%r": "%rs"}

ATTRIBUTES, ALL, CHARACTERISTIC, NODE, EMPTY = range(5)         # the tabs; only those with something to show are there
COL_NAME, COL_UNIT, COL_VALUE = range(3)         # then one value column per winding, Solved, Default
TERM_NAME, TERM_PHASES, TERM_BUS = range(3)
SIDE_BY_SIDE = 480                               # narrower than this, the connections go below the data
MIN_VALUE, MIN_OTHER = 62, 50                    # width of a column of values; of Solved or Default
_YES, _NO = ("yes", "true", "y", "t"), ("no", "false", "n", "f")
_CHANGED = "#c1121f"                             # operating, not as defined
_NAME = "", None                                 # the name, among the typed values
MADE = "geometry and cable"                      # what a line is made of (line_geometry.Choice), among them
_MADE, _CODE = (MADE, None), ("linecode", None)
_OWN = frozenset(p.lower() for p in geo.OWN)     # and what a line may say instead of it
_ASKED = "bus1", "phases", "switch", "linecode"  # as in line_geometry.Line


class Mixed(str):
    """What a group shows for a property that its elements do not have in common: nothing;
    ``seen`` is what they have."""

    seen: tuple[str, ...] = ()


def mixed(values) -> Mixed:
    m = Mixed()
    m.seen = tuple(values)
    return m


def in_common(objects: list[dict]) -> dict:
    """The values of several objects of a class, in the form of one: a :class:`Mixed` where they differ."""
    def one(values) -> str:
        seen = tuple(dict.fromkeys(values))
        return seen[0] if len(seen) == 1 else mixed(seen)

    first = objects[0]
    out = {"names": first["names"], "values": [one(v) for v in zip(*(o["values"] for o in objects))]}
    if "windings" in first:                                         # as many as all of them have
        out["windings"] = {p: [one(v) for v in zip(*(o["windings"][p] for o in objects))] for p in first["windings"]}
    return out


def split_array(value: str) -> list[str]:
    inner = value.strip().strip("[](){}\"'")
    return [x for x in re.split(r"[\s,]+", inner) if x]


def same_value(info: sm.PropertyInfo, a: str, b: str) -> bool:
    if isinstance(b, Mixed):
        return not a.strip()
    a, b = a.strip(), b.strip()
    if info.kind == sm.K_BOOL or a.lower() in _YES + _NO and b.lower() in _YES + _NO:
        return (a.lower() in _YES) == (b.lower() in _YES)
    return a.lower() == b.lower() if info.kind == sm.K_ENUM else a == b


class _Button(QPushButton):
    """As wide as the others in its row; narrower only when there is no room."""

    def __init__(self, text: str, action):
        super().__init__(text)
        self.setAutoDefault(False)
        self.clicked.connect(lambda _on: action())

    def sizeHint(self) -> QSize:
        s = super().sizeHint()
        return QSize(max(s.width(), 90), s.height())

    def minimumSizeHint(self) -> QSize:
        return super().sizeHint()


class PropertyPanel(QWidget):
    # class, name (as in ``current``), [(property, value, winding or None), ...]
    edit_requested = pyqtSignal(str, object, object)
    connection_requested = pyqtSignal()
    values_requested = pyqtSignal(str, str)                   # class, name: edit its lists in a grid
    table_requested = pyqtSignal(str, str)                    # class, name: its lists, to look at (see show_table)
    class_chosen = pyqtSignal(str)                            # the class of the group to show
    element_chosen = pyqtSignal(str, str)                     # class, name: one that is connected to the node
    help_requested = pyqtSignal(str)                          # about a class, or "node"
    geometries_requested = pyqtSignal(str)                    # to make a geometry, or to change this one
    cables_requested = pyqtSignal()                           # to choose another file of cables
    dock_requested = pyqtSignal()
    close_requested = pyqtSignal()                            # OK, Cancel or Esc in the floating window
    titled = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ci: sm.ClassInfo | None = None
        self._defined: dict | None = None
        self._operating: dict | None = None
        self._written: frozenset[str] = frozenset()
        self._pw: dict | None = None                          # curated per-winding names, if the class has windings
        self.windings = 0
        self.current: tuple | None = None                     # (class, name), (class, names) of a group, ("", bus)
        self._where = self._fixed = ""                        # what sets this object; why it keeps its name
        self.title = ""
        self.read_only = False
        # (property, winding) -> (property name, value), in the order typed
        self._pending: dict[tuple[str, int | None], tuple[str, str]] = {}
        self._sent: dict[tuple[str, int | None], tuple[str, str]] = {}      # accepted, until the engine's values arrive
        self._waiting = self._closing = False
        self._ends: list[tuple[str, sm.PropertyInfo, int | None]] = []       # the rows of the connections
        self._lines: dict[str, geo.Line] = {}                 # those that are shown, as the circuit has them
        self._codes: list[str] = []                           # the LineCodes that they get from what waits
        self._gives = False                                   # it waits
        self.choices = geo.Choices({}, {}, {})
        self._refused: tuple | None = None                    # (cls, name, edits, error) to show again
        self._at_curve = False                                # the tab chosen for the objects that have a curve
        self.show_all = str(settings.store().value("properties/all", "false")).lower() == "true"

        self.table, self.terminals = PropertyGrid(), PropertyGrid()
        for t in (self.table, self.terminals):
            t.typed.connect(lambda cell, text: self.set_value(cell.info.name, text, cell.winding))
            t.moved.connect(lambda t=t: self.show_help(t))
        self.table.widened.connect(self._fit_columns)
        self.terminals.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.curve, self.node, self.name = Characteristic(), NodePage(), QLineEdit()
        self.curve.opened.connect(self._edit_values)
        self.node.opened.connect(self.element_chosen)
        for w in (self.name, self.node.name):
            w.textEdited.connect(self.set_name)
            w.returnPressed.connect(self.ok)
        self.empty = QLabel(wordWrap=True, alignment=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._sheet = self._make_sheet()
        self.tabs = QTabWidget()
        for title, page in ((self.tr("Attributes"), self._sheet), (self.tr("All properties"), None),
                            (self.tr("Characteristic"), self.curve), (self.tr("Node"), self.node), (self.tr("Attributes"), self.empty)):
            holder = QWidget()
            lay = QVBoxLayout(holder)
            lay.setContentsMargins(8, 8, 8, 8)
            if page is not None:
                lay.addWidget(page)
            self.tabs.addTab(holder, title)
        self.tabs.currentChanged.connect(self._on_tab)
        self.dock_button = QToolButton(icon=icons.icon("dock"))
        self.dock_button.setFixedSize(20, 18)
        self.dock_button.setToolTip(self.tr("Keep this window at the right side of the main window"))
        self.dock_button.clicked.connect(self.dock_requested)
        self.tabs.setCornerWidget(self.dock_button, Qt.Corner.TopRightCorner)

        self.status = QLabel(wordWrap=True)
        self.status.setStyleSheet(f"color: {theme.ERROR}")
        self.status.hide()
        self.connection_button = _Button(self.tr("Connection..."), self._connect)
        self.connection_button.setToolTip(self.tr("Bus, phases, wye or delta of each terminal"))
        self.values_button = _Button(self.tr("Edit values..."), self._edit_values)
        self.values_button.setToolTip(self.tr("Edit the lists or matrices of this object in a table"))
        self.ok_button = _Button(self.tr("OK"), self.ok)
        self.ok_button.setDefault(True)
        self.cancel_button = _Button(self.tr("Cancel"), self.cancel)
        self.help_button = _Button(self.tr("Help"), self._ask_help)
        foot = QHBoxLayout()
        foot.setSpacing(6)
        foot.addWidget(self.connection_button)
        foot.addWidget(self.values_button)
        foot.addStretch(1)
        for b in (self.ok_button, self.cancel_button, self.help_button):
            foot.addWidget(b)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 5, 8, 8)
        lay.setSpacing(8)
        lay.addWidget(self.tabs, 1)
        lay.addWidget(self.status)
        lay.addLayout(foot)
        self.set_floating(True)
        self.clear()

    def _make_sheet(self) -> QWidget:
        """What the first two tabs share: they are the same grids with fewer or more rows."""
        self.name_label = QLabel(self.tr("Name"))
        self.class_label, self.classes = QLabel(self.tr("Class")), QComboBox()
        self.classes.activated.connect(lambda k: self.class_chosen.emit(self.classes.itemData(k)))
        self.members = QListWidget()
        self.members.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.members.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.help = QPlainTextEdit(readOnly=True)
        self.help.setMinimumHeight(40)
        self.made = QWidget()
        self.made.hide()                                             # (the first size of the window does not count with it)
        lay = QGridLayout(self.made)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setHorizontalSpacing(4)
        lay.setVerticalSpacing(3)
        lay.setColumnStretch(1, 1)
        self.boxes = LineBoxes(self.made)
        self.boxes.add_to(lay, 0)
        self.boxes.chosen.connect(self.choose)
        self.boxes.geometries_requested.connect(self.geometries_requested)
        self.boxes.cables_requested.connect(self.cables_requested)
        for box in self.boxes.boxes:
            box.lineEdit().returnPressed.connect(self.ok)
        self.enabled = QCheckBox(self.tr("Enabled"))
        self.enabled.setToolTip(self.tr("Off: OpenDSS ignores this element"))
        self.enabled.clicked.connect(lambda on: self.set_value("enabled", "Yes" if on else "No"))
        name, group, left, right = QHBoxLayout(), QHBoxLayout(), QVBoxLayout(), QVBoxLayout()
        name.addWidget(self.name_label)
        name.addWidget(self.name, 1)
        group.addWidget(self.class_label)
        group.addWidget(self.classes, 1)
        left.addWidget(self.table, 1)
        left.addLayout(name)
        right.addLayout(group)
        right.addWidget(self.members, 1)
        right.addWidget(self.terminals)
        right.addWidget(self.made)
        right.addSpacing(2)
        right.addWidget(QLabel(self.tr("Help")))
        right.addWidget(self.help, 1)
        right.addWidget(self.enabled)
        for lay in (left, right):
            lay.setSpacing(6)
        w = QWidget()
        self.body = QBoxLayout(QBoxLayout.Direction.LeftToRight, w)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(10)
        self.body.addLayout(left, 1)
        self.body.addLayout(right, 1)
        return w

    # ---------------------------------------------------------- appearance
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        d = QBoxLayout.Direction
        for body in (self.body, self.node.body):
            body.setDirection(d.LeftToRight if self.width() >= SIDE_BY_SIDE else d.TopToBottom)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._ask_table()

    def set_floating(self, floating: bool) -> None:
        self.floating = floating
        self.dock_button.setVisible(floating)                 # docked, its title bar has the button to float

    def set_show_all(self, on: bool) -> None:
        self.show_all, self._at_curve = on, False
        settings.store().setValue("properties/all", on)
        self._refill()

    def _on_tab(self, k: int) -> None:
        """The user chose a tab."""
        for t in (self.table, self.terminals):
            t.commit_editor()
        self._at_curve = k == CHARACTERISTIC
        if self._at_curve:
            self._ask_table()
        elif self.tabs.isTabVisible(ALL):
            self.set_show_all(k == ALL)

    def _sync_tabs(self) -> None:
        """The tabs that what is shown has, and the one that was chosen."""
        on = [NODE if self.is_node else EMPTY]
        if self._defined is not None:
            on = [ATTRIBUTES] + [ALL] * (self._main() is not None) + [CHARACTERISTIC] * self._has_table()
        at = CHARACTERISTIC if self._at_curve and CHARACTERISTIC in on else ALL if self.show_all and ALL in on else on[0]
        t = self.tabs
        t.blockSignals(True)
        # only what changes: told what a tab already is, Qt forgets that the tabs have to be laid out
        # again, and one is cut, or missing, when the window opens
        for k in on:
            if not t.isTabVisible(k):
                t.setTabVisible(k, True)
        t.setCurrentIndex(at)
        for k in range(t.count()):
            if k not in on and t.isTabVisible(k):
                t.setTabVisible(k, False)
        t.blockSignals(False)
        home = t.widget(at if at in (ATTRIBUTES, ALL) else ALL if self.show_all else ATTRIBUTES)
        if self._sheet.parent() is not home:
            home.layout().addWidget(self._sheet)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:                         # (an open cell editor takes its own Esc)
            self.cancel()
            return
        super().keyPressEvent(event)

    def first(self) -> QWidget:
        """What takes the keyboard when the window opens."""
        return self.node.name if self.is_node else self.table

    # -------------------------------------------------------------- state
    @property
    def is_group(self) -> bool:
        return self.current is not None and isinstance(self.current[1], tuple)

    @property
    def is_node(self) -> bool:
        return self.current is not None and not self.current[0]

    def set_objects(self, objects: dict[str, list[str]]) -> None:
        for t in (self.table, self.terminals):
            t.objects = objects

    def set_choices(self, choices: geo.Choices) -> None:
        """What a line can be made of."""
        self.choices = choices
        self.boxes.set_choices(choices)
        self._show_made()

    def set_read_only(self, on: bool, why: str = "") -> None:
        self.read_only = on
        for t in (self.table, self.terminals):
            t.setToolTip(why if on else "")
        for b in (self.values_button, self.connection_button):
            b.setEnabled(not on)
        self._refill()

    def clear(self, title: str = "", text: str = "") -> None:
        """Nothing to show, and ``text`` says why; with a ``title``, the values are on their way."""
        self._forget()
        self.empty.setText(text if text or title else self.tr("Nothing is selected: click an element or a bus on the drawing."))
        self._set_title(title or self.tr("Component"))
        self._refill()

    def show_node(self, m: CircuitModel, j: int, volts: dict[int, tuple[float, float]]) -> None:
        """A bus.  ``volts``: node -> its voltage in pu and in kV, after a solution."""
        bus = m.bus_names[j]
        if self.current != ("", bus):
            self._forget()
            self.current = "", bus
        self._sent = {}
        self._bring_back()
        self.node.show_node(m, j, volts)
        self._set_title(self.tr("Node: %s") % bus)
        self._refill()

    def show_object(self, ci: sm.ClassInfo | None, cls: str, name: str, defined: dict | None,
                    operating: dict | None, locations: list[str], written=frozenset(), fixed: str = "") -> None:
        """``written``: lower-case names of the properties the script sets for this object.
        ``fixed``: why it cannot have another name."""
        where = self.tr("Defined/edited at: ") + ", ".join(locations[:12]) + (" ..." if len(locations) > 12 else "")
        self._show(ci, cls, name, defined, operating, written, where if locations else "", fixed,
                   self._lines_of((name,), [defined]) if cls.lower() == "line" and defined else {})
        self._set_title(self.tr("Component: %s.%s") % (cls, name))

    def show_group(self, ci: sm.ClassInfo | None, cls: str, counts: dict[str, int], names: tuple[str, ...], objects: list[dict],
                   written=frozenset()) -> None:
        """What several elements of a class have in common; what is typed goes to all of them.
        ``counts``: how many of each class are selected."""
        self._show(ci, cls, names, in_common(objects), None, written,
                   lines=self._lines_of(names, objects) if cls.lower() == "line" else {})
        self.classes.clear()
        for c, n in counts.items():
            self.classes.addItem(f"{c} ({n})", c)
        self.classes.setCurrentIndex(list(counts).index(cls))
        self.members.clear()
        self.members.addItems(names[:1000])
        self._set_title(self.tr("Group: %d elements") % sum(counts.values()))

    @staticmethod
    def _lines_of(names: tuple[str, ...], objects: list[dict]) -> dict[str, geo.Line]:
        at = [n.lower() for n in objects[0]["names"]]
        at = [at.index(p) for p in _ASKED]
        return {name: geo.Line(*(o["values"][k] for k in at)) for name, o in zip(names, objects)}

    def show_table(self, table) -> None:
        """The answer to ``table_requested``."""
        if table is None or self.current is not None and not self.is_group and \
                (table.cls.lower(), table.name.lower()) == (self.current[0].lower(), self.current[1].lower()):
            self.curve.show_table(table)

    def _set_title(self, title: str) -> None:
        self.title = title
        self.titled.emit(title)

    def _forget(self) -> None:
        self._leave()
        self.current = self._ci = self._defined = self._operating = self._pw = None
        self._lines = {}
        self._where = self._fixed = ""
        self.windings = 0

    def _show(self, ci: sm.ClassInfo | None, cls: str, name, defined: dict | None, operating: dict | None, written,
              where: str = "", fixed: str = "", lines: dict[str, geo.Line] | None = None) -> None:
        same = self.current == (cls, name)
        if not same:
            self._leave()
            self.curve.show_table(None)
        self.current, self._where, self._fixed, self._lines = (cls, name), where, fixed, lines or {}
        self._ci, self._defined, self._operating, self._written = ci, defined if ci else None, operating, frozenset(written)
        self._sent = {}
        self._pw = curated.per_winding().get(cls.lower()) if ci else None
        self.windings = 0
        if self._pw and defined:
            count = self._raw(defined, "windings")
            try:
                self.windings = max(1, min((len(v) for v in defined.get("windings", {}).values()), default=2)
                                    if isinstance(count, Mixed) else int(float(count or 2)))
            except ValueError:
                self.windings = 2
        self._bring_back()
        self._refill()
        if not same and self.table.cells and self.table.editor is None:       # ready to type, like the first cell of ATPDraw
            self.terminals.setCurrentCell(-1, -1)
            self.table.setCurrentCell(*min(self.table.cells))
        self._ask_table()

    def _bring_back(self) -> None:
        """What OpenDSS refused after the window went on, now that it shows this again."""
        if self._refused is not None and self._refused[:2] == self.current:
            _c, _n, edits, error = self._refused
            self._refused = None
            self._pending = {(p.lower(), w): (p, v) for p, v, w in edits}
            self.say(error)

    def follow(self, named) -> None:
        """What is shown may have another name now.  ``named(current)``: how it is called."""
        self.current = named(self.current)
        if self._refused is not None:
            self._refused = (*named(self._refused[:2]), *self._refused[2:])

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
                return self._trim(per[winding - 1]) if winding <= len(per) else ""
            if low in _PW_ARRAY:
                items = split_array(self._raw(props, _PW_ARRAY[low]))
                return items[winding - 1] if winding <= len(items) else ""
            return "?"                                               # the engine tells it of one winding only
        return self._raw(props, low)

    @staticmethod
    def _trim(value: str) -> str:
        return value if isinstance(value, Mixed) else value.strip()

    def _of(self, prop: str, winding: int | None) -> tuple[sm.PropertyInfo, int | None]:
        info = self._ci.resolve(prop)
        per = self._pw is not None and info.name.lower() in self._pw["names"]
        return info, (winding or 1) if per else None

    def value(self, prop: str, winding: int | None = None) -> str:
        """What the window shows for a property."""
        info, w = self._of(prop, winding)
        key = info.name.lower(), w
        got = self._pending.get(key) or self._sent.get(key)
        if got is None and key == _CODE and self._codes:             # the one that the geometry and the cable give
            return self._codes[0] if len(self._codes) == 1 else mixed(self._codes)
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
        if key == _CODE or key[0] in _OWN:                           # it says the impedance, and only one of them can
            self._pending.pop(_MADE, None)
            self._codes = []
        if not same_value(info, value, self.value(prop, w)):
            self._pending[key] = info.name, value.strip()
        self.say("")
        self._update_cells()

    def choose(self, choice: geo.Choice) -> None:
        """Another geometry or cable for the lines, which waits here until OK, like a value.  An empty one: what they have."""
        if not self._lines or self.read_only or self._waiting:
            return
        base = self.choices.common(line.code for line in self._lines.values())
        choice = choice._replace(geometry=choice.geometry if choice.geometry != "" else base.geometry,
                                 cable=choice.cable if choice.cable != "" else base.cable)
        for key in [k for k in self._pending if k in (_CODE, _MADE) or k[0] in _OWN]:
            del self._pending[key]
        if choice != base or self._written & _OWN and all(choice[:2]):       # (its own impedance goes away)
            self._pending[_MADE] = MADE, choice
        self.say("")
        self._update_cells()

    def choose_geometry(self, name: str) -> None:
        self.boxes.choose(geometry=name)

    def _show_made(self) -> None:
        """The geometry and the cable of the lines, or the ones that wait, and the LineCodes that they give: also those of
        other phases.  Whatever a line cannot have is told here, before OK."""
        self.made.setVisible(bool(self._lines))
        self._codes, self.table.serve = [], {}
        if not self._lines:
            return
        got = self._pending.get(_MADE) or (None if _CODE in self._pending else self._sent.get(_MADE))      # the last one counts
        typed = {p: v[1] for p in _ASKED if (v := self._pending.get((p, None)) or self._sent.get((p, None)))}
        lines = {n: line._replace(**{f: typed[p] for f, p in zip(line._fields, _ASKED) if p in typed})
                 for n, line in self._lines.items()} if typed else self._lines
        stays, c = [], self.choices
        for name, line in lines.items() if got or typed else ():
            a = c.of(line, got[1]) if got else c.misfit(line) if "linecode" in typed else c.follow(self._lines[name], line)
            if isinstance(a, geo.Why):
                stays.append(geo.Stays(name if self.is_group else "", a))
            elif a is not None:
                self._codes.append(a.name)
        self._codes = list(dict.fromkeys(self._codes))
        self._gives = any(k in self._pending for k in (_MADE, *((p, None) for p in _ASKED)))
        base = c.common(line.code for line in lines.values())
        self.boxes.show_choice(got[1] if got else base, base if _MADE in self._pending else None)
        self.boxes.tell(self._codes if self._gives else (), stays if self._gives else ())
        self.made.setEnabled(not self.read_only and not self._waiting)
        numbers = {line.conductors for line in lines.values()}
        self.table.serve = {"linecode": {code for code in c.codes if any(c.fits(code, n) for n in numbers)}}

    def set_name(self, text: str) -> None:
        """Type another name: it waits here until OK, like a value."""
        if self.current is None or self.is_group or self._fixed or self.read_only or self._waiting:
            return
        self._pending.pop(_NAME, None)
        if text.strip() != self.current[1]:
            self._pending[_NAME] = "", text.strip()
        self.say("")
        self._show_name()

    def _show_name(self) -> None:
        """The name, or the one that is being typed."""
        typed = self._pending.get(_NAME)
        text = typed[1] if typed else self.current[1] if self.current and not self.is_group else ""
        w = self.node.name if self.is_node else self.name
        if w.text().strip() != text:                                 # (the same: the cursor stays where it is)
            w.setText(text)
        w.setReadOnly(bool(self._fixed) or self.read_only)
        w.setStyleSheet(f"color: {theme.TYPED}; font-weight: bold" if typed else "")
        tip = self.tr("It keeps this name: %s") % self._fixed if self._fixed else \
            self.tr("Another name goes to every place of the script that has this one")
        w.setToolTip("\n".join(filter(None, (self._where, tip))))

    @property
    def pending(self) -> list[tuple[str, str, int | None]]:
        return [(name, value, w) for (_low, w), (name, value) in self._pending.items()]

    def has_pending(self) -> bool:
        """Typed values that are not in the circuit, also in a cell still being edited."""
        for t in (self.table, self.terminals):
            t.commit_editor()
        self.boxes.commit()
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
        self.boxes.commit(keep=False)
        if not self._waiting:
            self._pending = {}
            self.say("")
            self._update_cells()

    def _close(self) -> None:
        self._closing = False
        if self.floating:
            self.close_requested.emit()

    def _connect(self) -> None:
        self.flush()
        self.connection_requested.emit()

    def _edit_values(self) -> None:
        self.flush()
        if self.current:
            self.values_requested.emit(*self.current)

    def _ask_help(self) -> None:
        self.help_requested.emit("node" if self.is_node else self.current[0] if self.current else "component")

    def _has_table(self) -> bool:
        return self.current is not None and not self.is_group and self.current[0].lower() in curated.tables()

    def _ask_table(self) -> None:
        """The curve is read when it is looked at."""
        if self.tabs.currentIndex() == CHARACTERISTIC and self.isVisible():
            self.table_requested.emit(*self.current)

    def _set_busy(self, on: bool) -> None:
        for w in (self.table, self.terminals, self.made, self.enabled, self.classes, self.name, self.node.name, self.ok_button):
            w.setEnabled(not on)

    def finished(self, cls: str, name, edits: list, error: str, moved_on: bool) -> bool:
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
            if _NAME in self._pending:
                (self.node.name if self.is_node else self.name).setFocus()
        else:
            if self._pending:
                self._sent, self._pending = self._pending, {}
            self.say("")
            if self._closing:
                self._close()
        return True

    # ---------------------------------------------------------------- show
    def _main(self) -> list[str] | None:
        """Lower-case names shown in Attributes, in this order: the main ones, and what else the
        script sets.  None if the class has no list: it shows everything."""
        names = curated.essentials().get(self.current[0].lower()) if self.current else None
        if names is None or self._defined is None:
            return None
        back = {v: k for k, v in _PW_ARRAY.items()} if self._pw else {}       # the columns of the windings show these
        written = {back.get(n, n) for n in self._written if not (self._pw and n == "wdg")}
        return list(dict.fromkeys([n.lower() for n in names] + [n.lower() for n in self._defined["names"] if n.lower() in written]))

    def _rows(self, main: list[str] | None) -> list[tuple[str, str, sm.PropertyInfo | None]]:
        """(name, value, what it is) of the properties of this tab.  None: not in the schema."""
        ci, d = self._ci, self._defined
        rows = [(n, v, ci.properties[r] if r < len(ci.properties) and ci.properties[r].name == n else None)
                for r, (n, v) in enumerate(zip(d["names"], d["values"]))]
        if self.show_all or main is None:
            return rows
        order = {n: k for k, n in enumerate(main)}
        return sorted((x for x in rows if x[0].lower() in order), key=lambda x: order[x[0].lower()])

    def _refill(self) -> None:
        t, x = self.table, self.terminals
        was = {w: w.cells.get((w.currentRow(), w.currentColumn())) for w in (t, x)}
        typing = [(w, w.interrupt()) for w in (t, x)]                # the engine's values may come while typing
        self._sync_tabs()
        cls = self.current[0].lower() if self.current and self._defined is not None else ""
        self.values_button.setVisible(self._has_table() and bool(cls))
        self.connection_button.setVisible(bool(cls) and not self.is_group and connection.has_buses(self._ci))
        for w in (self.class_label, self.classes, self.members):
            w.setVisible(self.is_group)
        for w in (self.name_label, self.name):
            w.setVisible(not self.is_group)
        self._show_name()
        self._show_made()
        if not cls:
            for w in (t, x):
                w.set_columns([])
            self.help.clear()
            return
        for w in (t, x):
            w.blockSignals(True)
        main = self._main()
        everything = self.show_all or main is None
        rows = self._rows(main)
        n_val = max(1, self.windings)
        op, default = COL_VALUE + n_val, COL_VALUE + n_val + 1
        t.set_columns([self.tr("PROPERTY"), self.tr("UNIT")] +
                      ([self.tr("WINDING %d") % (k + 1) for k in range(n_val)] if self.windings else [self.tr("VALUE")]) +
                      [self.tr("SOLVED"), self.tr("DEFAULT")])
        t.horizontalHeaderItem(op).setToolTip(self.tr("In the last solution, where it is not as defined: "
                                                      "a regulator moved its tap, for instance"))
        ends: list[tuple[str, sm.PropertyInfo, int | None]] = []
        differs, r = False, 0
        for name, text, info in rows:
            per = info is not None and self._pw is not None and name.lower() in self._pw["names"]
            if info is not None and "terminal" in info.roles and not (self._pw and not per):     # (buses= stays with the data)
                if not self.is_group:                                # each element has its own place in the circuit
                    ends += [(str(w), info, w) for w in range(1, self.windings + 1)] if per else [
                        (info.name[3:] or info.name, info, None)]
                continue
            if name.lower() == "enabled" and not everything:
                continue
            t.setRowCount(r + 1)
            if info is None:
                t.put(r, COL_NAME, name)
                t.put(r, COL_VALUE, text)
            else:
                differs |= self._fill_row(r, info, per, op, default)
                if self.windings > 1 and not per:
                    t.setSpan(r, COL_VALUE, 1, self.windings)
            r += 1
        for c in range(t.columnCount()):
            t.setColumnHidden(c, c == op and not differs or c == default and not everything)
        self._fill_terminals(ends)
        total = len(self._defined["names"])
        for k, tip in ((ATTRIBUTES, self.tr("The main properties, and those the script sets")),
                       (ALL, self.tr("Every property OpenDSS has for this class"))):
            n = total if k == ALL or main is None else sum(n.lower() in set(main) for n in self._defined["names"])
            self.tabs.setTabToolTip(k, f"{tip} ({self.tr('%d of %d') % (n, total)})")
        self.enabled.setVisible(any(n.lower() == "enabled" for n in self._defined["names"]))
        self._show_enabled()
        wide = self.windings > 1 or everything or differs            # more columns need the room
        self.body.setStretch(0, 3 if wide else 1)
        self.body.setStretch(1, 2 if wide else 1)
        self.layout().activate()
        self._fit_columns()
        for w in (t, x):
            cell = was[w]
            at = next((k for k, c in w.cells.items() if cell and (c.info.name, c.winding) == (cell.info.name, cell.winding)), None)
            if at is not None:
                w.setCurrentCell(*at)
            w.blockSignals(False)
        for w, what in typing:
            if what is not None:
                w.resume(what)
        self.show_help(x if x.hasFocus() else t)

    def _fit_columns(self) -> None:
        """The names as wide as they are, and the values in the room that is left; with too little, the table
        scrolls."""
        t, h, fm = self.table, self.table.horizontalHeader(), self.table.fontMetrics()
        op = t.columnCount() - 2                                     # Solved, after those of the values; then Default
        if op <= COL_VALUE:
            return

        def width(c: int) -> int:
            texts = [t.horizontalHeaderItem(c).text()] + [it.text() for r in range(t.rowCount()) if (it := t.item(r, c))]
            return min(max(map(fm.horizontalAdvance, texts)) + 9, 130)

        self.body.activate()
        scrolls = t.rows_height(t.rowCount()) > t.height()
        room = t.width() - 2 * t.frameWidth() - (t.verticalScrollBar().sizeHint().width() if scrolls else 0)
        least = max(fm.horizontalAdvance(t.horizontalHeaderItem(COL_VALUE).text()) + 9, MIN_VALUE)
        others = [c for c in (op, op + 1) if not t.isColumnHidden(c)]
        names, units = width(COL_NAME), width(COL_UNIT)
        if op == COL_VALUE + 1 and not others:                       # room to spare: the proportions of ATPDraw
            extra = max(room - names - units - max(width(COL_VALUE), least), 0)
            names, units = names + 2 * extra // 5, units + extra // 5
        for c, w in ((COL_NAME, names), (COL_UNIT, units)):
            h.setSectionResizeMode(c, h.ResizeMode.Interactive)
            t.setColumnWidth(c, w)
            room -= w
        spare = room - least * (op - COL_VALUE)
        for c in others:
            h.setSectionResizeMode(c, h.ResizeMode.Interactive)
            t.setColumnWidth(c, max(MIN_OTHER, min(width(c), spare // len(others))))
            room -= t.columnWidth(c)
        fits = room >= least * (op - COL_VALUE)
        for c in range(COL_VALUE, op):
            h.setSectionResizeMode(c, h.ResizeMode.Stretch if fits else h.ResizeMode.Interactive)
            if not fits:
                t.setColumnWidth(c, least)

    def _editable(self, info: sm.PropertyInfo) -> bool:
        return not self.read_only and info.kind != sm.K_ACTION and not info.read_fault

    def _value_cell(self, t: PropertyGrid, r: int, c: int, info: sm.PropertyInfo, w: int | None) -> None:
        self._write(t.put(r, c, "", Cell(info, w) if self._editable(info) else None), info, w)

    def _write(self, it: QTableWidgetItem, info: sm.PropertyInfo, w: int | None) -> None:
        text = self.value(info.name, w)
        mixed = isinstance(text, Mixed)
        if info.kind == sm.K_BOOL and text:
            text = "Yes" if text.strip().lower() in _YES else "No"
        it.setText(text)
        it.setData(HINT, ", ".join(text.seen[:8]) + (" ..." if len(text.seen) > 8 else "") if mixed else None)
        it.setToolTip(self.tr("Not the same in all of them: %s") % it.data(HINT) if mixed else text if len(text) > 16 else info.help)
        key = info.name.lower(), w
        typed = key in self._pending or key == _CODE and self._gives and bool(self._codes)
        bus = "terminal" in info.roles
        not_default = (self.show_all and w is None and info.default_kind == sm.STATIC and not bus and not mixed
                       and not same_value(info, text, info.default))
        it.setFont(self._font(bold=typed or not_default))
        it.setForeground(theme.brush(theme.TYPED if typed else theme.BUS_NAME if bus else theme.TEXT))

    def _update_cells(self) -> None:
        """Show the typed values, in the same table: a cell may be open in it."""
        self._show_made()
        for t in (self.table, self.terminals):
            for (r, c), cell in t.cells.items():
                self._write(t.item(r, c), cell.info, cell.winding)
        self._phases()
        self._show_enabled()
        self._show_name()

    def _show_enabled(self) -> None:
        if self.enabled.isHidden() or self._defined is None:
            return
        text, state = self.value("enabled"), Qt.CheckState
        self.enabled.setTristate(isinstance(text, Mixed))
        self.enabled.setCheckState(state.PartiallyChecked if isinstance(text, Mixed) else
                                   state.Checked if text.strip().lower() in _YES else state.Unchecked)
        self.enabled.setEnabled(not self.read_only and not self._waiting)

    def _font(self, bold: bool = False, italic: bool = False) -> QFont:
        f = QFont(self.font())
        f.setBold(bold)
        f.setItalic(italic)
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
        d.setForeground(theme.brush(theme.DISABLED))
        if info.default_kind != sm.STATIC:
            d.setFont(self._font(italic=True))
            d.setToolTip(self.tr("Default is %s (not a fixed value)") % info.default_kind)
        windings = range(1, self.windings + 1) if per else (None,)
        now = [self._from(self._operating, info, w) for w in windings]
        was = [self._from(self._defined, info, w) for w in windings]
        differs = self._operating is not None and "?" not in now and not all(same_value(info, a, b) for a, b in zip(now, was))
        text = ", ".join(now) if differs else ""
        t.put(r, op, text, tip=text).setForeground(theme.brush(_CHANGED))
        return differs

    def _fill_terminals(self, ends: list[tuple[str, sm.PropertyInfo, int | None]]) -> None:
        x = self.terminals
        self._ends = ends
        x.setVisible(bool(ends))
        x.set_columns([self.tr("WINDING") if self.windings else self.tr("TERMINAL"), self.tr("PHASES"), self.tr("BUS")])
        x.setRowCount(len(ends))
        for r, (label, info, w) in enumerate(ends):
            x.put(r, TERM_NAME, label, tip=info.help)
            x.put(r, TERM_PHASES, "", tip=self.tr("The phases this connection uses (gnd: the ground)"))
            self._value_cell(x, r, TERM_BUS, info, w)
        self._phases()
        h = x.horizontalHeader()
        for c in range(3):
            h.setSectionResizeMode(c, h.ResizeMode.Stretch if c == TERM_BUS else h.ResizeMode.ResizeToContents)
        x.setFixedHeight(x.rows_height(min(len(ends), 6)))

    def _phases(self) -> None:
        if self.terminals.isHidden() or self._ci is None:
            return
        has = {p.name.lower() for p in self._ci.properties}
        try:
            phases = int(float(self.value("phases"))) if "phases" in has else 0
        except ValueError:
            phases = 0
        for r, (_label, info, w) in enumerate(self._ends):
            self.terminals.item(r, TERM_PHASES).setText(phase_names(self.value(info.name, w), phases))

    def show_help(self, table: PropertyGrid) -> None:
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
        self.help.setPlainText("\n\n".join([f"{info.name}: {info.help}"] + extra))
