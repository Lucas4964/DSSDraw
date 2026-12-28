"""The menus, the toolbar and the shortcuts of the main window.

Each action is an attribute of the window: ``win.act_save``.  The letters and the editing keys
belong to the drawing (and Copy, Delete... to the object tree as well): while typing
somewhere else they are ordinary keys.
"""

from __future__ import annotations

from PyQt6.QtCore import QObject, QSize, Qt
from PyQt6.QtGui import QAction, QActionGroup, QKeySequence
from PyQt6.QtWidgets import QComboBox, QLabel, QMenu, QToolBar, QToolButton

from ..layout.turn import FLIP, LEFT, RIGHT
from . import icons

# classes drawn with a letter: click after click, until Esc
DRAW_KEYS = {"Line": "L", "Transformer": "T", "Load": "O", "Generator": "G", "Capacitor": "C", "Reactor": "R"}
PHASE_COLORS = {"A": "#e00000", "B": "#009a00", "C": "#0030d0", "N": "#303030"}


class Actions(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.circuit: list[QAction] = []          # enabled while a circuit is open
        self.selection: list[QAction] = []        # enabled while something is selected
        self.moving: list[QAction] = []           # not while the drawing is locked
        w, tr = win, self.tr
        drawing, tree = (w.canvas,), (w.canvas, w.explorer)
        undoing = (*tree, w.props, w.results)

        add = self._add
        # File
        add("new", tr("&New..."), w.new_dialog, "new", "Ctrl+N", always=True)
        add("open", tr("&Open..."), w.open_dialog, "open", "Ctrl+O", always=True)
        add("save", tr("&Save"), w.save, "save", "Ctrl+S")
        add("import_cables", tr("&Import cables..."), w.import_cables, "import",
            tip=tr("Import cables: WireData from a CSV file, for any circuit"))
        add("export", tr("&Export (Save Circuit)..."), w.export_dialog, "export",
            tip=tr("Export: the circuit as OpenDSS writes it, with Save Circuit, to another folder"))
        add("exit", tr("E&xit") + "\tAlt+F4", w.close, always=True)       # (Windows has the key; in a small window it closes that)
        # Edit
        add("undo", tr("&Undo"), w.undo, "undo", "Ctrl+Z", undoing)
        add("redo", tr("&Redo"), w.ctl.redo, "redo", "Ctrl+Y", undoing)
        e = w.editing
        add("cut", tr("Cu&t"), e.cut, "cut", "Ctrl+X", tree, selected=True, moves=True)
        add("copy", tr("&Copy"), e.copy, "copy", "Ctrl+C", tree, selected=True)
        add("paste", tr("&Paste"), e.paste, "paste", "Ctrl+V", tree, moves=True)
        add("duplicate", tr("D&uplicate"), e.duplicate, "duplicate", "Ctrl+D", tree, selected=True, moves=True)
        add("delete", tr("&Delete"), e.delete, "delete", "Del", tree, selected=True, moves=True)
        add("select_all", tr("&All"), e.select_all, "select_all", "Ctrl+A", drawing, tip=tr("Select all"))
        add("select_none", tr("&None"), e.select_none)
        add("select_inside", tr("&Inside a polygon"), e.select_inside, "polygon")
        add("rotate_r", tr("&Rotate R"), lambda: e.turn(RIGHT), "rotate_r", "Ctrl+R", drawing, tip=tr("Rotate right"),
            selected=True, moves=True)
        add("rotate_l", tr("Rotate &L"), lambda: e.turn(LEFT), "rotate_l", "Ctrl+L", drawing, tip=tr("Rotate left"),
            selected=True, moves=True)
        add("flip", tr("&Flip"), lambda: e.turn(FLIP), "flip", "Ctrl+F", drawing, tip=tr("Flip left to right"),
            selected=True, moves=True)
        add("align_h", tr("In a &row"), lambda: e.align("h"), "align_h", tip=tr("Align in a row"), moves=True)
        add("align_v", tr("In a &column"), lambda: e.align("v"), "align_v", tip=tr("Align in a column"), moves=True)
        add("connection", tr("Connectio&n..."), w.connection_dialog, "connection", selected=True,
            tip=tr("Buses, phases and wye or delta of the selected element"))
        add("split", tr("Split l&ine"), e.split, "split", selected=True, moves=True,
            tip=tr("A new bus in the middle of the selected line"))
        # View
        w.act_side_bar = w.side_dock.toggleViewAction()
        w.act_side_bar.setText(tr("Side &bar"))
        add("status_bar", tr("&Status bar"), lambda on: w.statusBar().setVisible(on), check=True, always=True)
        w.act_status_bar.setChecked(True)
        add("zoom_in", tr("Zoom &in"), lambda: w.canvas.zoom_by(1.25), "zoom_in", "Ctrl++", drawing)
        w.act_zoom_in.setShortcuts([QKeySequence("Ctrl++"), QKeySequence("Ctrl+=")])
        add("zoom_out", tr("Zoom &out"), lambda: w.canvas.zoom_by(1 / 1.25), "zoom_out", "Ctrl+-", drawing)
        add("fit", tr("&Fit"), lambda: w.canvas.fit(), "fit", "F", drawing, tip=tr("The whole circuit in the window"))
        add("lock", tr("&Lock"), e.lock, "unlock", check=True, tip=tr("Lock the drawing: nothing moves or is deleted by accident"))
        w.act_lock.setIcon(icons.two_state("unlock", "lock"))
        add("grid", tr("&Grid"), lambda on: w.set_view(grid=on), "", check=True, always=True)
        add("snap", tr("S&nap to the grid"), lambda on: w.set_view(snap=on), "", check=True, always=True)
        add("select", tr("&Select"), lambda: w.use_mode("select"), "select", "S", drawing, check=True,
            tip=tr("Select and move"))
        add("pan", tr("&Pan"), w._on_pan_tool, "pan", "H", drawing, check=True,
            tip=tr("Drag to move the view; also with the right or the middle button, or Space + drag"))
        add("options", tr("&Options..."), w.options_dialog, "settings", always=True)
        # OpenDSS
        add("circuit", tr("Se&ttings..."), w.circuit_dialog, "settings", "F3", tip=tr("Source, frequency and voltage bases"))
        add("bases", tr("&Voltage bases..."), w.bases_dialog, "bases",
            tip=tr("Voltage bases: add or delete them, and choose their colors"))
        add("solve", tr("&Solve"), w.solve, "solve", "F2")
        add("results", tr("&Results"), lambda: w.show_results(), "results", "F5",
            tip=tr("Results. If the circuit changed, it is solved first"))
        add("plot", tr("&Plot"), lambda: w.show_results(plot=True), "plot", "F8", tip=tr("Curves of the monitors, voltage profile"))
        add("script", tr("S&cript"), lambda: w.script_dock.open(w.script.edit), "script", "F4", tip=tr("Text of the OpenDSS script"))
        # Tools, Window, Help
        add("values", tr("Edit &values..."), w.edit_values, "values", selected=True,
            tip=tr("The lists or matrices of the selected object, in a table"))
        add("line_geometries", tr("Line &geometries..."), w.line_geometries, "places",
            tip=tr("Line geometries: where the phases and the neutral are. With a cable, a line gets its LineCode"))
        add("line_codes", tr("&Line code from cables..."), w.line_codes, "wires",
            tip=tr("Line code from cables: choose the cables of a line and where each one is"))
        add("console", tr("&Console"), lambda: w.console_dock.open(w.console.inp), "console", always=True)
        add("messages", tr("&Messages"), lambda: w.messages_dock.open(), "messages", always=True)
        add("map", tr("&Map"), w.show_map, "map", "Ctrl+M", always=True, tip=tr("The whole circuit in small, to move over it"))
        add("component", tr("&Component"), w.open_properties, "component", always=True)
        add("keys", tr("&Keys and mouse"), w.show_keys, "help", "F1", always=True)
        add("about", tr("&About dssdraw"), w.show_about, "about", always=True)

        w.draw_actions = {cls: self._draw_action(cls, key) for cls, key in DRAW_KEYS.items()}
        self._menus()
        self._toolbar()
        whole = Qt.ShortcutContext.WindowShortcut                 # F2, Ctrl+S...: also with one of the windows in front
        for d in w.windows:
            d.addActions([a for a in w.findChildren(QAction) if a.shortcuts() and a.shortcutContext() == whole])
        w.status.zoom_out.setDefaultAction(w.act_zoom_out)
        w.status.zoom_in.setDefaultAction(w.act_zoom_in)
        for b, a in ((w.side.simulation.settings_button, w.act_circuit), (w.side.simulation.results_button, w.act_results)):
            b.setIcon(a.icon())
            b.setToolTip(a.toolTip())
            b.clicked.connect(lambda _on, a=a: a.trigger())
            a.changed.connect(lambda a=a, b=b: b.setEnabled(a.isEnabled()))
            b.setEnabled(a.isEnabled())

    # ----------------------------------------------------------- building
    def _add(self, name: str, text: str, slot, icon: str = "", key: str = "", on=None, tip: str = "",
             check: bool = False, always: bool = False, selected: bool = False, moves: bool = False) -> QAction:
        """``on``: the widgets where the key works (None: the whole program).  ``always``: also
        without a circuit.  ``selected``: only while something is selected.  ``moves``: not while
        the drawing is locked."""
        a = QAction(text, self.win, checkable=check)
        if icon:
            a.setIcon(icons.icon(icon))
        a.setToolTip(self._tip(a, tip, key))
        if key:
            a.setShortcut(QKeySequence(key))
            if on is not None:
                a.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                for w in on:
                    w.addAction(a)
        setattr(self.win, f"act_{name}", a)
        a.setEnabled(always)
        if check:
            a.triggered.connect(slot)
        else:
            a.triggered.connect(lambda _on: slot())
        if not always:
            (self.selection if selected else self.circuit).append(a)
        if moves:
            self.moving.append(a)
        return a

    @staticmethod
    def _tip(a: QAction, tip: str, key: str) -> str:
        return (tip or a.text().replace("&", "").rstrip(".")) + (f" ({key})" if key else "")

    def _draw_action(self, cls: str, key: str) -> QAction:
        w = self.win
        a = QAction(cls, w, checkable=True)
        a.setIcon(icons.of_class(cls, 2 if cls == "Transformer" else 1))
        a.setToolTip(self.tr("Draw: %s (%s)") % (cls, key))
        a.setShortcut(QKeySequence(key))
        a.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        a.setEnabled(False)
        a.triggered.connect(lambda _on: w._draw_action(cls))
        w.canvas.addAction(a)
        self.circuit.append(a)
        self.moving.append(a)
        return a

    def _menus(self) -> None:
        w, tr = self.win, self.tr

        def menu(title: str, items: str, *subs: QMenu, icon: str = "") -> QMenu:
            """``items``: names of actions, | for a line, * for the next of ``subs``."""
            m, subs = QMenu(title, w), list(subs)
            for name in items.split():
                if name == "|":
                    m.addSeparator()
                elif name == "*":
                    m.addMenu(subs.pop(0))
                else:
                    m.addAction(getattr(w, f"act_{name}"))
            if icon:
                m.setIcon(icons.icon(icon))
            return m

        select = menu(tr("Se&lect"), "select_all select_none select_inside", icon="select_all")
        self.align = menu(tr("&Align"), "align_h align_v", icon="align_h")
        color, texts = mirror(QMenu(tr("&Color"), w), w.color_mode), mirror(QMenu(tr("La&bels"), w), w.label_mode)
        docked = QMenu(tr("&Docked"), w)
        w.library_menu = QMenu(tr("&Library"), w)
        for m in (menu(tr("&File"), "new open save | import_cables export | exit"),
                  menu(tr("&Edit"), "undo redo | cut copy paste duplicate delete | * | rotate_r rotate_l flip * | "
                                    "connection split", select, self.align),
                  menu(tr("&View"), "side_bar status_bar | zoom_in zoom_out fit lock | * * | grid snap | select pan | options",
                       color, texts),
                  menu(tr("&OpenDSS"), "circuit bases | solve | results plot | script"),
                  w.library_menu,
                  menu(tr("&Tools"), "line_geometries line_codes values | console messages"),
                  menu(tr("&Window"), "map | component script results messages console | *", docked),
                  menu(tr("&Help"), "keys about")):
            w.menuBar().addMenu(m)
        for d in w.windows:
            one = docked.addAction(d.windowTitle())
            one.setCheckable(True)
            one.triggered.connect(d.set_docked)
            d.docked.connect(one.setChecked)
            one.setChecked(not d.isFloating())

    def _toolbar(self) -> None:
        w = self.win
        tb = w.toolbar = QToolBar(self.tr("Toolbar"), w)
        tb.setObjectName("toolbar")
        tb.setMovable(False)
        tb.setIconSize(QSize(icons.SIZE, icons.SIZE))
        w.addToolBar(tb)
        tb.setFixedHeight(27)                                              # (the style would leave room around the icons)
        w.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)         # (Qt offers to hide the toolbar there)
        for name in ("new open save export | undo redo | cut copy paste duplicate | select_all rotate_r rotate_l flip | "
                     "fit lock line | solve plot results script |").split():
            if name == "|":
                tb.addSeparator()
            else:
                tb.addAction(w.draw_actions["Line"] if name == "line" else getattr(w, f"act_{name}"))
        w.phase_buttons = {}
        for c, color in PHASE_COLORS.items():
            b = w.phase_buttons[c] = QToolButton(text=c, checkable=True, checked=c != "N")
            b.setStyleSheet(f"QToolButton {{ color: #a3b1bc; font-weight: bold; padding: 2px 4px; }} "
                            f"QToolButton:checked {{ color: {color}; background: transparent; border-color: transparent; }} "
                            f"QToolButton:hover {{ border-color: #a1b6c4; }}")
            b.setToolTip(self.tr("Neutral conductor (node 4) of the next elements") if c == "N" else
                         self.tr("Phase %s of the next elements. Two phases without N: between the two") % c)
            b.clicked.connect(lambda on, c=c: w._on_phase_button(c, on))
            tb.addWidget(b)

    # -------------------------------------------------------------- state
    def sync(self, circuit: bool, selected: bool, locked: bool) -> None:
        for a in self.circuit:
            a.setEnabled(circuit)
        for a in self.selection:
            a.setEnabled(circuit and selected)
        for a in self.moving:
            a.setEnabled(a.isEnabled() and not locked)
        self.align.menuAction().setEnabled(circuit and not locked)


def mirror(menu: QMenu, box: QComboBox) -> QMenu:
    """A menu with the choices of a combo box: both always show the same one."""
    group = QActionGroup(menu)
    for k in range(box.count()):
        a = menu.addAction(box.itemText(k))
        a.setCheckable(True)
        a.setChecked(k == box.currentIndex())
        a.triggered.connect(lambda _on, k=k: box.setCurrentIndex(k))
        group.addAction(a)
    box.currentIndexChanged.connect(lambda k: menu.actions()[k].setChecked(True))
    return menu
