"""Main window: diagram and script in the centre, docks around them, one toolbar."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PyQt6.QtCore import QDateTime, QEvent, QLocale, QPoint, QRect, QSize, Qt, QTimer
from PyQt6.QtGui import QAction, QGuiApplication, QKeySequence, QPalette
from PyQt6.QtWidgets import (QComboBox, QDockWidget, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                             QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton, QTabWidget, QToolBar,
                             QToolButton, QToolTip, QVBoxLayout, QWidget)

from ..model.circuit import LINE, SERIES, SHUNT
from ..project import circuit, connection
from ..project.planner import RawText, SetProperty
from ..results import mapping
from ..viz import labels, symbols
from ..viz.canvas import CanvasView
from ..viz.scene import CircuitScene
from . import errors, settings
from .circuit_dialog import CircuitDialog
from .connection_dialog import ConnectionDialog
from .controller import LoadedProject, ProjectController
from .panels import ConsolePanel, ExplorerPanel, LibraryPanel, MessagesPanel
from .place_tool import PlaceTool
from .results_panel import ResultsPanel
from .study_dialog import StudyDialog
from .property_panel import PropertyPanel
from .script_editor import ScriptEditor
from .table_dialog import TableDialog

PROPS_SIZE = QSize(700, 430)             # properties window, the first time
PROPS_DOCKED = 380                       # its width at the side of the main window

COLOR_LEVELS, COLOR_VOLTAGE, COLOR_LOADING, COLOR_FLOW, COLOR_LOSSES, COLOR_UNBALANCE = range(6)
LABELS = ("names", "values", "phases", "none")          # in the order of the box in the toolbar


class Notice(QFrame):
    """A line above the diagram: something to know about it, and the button that solves it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("Notice { background: #f6d55c; } Notice QLabel { color: #1d1d1d; } "
                           "Notice QPushButton { color: #1d1d1d; background: #fff3c4; border: 1px solid #8a6d00; "
                           "border-radius: 4px; padding: 3px 10px; } Notice QPushButton:hover { background: #ffffff; }")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 6, 4)
        self.text = QLabel(wordWrap=True)
        self.button = QPushButton()
        close = QToolButton(text="\u00d7", autoRaise=True, clicked=self.hide)
        close.setToolTip(self.tr("Close"))
        close.setStyleSheet("color: #1d1d1d")
        self._action = None
        self.button.clicked.connect(lambda: self._action and self._action())
        for w, stretch in ((self.text, 1), (self.button, 0), (close, 0)):
            lay.addWidget(w, stretch)
        self.hide()

    def show_text(self, text: str, button: str, action) -> None:
        self.text.setText(text)
        self.button.setText(button)
        self._action = action
        self.show()


class MainWindow(QMainWindow):
    def __init__(self, controller: ProjectController | None = None):
        super().__init__()
        self.resize(1500, 900)
        self.ctl = controller or ProjectController(self)
        self.project: LoadedProject | None = None
        self.vmin = self.vmax = self.powers = None
        self.loading_branch = None
        self.dirty = False

        self.scene = CircuitScene(self)
        self.canvas = CanvasView(self.scene, self)
        self.script = ScriptEditor()
        self.center = QTabWidget()
        self.notice = Notice()
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.notice)
        lay.addWidget(self.canvas, 1)
        self.center.addTab(page, self.tr("Diagram"))
        self.center.addTab(self.script, self.tr("Script"))
        self.setCentralWidget(self.center)

        self.library = LibraryPanel()
        self.explorer = ExplorerPanel()
        self.props = PropertyPanel()
        self.console = ConsolePanel()
        self.messages = MessagesPanel()
        self.results = ResultsPanel()
        left = self._dock(self.tr("Library"), self.library, Qt.DockWidgetArea.LeftDockWidgetArea)
        self._dock(self.tr("Explorer"), self.explorer, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.props_dock = self._dock(self.tr("Properties"), self.props, Qt.DockWidgetArea.RightDockWidgetArea)
        bottom = QTabWidget()
        bottom.addTab(self.messages, self.tr("Messages"))
        bottom.addTab(self.console, self.tr("Console"))
        bottom.addTab(self.results, self.tr("Results"))
        self.bottom_tabs = bottom
        out = self._dock(self.tr("Output"), bottom, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.resizeDocks([left, self.props_dock], [260, PROPS_DOCKED], Qt.Orientation.Horizontal)
        self.resizeDocks([out], [220], Qt.Orientation.Vertical)

        self._setup_properties_window()

        self._toolbar()
        self.status_engine = QLabel()
        self.progress = QProgressBar(maximumWidth=160, maximum=0)
        self.progress.hide()
        self.statusBar().addPermanentWidget(self.progress)
        self.statusBar().addPermanentWidget(self.status_engine)

        c = self.ctl
        c.schema_ready.connect(self._on_schema)
        c.project_loaded.connect(self._on_project)
        c.model_changed.connect(self._on_model_changed)
        c.dirty_changed.connect(self._on_dirty)
        c.tx_done.connect(self._on_tx)
        c.solved.connect(self._on_solved)
        c.study_started.connect(lambda _l: self.act_cancel.setEnabled(True))
        c.study_finished.connect(lambda _ok: self.act_cancel.setEnabled(False))
        c.message.connect(self.messages.add)
        c.busy.connect(self._on_busy)
        c.message.connect(errors.log_message)
        c.outside_changed.connect(self._on_outside_changed)
        c.save_failed.connect(self._on_save_failed)
        c.recovery_found.connect(self._on_recovery_found)
        c.confirm_expression = self._confirm_expression
        self._asking = False
        QGuiApplication.instance().applicationStateChanged.connect(self._on_app_state)
        self.canvas.picked.connect(self._on_pick)
        self.canvas.activated.connect(lambda *_: self.open_properties())
        self.canvas.menu_requested.connect(self._on_canvas_menu)
        self.canvas.hovered.connect(self._on_hover)
        self.canvas.attach_clicked.connect(self._on_attach_click)
        self.tool = PlaceTool(self)
        self.canvas.place_pressed.connect(self.tool.press)
        self.canvas.place_moved.connect(self.tool.moved)
        self.canvas.place_released.connect(self.tool.release)
        self.canvas.place_left.connect(self.tool.left)
        self.canvas.finish_requested.connect(self._on_finish)
        self.tool.created.connect(self._after_create)
        self.tool.prompt.connect(self.statusBar().showMessage)
        self.canvas.items_moved.connect(self._on_items_moved)
        self.canvas.reconnected.connect(self._on_reconnected)
        self.canvas.message.connect(lambda text: self.statusBar().showMessage(text, 6000))
        self.canvas.rubber_selected.connect(self._on_rubber)
        self.canvas.mode_cancelled.connect(self._cancel_place)
        self.library.itemDoubleClicked.connect(lambda item, _c: self.start_place(item.text(0)))
        self.placing: str | None = None                       # class being drawn or attached
        self.clipboard: tuple[str, str] | None = None
        self.selected: tuple[str, str] | None = None          # class, name - at once, before the engine answers
        self.selected_bus: str | None = None
        self.menu: QMenu | None = None
        self.explorer.object_selected.connect(self._on_explorer_selected)
        self.explorer.object_activated.connect(self._on_explorer_activated)
        self.explorer.object_menu.connect(self._on_explorer_menu)
        self.console.submitted.connect(lambda line: c.console(line, self.console.show_result))
        self.props.edit_requested.connect(self._edit_properties)
        self.props.values_requested.connect(lambda cls, name: c.request_table(cls, name, self._open_table))
        self.script.commit_requested.connect(self._commit_script)
        self.script.pending_changed.connect(self._on_script_pending)
        self._update_title()

    # ----------------------------------------------------------- building
    def _dock(self, title: str, widget, area) -> QDockWidget:
        d = QDockWidget(title, self)
        d.setObjectName(title)
        d.setWidget(widget)
        self.addDockWidget(area, d)
        return d

    # -------------------------------------------------- properties window
    def _setup_properties_window(self) -> None:
        """The properties are a floating window, opened on demand; the user can dock
        them at the right side instead.  The choice, place and size are remembered."""
        s, d = settings.store(), self.props_dock
        g = s.value("properties/place")
        self._props_geometry: QRect | None = g if isinstance(g, QRect) and g.isValid() else None
        docked = str(s.value("properties/docked", "false")).lower() == "true"
        d.topLevelChanged.connect(self._on_props_floating)
        if docked:
            self._on_props_floating(False)
        else:
            d.setFloating(True)
            self._on_props_floating(True)
            d.hide()
        self.props.dock_requested.connect(self._toggle_props_dock)
        self.props.close_requested.connect(d.close)
        d.visibilityChanged.connect(self._on_props_visible)
        d.installEventFilter(self)

    def _on_props_floating(self, floating: bool) -> None:
        # while floating only the button docks it: not a drag that ends near a side,
        # nor a double click on the title bar (see eventFilter)
        areas = Qt.DockWidgetArea
        self.props_dock.setAllowedAreas(areas.NoDockWidgetArea if floating else
                                        areas.LeftDockWidgetArea | areas.RightDockWidgetArea)
        self.props.set_floating(floating)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.NonClientAreaMouseButtonDblClick and obj is self.props_dock:
            return True
        if event.type() == QEvent.Type.Close and obj is self.props_dock:
            self.props.discard()                                     # the X of the window is Cancel
        return super().eventFilter(obj, event)

    def _on_props_visible(self, visible: bool) -> None:
        if not visible and self.props_dock.isFloating():             # closed: it opens there again
            self._props_geometry = self.props_dock.geometry()

    def _toggle_props_dock(self) -> None:
        d = self.props_dock
        if d.isFloating():
            self._props_geometry = d.geometry()
            d.setFloating(False)
            d.show()
            self.resizeDocks([d], [PROPS_DOCKED], Qt.Orientation.Horizontal)
        else:
            d.setFloating(True)
            self._place_props()
            d.show()

    def _place_props(self) -> None:
        """Put the floating window where it was last, or over the right side of the diagram."""
        g = self._props_geometry
        # its title bar must be reachable on some screen (one may have been unplugged)
        if g is None or not any(s.availableGeometry().intersected(QRect(g.x(), g.y() - 30, g.width(), 60)).width() >= 80
                                for s in QGuiApplication.screens()):
            size = PROPS_SIZE.boundedTo(QSize(PROPS_SIZE.width(), max(self.center.height() - 90, 300)))
            corner = self.center.mapToGlobal(QPoint(self.center.width() - size.width() - 20, 70))
            g = QRect(corner, size)
        self.props_dock.setGeometry(g)

    def open_properties(self) -> None:
        """Show the properties of the selected element or bus."""
        d = self.props_dock
        if not d.isVisible():
            if self.selected is not None and self.props.current != self.selected:
                self.props.clear_object("%s: %s" % self.selected)      # until the engine answers
            if d.isFloating():
                self._place_props()
            d.show()
        d.raise_()
        d.activateWindow()
        self.props.table.setFocus()

    def _save_props_window(self) -> None:
        d, s = self.props_dock, settings.store()
        s.setValue("properties/docked", not d.isFloating())
        if d.isFloating() and d.isVisible():
            self._props_geometry = d.geometry()
        if self._props_geometry is not None:
            s.setValue("properties/place", self._props_geometry)

    # -------------------------------------------------------------- menus
    def _on_canvas_menu(self, kind: str, index: int, pos: QPoint) -> None:
        self._on_pick(kind, index)
        self._show_menu(pos)

    def _on_explorer_activated(self, cls: str, name: str) -> None:
        self._select_object(cls, name)
        self.open_properties()

    def _on_explorer_menu(self, cls: str, name: str, pos: QPoint) -> None:
        self._select_object(cls, name)
        self._show_menu(pos)

    def _show_menu(self, pos: QPoint) -> None:
        """What can be done with the selected element or bus."""
        m = QMenu(self)
        m.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        m.setDefaultAction(m.addAction(self.tr("Properties"), self.open_properties))
        if self.selected is not None:
            m.addSeparator()
            m.addAction(self.act_copy)
            m.addAction(self.act_delete)
            if self.selected[0].lower() == "line":
                m.addAction(self.act_split)
            if connection.has_buses(self.ctl.schema.cls(self.selected[0])):
                m.insertAction(self.act_copy, self.act_connection)
        self.menu = m
        m.popup(pos)

    # ------------------------------------------------------------ toolbars
    def _toolbar(self) -> None:
        tb = QToolBar(self.tr("Main"), self)
        tb.setObjectName("main-toolbar")
        tb.setMovable(False)
        self.addToolBar(tb)
        self.act_open = QAction(self.tr("Open..."), self, shortcut=QKeySequence.StandardKey.Open,
                                triggered=self.open_dialog)
        self.act_save = QAction(self.tr("Save"), self, shortcut=QKeySequence.StandardKey.Save,
                                triggered=self.save)
        self.act_undo = QAction(self.tr("Undo"), self, shortcut=QKeySequence.StandardKey.Undo, triggered=self.undo)
        self.act_redo = QAction(self.tr("Redo"), self, shortcut=QKeySequence.StandardKey.Redo, triggered=self.ctl.redo)
        self.act_solve = QAction(self.tr("Solve"), self, shortcut=QKeySequence("F5"), triggered=self.solve)
        self.act_fit = QAction(self.tr("Fit"), self, shortcut=QKeySequence("F"), triggered=self.canvas.fit)
        self.act_study = QAction(self.tr("Study..."), self, shortcut=QKeySequence("Ctrl+F5"), triggered=self.study_dialog)
        self.act_circuit = QAction(self.tr("Circuit settings..."), self, triggered=self.circuit_dialog)
        self.act_circuit.setToolTip(self.tr("Source, frequency and voltage bases"))
        self.act_circuit.setEnabled(False)
        self.act_cancel = QAction(self.tr("Cancel study"), self, triggered=self.ctl.cancel_study)
        self.act_cancel.setEnabled(False)
        for a in (self.act_undo, self.act_redo):
            a.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self.canvas.addAction(a)
            self.props.addAction(a)
            self.explorer.addAction(a)
        for a in (self.act_open, self.act_save, None, self.act_undo, self.act_redo, None, self.act_solve,
                  self.act_study, self.act_cancel, None, self.act_circuit, self.act_fit):
            tb.addSeparator() if a is None else tb.addAction(a)
        tb.addSeparator()
        tb.addWidget(QLabel(self.tr(" Color: ")))
        self.color_mode = QComboBox()
        self.color_mode.addItems([self.tr("Voltage level (kV base)"), self.tr("Voltage (results)"),
                                  self.tr("Loading (results)"), self.tr("Power flow (results)"),
                                  self.tr("Losses (results)"), self.tr("Unbalance VUF (results)")])
        self.color_mode.currentIndexChanged.connect(self._apply_coloring)
        tb.addWidget(self.color_mode)
        tb.addWidget(QLabel(self.tr("  Labels: ")))
        self.label_mode = QComboBox()
        for text, tip in ((self.tr("Names"), self.tr("Buses and elements, with the phases of those that do not use the three")),
                          (self.tr("Values"), self.tr("After Solve (F5): voltage in pu, power and loading")),
                          (self.tr("Phases"), self.tr("Only the phases")), (self.tr("None"), "")):
            self.label_mode.addItem(text)
            self.label_mode.setItemData(self.label_mode.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
        self.label_mode.setToolTip(self.tr("Texts on the diagram. Those that do not fit are left out: zoom in to see them"))
        kept = settings.store().value("labels", "names")
        self.label_mode.setCurrentIndex(LABELS.index(kept) if kept in LABELS else 0)
        self.label_mode.currentIndexChanged.connect(self._on_label_mode)
        tb.addWidget(self.label_mode)
        for a in (self.act_save, self.act_undo, self.act_redo, self.act_solve, self.act_study):
            a.setEnabled(False)
        self._edit_toolbar()
        self._draw_toolbar()

    def _draw_toolbar(self) -> None:
        """Select, pan and the most used classes; every other class is in the Library."""
        tb = QToolBar(self.tr("Draw"), self)
        tb.setObjectName("draw-toolbar")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        tb.setIconSize(QSize(26, 26))
        self.addToolBar(Qt.ToolBarArea.LeftToolBarArea, tb)
        self._icons: list[tuple[QAction, object]] = []             # and how to draw each one in a colour

        def add(text, icon, key, tip, slot) -> QAction:
            a = QAction(text, self, checkable=True, triggered=slot)
            self._icons.append((a, icon))
            if key:
                a.setShortcut(QKeySequence(key))
                a.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)      # not while typing elsewhere
                self.canvas.addAction(a)
                tip += f" ({key})"
            a.setToolTip(tip)
            tb.addAction(a)
            return a

        self.act_select = add(self.tr("Select"), lambda ink: symbols.tool_icon("select", ink), "S",
                              self.tr("Select and move"), lambda: self._use_mode("select"))
        self.act_pan = add(self.tr("Pan"), lambda ink: symbols.tool_icon("pan", ink), "H",
                           self.tr("Drag to move the view; also with the right or middle button, or Space + drag"),
                           self._on_pan_tool)
        self.canvas.mode_changed.connect(lambda _mode: self._sync_tools())
        tb.addSeparator()
        self.draw_actions: dict[str, QAction] = {}
        for cls, key, role in (("Line", "L", LINE), ("Transformer", "T", SERIES), ("Load", "O", SHUNT),
                               ("Generator", "G", SHUNT), ("Capacitor", "C", SHUNT), ("Reactor", "R", SHUNT)):
            kind = symbols.kind_for_class(cls, role)
            self.draw_actions[cls] = add(cls, (lambda ink: symbols.tool_icon("line", ink)) if cls == "Line" else
                                         lambda ink, k=kind: symbols.icon(k, 26, ink.name()), key, self.tr("Draw: %s") % cls,
                                         lambda _on, c=cls: self._draw_action(c))
            self.draw_actions[cls].setEnabled(False)
        self._draw_icons()
        self._sync_tools()

    def _draw_icons(self) -> None:
        ink = self.palette().color(QPalette.ColorRole.WindowText)
        for a, icon in self._icons:
            a.setIcon(icon(ink))

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "_icons"):
            self._draw_icons()                                     # Windows went from light to dark, or back

    def _draw_action(self, cls: str) -> None:
        if self.placing == cls:
            self._use_mode("select")                           # the button again: leave the tool
        else:
            self.start_place(cls)
            self._sync_tools()

    def _edit_toolbar(self) -> None:
        tb = QToolBar(self.tr("Edit"), self)
        tb.setObjectName("edit-toolbar")
        tb.setMovable(False)
        self.addToolBarBreak()
        self.addToolBar(tb)
        self.act_new = QAction(self.tr("New..."), self, shortcut=QKeySequence.StandardKey.New,
                               triggered=self.new_dialog)
        self.act_delete = QAction(self.tr("Delete"), self, shortcut=QKeySequence.StandardKey.Delete,
                                  triggered=self.delete_selected)
        self.act_copy = QAction(self.tr("Copy"), self, shortcut=QKeySequence.StandardKey.Copy,
                                triggered=self.copy_selected)
        self.act_paste = QAction(self.tr("Paste"), self, shortcut=QKeySequence.StandardKey.Paste,
                                 triggered=self.paste)
        self.act_split = QAction(self.tr("Split line"), self, triggered=self.split_selected)
        self.act_connection = QAction(self.tr("Connection..."), self, triggered=self.connection_dialog)
        self.act_export = QAction(self.tr("Export (OpenDSS Save Circuit)..."), self, triggered=self.export_dialog)
        self.act_align_h = QAction(self.tr("Align H"), self, triggered=lambda: self.align("h"))
        self.act_align_v = QAction(self.tr("Align V"), self, triggered=lambda: self.align("v"))
        self.act_grid = QAction(self.tr("Grid"), self, checkable=True,
                                toggled=lambda on: (setattr(self.canvas, "grid", on), self.canvas.viewport().update()))
        self.act_snap = QAction(self.tr("Snap"), self, checkable=True,
                                toggled=lambda on: setattr(self.canvas, "snap", on))
        for a in (self.act_delete, self.act_copy, self.act_paste):
            a.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self.canvas.addAction(a)
            self.explorer.addAction(a)
        for a in (self.act_new, self.act_export, None, self.act_delete, self.act_copy, self.act_paste, self.act_split, None,
                  self.act_align_h, self.act_align_v, self.act_grid, self.act_snap):
            tb.addSeparator() if a is None else tb.addAction(a)
        tb.addSeparator()
        tb.addWidget(QLabel(self.tr(" Phases: ")))
        self.phase_buttons: dict[str, QToolButton] = {}
        for c in "ABCN":
            b = self.phase_buttons[c] = QToolButton(text=c, checkable=True, checked=c != "N")
            b.setToolTip(self.tr("Neutral conductor (node 4) of the next elements") if c == "N" else
                         self.tr("Phase %s of the next elements. Two phases without N: between the two") % c)
            b.clicked.connect(lambda on, c=c: self._on_phase_button(c, on))
            tb.addWidget(b)
        tb.addWidget(QLabel(self.tr(" Name: ")))
        self.place_name = QLineEdit(placeholderText=self.tr("automatic"), maximumWidth=140)
        tb.addWidget(self.place_name)
        tb.addWidget(QLabel(self.tr(" New bus: ")))
        self.place_bus = QLineEdit(placeholderText=self.tr("automatic"), maximumWidth=120)
        tb.addWidget(self.place_bus)

    # ------------------------------------------------------ graphical editing
    def _scene_to_display(self, x: float, y: float) -> tuple[float, float]:
        return float(x), float(-y)

    def start_place(self, cls: str) -> None:
        """Library double-click: place an element (buses), attach a control/meter
        (element), or create a definition object (no terminals)."""
        from ..project.operations import terminal_count

        if self.ctl.schema is None or self.ctl.schema.cls(cls) is None:       # e.g. the title of a group
            return
        if self.project is None:
            self._need_circuit()
            return
        ci = self.ctl.schema.cls(cls)
        if not ci.properties:
            self.messages.add("warning", f"{cls}: {ci.probe_error}")
            return
        name = self.place_name.text().strip() or None
        self.tool.stop()
        if ci.category in ("Control", "Meter"):
            self.placing = ci.name
            self.canvas.set_mode("attach")
            self.canvas.setFocus()
            self._sync_tools()
            self.statusBar().showMessage(self.tr("%s: click the element it acts on (Esc to stop)") % ci.name)
            return
        n = terminal_count(self.ctl.schema, ci.name)
        if n == 0:                                    # definition / curve / data object
            def build(ops):
                c, created = ops.create_element(ci.name, [], name=name)
                return [c], None, (ci.name, created)

            self.place_name.clear()
            self.ctl.edit(f"New {ci.name}", build, on_done=lambda info: self._after_define(*info))
            return
        self.placing = ci.name
        self.canvas.set_mode("place")
        self.canvas.setFocus()                          # Enter and Esc belong to the drawing now
        self.tool.start(ci.name)
        self._sync_tools()

    def _on_phase_button(self, c: str, on: bool) -> None:
        if not on and not any(self.phase_buttons[p].isChecked() for p in "ABC"):
            self.phase_buttons[c].setChecked(True)                  # an element has one phase at least

    def take_place_options(self) -> tuple[str | None, str, list[str]]:
        """Name, phases ("ABC", "AN"...) and new bus names chosen in the toolbar; names are used once."""
        name = self.place_name.text().strip() or None
        letters = "".join(c for c, b in self.phase_buttons.items() if b.isChecked())
        buses = [b.strip() for b in self.place_bus.text().split(",") if b.strip()]
        self.place_name.clear()
        self.place_bus.clear()
        return name, letters, buses

    def _on_finish(self) -> None:
        """Enter or right click: end the sequence of lines, or leave the tool if there is none."""
        if self.placing is not None and not self.tool.end_sequence():
            self._cancel_place()
            self.canvas.set_mode("select")

    def _sync_tools(self) -> None:
        """Check the toolbar button of the tool in use."""
        mode = self.canvas.mode
        self.act_select.setChecked(mode == "select")
        self.act_pan.setChecked(mode == "pan")
        for cls, a in self.draw_actions.items():
            a.setChecked(mode == "place" and self.placing == cls)

    def _use_mode(self, mode: str) -> None:
        self._cancel_place()
        self.canvas.set_mode(mode)
        self._sync_tools()

    def _on_pan_tool(self) -> None:
        self._use_mode("select" if self.canvas.mode == "pan" else "pan")

    def _cancel_place(self) -> None:
        self.placing = None
        self.tool.stop()
        self._sync_tools()
        self.statusBar().clearMessage()

    def _on_attach_click(self, kind: str, index: int) -> None:
        if self.project is None or self.placing is None:
            return
        if kind != "element":
            self.statusBar().showMessage(self.tr("Click an element (its symbol or its line)"), 4000)
            return
        element = self.project.model.elem_names[index]
        cls, name = self.placing, self.place_name.text().strip() or None

        def build(ops):
            c, created = ops.attach_control(cls, element, name)
            return [c], None, (cls, created)

        self.place_name.clear()
        self.ctl.edit(f"New {cls} on {element}", build, on_done=lambda info: self._after_create(*info))

    def _need_circuit(self) -> None:
        """Elements and data belong to a circuit: say so, and offer the ways to have one."""
        if self.progress.isVisible():
            self.statusBar().showMessage(self.tr("Wait until the circuit is open"), 4000)
            return
        box = QMessageBox(QMessageBox.Icon.Information, self.tr("No circuit open"),
                          self.tr("Create or open a circuit first. Then add elements and data to it."), parent=self)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        for text, action in ((self.tr("New circuit..."), self.new_dialog), (self.tr("Open..."), self.open_dialog)):
            b = box.addButton(text, QMessageBox.ButtonRole.AcceptRole)
            b.clicked.connect(lambda _on, action=action: QTimer.singleShot(0, action))      # once the box is closed
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.open()

    def _after_define(self, cls: str, name: str) -> None:
        """A definition is not on the diagram: its properties are where it shows, and
        what is left to do."""
        self._after_create(cls, name)
        self.open_properties()
        self.statusBar().showMessage(self.tr("%s.%s created: fill in its values") % (cls, name), 8000)

    def _after_create(self, cls: str, name: str) -> None:
        self._select_object(cls, name)
        self.explorer.reveal(cls, name)

    def _on_items_moved(self, buses: dict, elems: dict) -> None:
        if self.project is None:
            return
        self.ctl.apply([], self.tr("Move %d item(s)") % (len(buses) + len(elems)), layout=self.scene.drop(buses, elems))

    def _on_rubber(self, buses: list, elems: list) -> None:
        if len(buses) + len(elems) == 1:
            self._on_pick(*(("bus", buses[0]) if buses else ("element", elems[0])))
        else:                                             # a group: Copy and Delete act on one element
            self.selected = self.selected_bus = None
            self.props.clear_object()
            self.explorer.clear_current()
        self.statusBar().showMessage(self.tr("%d bus(es), %d element(s) selected") % (len(buses), len(elems)), 4000)

    def align(self, axis: str) -> None:
        from ..project.operations import Operations

        elems = [e for e in self.canvas.selected_elems if self.scene.movable(e)]
        if self.project is None or len(self.canvas.selected_buses) + len(elems) < 2:
            self.statusBar().showMessage(self.tr("Select two or more buses or symbols (drag a rectangle)"), 4000)
            return
        keys = {("bus", j): (self.scene.px[j], self.scene.py[j]) for j in self.canvas.selected_buses}
        keys.update({("element", e): self.scene.symbol_pos(e) for e in elems})
        new = Operations.align(keys, axis)
        self._on_items_moved({k: v for (what, k), v in new.items() if what == "bus"},
                             {k: v for (what, k), v in new.items() if what == "element"})

    def delete_selected(self) -> None:
        if self.selected is None:
            self.statusBar().showMessage(self.tr("Select one element"), 4000)
            return
        cls, name = self.selected
        if self.props.current == self.selected:
            self.props.discard()

        def confirm(others: list[str]) -> bool:
            r = QMessageBox.question(self, self.tr("Delete"),
                                     self.tr("%s.%s is referenced by:\n%s\n\nDelete them too?")
                                     % (cls, name, "\n".join(others[:20])))
            return r == QMessageBox.StandardButton.Yes

        self.ctl.delete_object(cls, name, confirm)

    def copy_selected(self) -> None:
        if self.selected is not None:
            self.clipboard = self.selected
            self.statusBar().showMessage(self.tr("Copied %s.%s") % self.clipboard, 3000)

    def paste(self) -> None:
        if self.clipboard is None or self.project is None:
            return
        cls, name = self.clipboard
        m = self.project.model
        elem = m.elem_index.get(f"{cls}.{name}".lower())
        view = self.canvas.mapToScene(self.canvas.viewport().rect()).boundingRect()
        off = 0.04 * view.width()
        sources = [j for j in (m.elem_buses[elem] if elem is not None else []) if j >= 0]

        symbol = self.scene.symbol_pos(elem) if elem is not None and self.scene.movable(elem) else None

        def build(ops):
            bus_map, layout, taken = {}, {}, set()
            for j in sources:
                nb = ops.unique_bus(taken)
                taken.add(nb)
                bus_map[m.bus_names[j].lower()] = nb
                layout[nb] = self._scene_to_display(self.scene.px[j] + off, self.scene.py[j] + off)
            c, created = ops.copy(cls, name, bus_map)
            if symbol is not None:
                layout[f"{cls}.{created}"] = self._scene_to_display(symbol[0] + off, symbol[1] + off)
            return [c], layout, (cls, created)

        def repair(ops, info):
            return ops.repair_copy(cls, name, info[1])

        self.ctl.edit(self.tr("Paste %s.%s") % (cls, name), build, post=repair,
                      on_done=lambda info: self._after_create(*info))

    def split_selected(self) -> None:
        if self.selected is None or self.project is None or self.selected[0].lower() != "line":
            self.statusBar().showMessage(self.tr("Select a Line to split"), 4000)
            return
        name = self.selected[1]
        m = self.project.model
        e = m.elem_index.get(f"line.{name}".lower())
        ks = [k for k in range(len(m.branch_elem)) if m.branch_elem[k] == e]
        if not ks:
            return
        a, b = m.branch_b1[ks[0]], m.branch_b2[ks[0]]
        mid = ((self.scene.px[a] + self.scene.px[b]) / 2, (self.scene.py[a] + self.scene.py[b]) / 2)

        def build(ops):
            nb = ops.unique_bus(set())
            return ops.split_line(name, nb), {nb: self._scene_to_display(*mid)}, ("Line", name)

        self.ctl.edit(self.tr("Split %s") % name, build, on_done=lambda info: self._after_create(*info))

    def export_dialog(self) -> None:
        d = QFileDialog.getExistingDirectory(self, self.tr("Export folder (OpenDSS Save Circuit)"))
        if d:
            self.ctl.export_native(d)

    def new_dialog(self) -> None:
        if not self._confirm_discard():
            return
        d = CircuitDialog(parent=self)
        d.submitted.connect(lambda: self._create_circuit(d))
        d.open()

    def _create_circuit(self, d: CircuitDialog) -> None:
        """Ask for the file of the new circuit and write it; a file that exists is never replaced."""
        name = d.name.text().strip()
        path, _ = QFileDialog.getSaveFileName(d, self.tr("File of the new circuit"),
                                              str(Path(settings.store().value("last_dir", "")) / f"{name}.dss"),
                                              self.tr("OpenDSS scripts (*.dss)"),
                                              options=QFileDialog.Option.DontConfirmOverwrite)
        if not path:
            return
        path = Path(path) if Path(path).suffix else Path(path + ".dss")
        if path.exists():
            d.finish(False, self.tr("%s already exists. Choose another name, or use Open to work on it.") % path.name)
            return
        try:
            self.ctl.new_project(path, circuit.new_circuit_text(name, d.values()))
        except OSError as e:
            d.finish(False, str(e))
            return
        settings.store().setValue("last_dir", str(path.parent))
        d.finish(True)

    def circuit_dialog(self) -> None:
        """The settings of the open circuit; OK makes them one undoable edit."""
        self._commit_typed()

        def show(info) -> None:
            d = CircuitDialog(info, self)

            def submit() -> None:
                intents = circuit.changes(info, d.values())
                if intents:
                    d.setEnabled(False)
                    self._apply_edits(self.tr("Circuit settings"), intents, answer)
                else:
                    d.finish(True)

            def answer(taken: bool, error: str) -> None:
                d.setEnabled(True)
                d.finish(taken, error)

            d.submitted.connect(submit)
            d.open()

        self.ctl.request_circuit(show)

    def connection_dialog(self) -> None:
        """Buses, phases, wye or delta of the selected element; OK makes them one undoable edit."""
        if self.selected is None:
            return
        self._commit_typed()

        def show(c) -> None:
            d = ConnectionDialog(c, list(self.project.model.bus_names), self)

            def submit() -> None:
                intents = connection.changes(c, d.value)
                if intents:
                    d.setEnabled(False)
                    self._apply_edits(self.tr("Connection of %s.%s") % (c.cls, c.name), intents, answer)
                else:
                    d.finish(True)

            def answer(taken: bool, error: str) -> None:
                d.setEnabled(True)
                d.finish(taken, error or self.tr("OpenDSS did not take this connection"))

            d.submitted.connect(submit)
            d.open()

        self.ctl.request_connection(*self.selected, show)

    def _on_reconnected(self, elem: int, old: int, new: int) -> None:
        """A terminal was dragged to another bus."""
        m = self.project.model
        cls, name = m.elem_names[elem].split(".", 1)
        if m.elem_role[elem] != SHUNT and {new if b == old else b for b in m.elem_buses[elem]} == {new}:
            self.statusBar().showMessage(self.tr("Not reconnected: both ends would be on the same bus"), 6000)
            return
        a, b = m.bus_names[old], m.bus_names[new]
        self.ctl.edit(self.tr("%s.%s from %s to %s") % (cls, name, a, b),
                      lambda ops: (connection.reconnect(ops.s, cls, name, a, b), None, None))

    def _confirm_expression(self, what: str) -> bool:
        text = self.tr("%s.\n\nPut the new value in its place? The rest of the script does not change.") % what
        return self._ask(self.tr("Replace an expression"), text, [self.tr("Replace"), self.tr("Cancel")]) == 0

    # ------------------------------------------------------------- actions
    def open_dialog(self) -> None:
        if not self._confirm_discard():
            return
        last = settings.store().value("last_dir", "")
        path, _ = QFileDialog.getOpenFileName(self, self.tr("Open OpenDSS master file"), last,
                                              self.tr("OpenDSS scripts (*.dss *.DSS);;All files (*)"))
        if path:
            settings.store().setValue("last_dir", str(Path(path).parent))
            self.ctl.open(path)

    def save(self) -> None:
        self._commit_typed()
        self.ctl.save()

    def solve(self) -> None:
        self._commit_typed()
        self.ctl.solve()

    def undo(self) -> None:
        """The last value typed in the properties, or the last change of the circuit."""
        if self.props.has_pending():
            self.props.undo_typing()
        else:
            self.ctl.undo()

    def _commit_typed(self) -> None:
        """What was typed in the properties or in the script goes to the circuit before it is used."""
        self.props.flush()
        self.script.commit()

    def _edit_properties(self, cls: str, name: str, edits: list) -> None:
        """The values of the properties window, as one undoable edit."""
        what = [p + (f" [w{w}]" if w else "") for p, _v, w in edits]
        label = f"{cls}.{name}." + (f"{what[0]} = {edits[0][1]}" if len(edits) == 1 else ", ".join(what))

        def answer(ok: bool, error: str) -> None:
            error = "" if ok else error or self.tr("OpenDSS did not take these values")
            if not self.props.finished(cls, name, edits, error, self.selected != (cls, name)):
                self._select_object(cls, name)                       # refused after the window went on: back to it
                self.explorer.reveal(cls, name)
                self.open_properties()

        self._apply_edits(label, [SetProperty(cls, name, p, v, winding=w) for p, v, w in edits], answer)

    def _open_table(self, table) -> None:
        if table is not None:
            d = TableDialog(table, self)
            d.accepted_edits.connect(lambda edits: self._save_table(d, edits))
            d.show()

    def _save_table(self, d: TableDialog, edits: list) -> None:
        """One undoable edit; the grid stays open if OpenDSS refuses it."""
        self._apply_edits(self.tr("Values of %s.%s") % (d.table.cls, d.table.name), edits, d.finish)

    def _apply_edits(self, label: str, intents: list, answer) -> None:
        """One undoable edit; ``answer(taken, error)`` when OpenDSS took or refused it."""
        taken, errors = [], []

        def heard(level: str, text: str) -> None:
            if level == "error":
                errors.append(text)

        def end() -> None:
            self.ctl.message.disconnect(heard)
            answer(bool(taken), errors[-1].removeprefix(label + ": ") if errors else "")

        self.ctl.message.connect(heard)
        if self.ctl.edit(label, lambda _ops: (intents, None, None), on_done=lambda _info: taken.append(True),
                         on_end=end) is None:
            end()

    def _commit_script(self, path: str, start: int, end: int, data: bytes) -> None:
        self.ctl.apply(RawText(path, start, end, data), f"Script edit ({Path(path).name})")

    # ------------------------------------------------------------- signals
    def _on_busy(self, on: bool, text: str) -> None:
        self.progress.setVisible(on)
        if on:
            self.statusBar().showMessage(text + "...")
        else:
            self.statusBar().clearMessage()

    def _on_schema(self, schema) -> None:
        self.library.set_schema(schema)
        self.script.set_catalog(self.ctl.catalog)
        self.status_engine.setText(schema.engine_version.split(";")[0])

    def _on_project(self, p: LoadedProject) -> None:
        self.project = p
        self.vmin = self.vmax = self.loading_branch = None
        self.tool.reset()
        if self.placing is not None:
            self._use_mode("select")
        self.selected = self.selected_bus = None
        self.canvas.set_selection()
        self.scene.load(p.model, p.layout, unit=p.unit)
        self._apply_labels()
        self.canvas.fit()
        self.explorer.set_objects(p.objects)
        self.props.set_objects(p.objects)
        self.props.discard()                            # typed for the circuit that was open
        self.props.clear_object()
        self.script.set_document(p.doc)
        self.notice.hide()
        for a in (self.act_solve, self.act_save, self.act_undo, self.act_redo, self.act_study, self.act_circuit,
                  *self.draw_actions.values()):
            a.setEnabled(True)
        self.color_mode.setCurrentIndex(COLOR_LEVELS)
        self._apply_coloring()
        self._update_title()
        self.canvas.setFocus()                          # the drawing shortcuts work at once

    def _on_model_changed(self, p: LoadedProject) -> None:
        """After a transaction/undo/redo: refresh everything, keep the view."""
        same_circuit = self.project is not None and p.model_revision == self.project.model_revision
        self.project = p
        if not same_circuit:
            self.vmin = self.vmax = self.loading_branch = None    # results belong to the previous revision
            self.notice.hide()
        view = self.canvas.view_state()
        same_texts = same_circuit and p.model is self.scene.model
        if p.model is not self.scene.model:
            self.canvas.set_selection()                       # indices of the previous model
        self.scene.load(p.model, p.layout, keep_view=True, unit=p.unit)
        self.canvas.restore_view(view)
        if not same_texts:
            self._apply_labels()
        self.tool.model_changed()
        if not same_circuit:
            self.explorer.set_objects(p.objects)
            self.props.set_objects(p.objects)
            self.script.set_document(p.doc)
        if not same_circuit and self.color_mode.currentIndex() != COLOR_LEVELS:
            self.color_mode.setCurrentIndex(COLOR_LEVELS)
        self._apply_coloring()
        if not same_circuit:
            self._refresh_selected()

    def _refresh_selected(self) -> None:
        """Show the current values of what is selected, if it still exists."""
        p = self.project
        if self.selected is not None:
            cls, name = self.selected
            if name.lower() in (n.lower() for n in p.objects.get(cls, [])):
                self._select_object(cls, name)
            else:
                self._on_pick("", -1)
        elif self.selected_bus is not None:
            j = p.model.bus_index.get(self.selected_bus.lower())
            self._on_pick(*(("", -1) if j is None else ("bus", j)))

    def _on_dirty(self, dirty: bool) -> None:
        self.dirty = dirty
        self._update_title()

    def _on_tx(self, r) -> None:
        if not r.ok:
            self.statusBar().showMessage(f"{r.label}: " + "; ".join(r.diagnostics)[:300], 8000)
            self._refresh_selected()                    # show the value the engine kept

    def _on_script_pending(self, pending: bool) -> None:
        why = self.tr("The script has uncommitted edits (Ctrl+Enter, or wait a second)")
        self.props.set_read_only(pending, why)
        self.act_solve.setEnabled(not pending and self.project is not None)

    def _update_title(self) -> None:
        name = str(self.project.master) if self.project else self.tr("no circuit")
        self.setWindowTitle(f"dssdraw - {name}{' *' if self.dirty else ''}")

    def study_dialog(self) -> None:
        self._commit_typed()
        dlg = StudyDialog(self, getattr(self, "_last_spec", None))
        if dlg.exec():
            self._last_spec = dlg.spec()
            self.ctl.run_study(self._last_spec)

    def _on_solved(self, res: dict) -> None:
        m = self.project.model
        self.vmin, self.vmax = mapping.bus_vpu(m, res["node_names"], res["node_vpu"], res["no_base"])
        self._tell_bases(res)
        self.loading_branch = mapping.per_branch(m, res["pd_names"], res["pd_loading"])
        self.flow_branch = mapping.per_branch(m, res["pd_names"], res["pd_p1"])
        el = res.get("elements")
        self.losses_branch = mapping.per_branch(m, el["names"], el["loss_kw"]) if el and "names" in el else None
        seq = res.get("sequence")
        self.vuf = None
        if seq and "names" in seq:
            v1 = mapping.per_bus(m, seq["names"], np.asarray(seq["v1"]))
            v2 = mapping.per_bus(m, seq["names"], np.asarray(seq["v2"]))
            self.vuf, self.vuf_band = mapping.unbalance_band(v1, v2)
        self.results.show_results(res, m, self.vmin, self.vmax, self.vuf)
        self.powers = None                              # of the loads and sources: read when they are shown
        self._apply_labels()
        if self.color_mode.currentIndex() == COLOR_LEVELS:
            self.color_mode.setCurrentIndex(COLOR_VOLTAGE)
        else:
            self._apply_coloring()
        self._refresh_selected()                        # operating values, bus voltage

    def _tell_bases(self, res: dict) -> None:
        """Without the right voltage bases, the voltages in pu are unknown or wrong."""
        none, missing, text = len(res["no_base"]), res["missing_bases"], ""
        if none:
            text = self.tr("%d of %d buses have no voltage base: their voltage in pu is unknown (grey).") % (
                none, self.project.model.n_buses)
        elif missing:
            text = self.tr("%s: no voltage base is near, so the voltages in pu on that side are wrong.") % ", ".join(
                f"{kv:g} kV ({who})" for who, kv in missing[:3])
        self.notice.setVisible(bool(text))
        if text:
            self.notice.show_text(text, self.tr("Circuit settings..."), self.circuit_dialog)
            self.messages.add("warning", text)

    def _apply_coloring(self) -> None:
        mode = self.color_mode.currentIndex()
        if self.project is None:
            return
        if mode == COLOR_VOLTAGE and self.vmin is not None and self.ctl.results:
            self.scene.overlay_voltage(mapping.voltage_band(self.vmin, self.vmax, self.ctl.results["limits"]))
        elif mode == COLOR_LOADING and self.loading_branch is not None:
            self.scene.overlay_loading(mapping.loading_band(self.loading_branch))
        elif mode == COLOR_FLOW and getattr(self, "flow_branch", None) is not None and self.vmin is not None:
            self.scene.overlay_flow(self.flow_branch)
        elif mode == COLOR_LOSSES and getattr(self, "losses_branch", None) is not None and self.vmin is not None:
            self.scene.overlay_bands(mapping.relative_band(self.losses_branch))
        elif mode == COLOR_UNBALANCE and getattr(self, "vuf", None) is not None and self.vmin is not None:
            self.scene.overlay_bands(mapping.branch_from_bus2(self.project.model, self.vuf_band), self.vuf_band)
        else:
            self.scene.clear_overlay()

    def _on_label_mode(self, index: int) -> None:
        settings.store().setValue("labels", LABELS[index])
        if LABELS[index] == "values" and self.vmin is None:
            self.statusBar().showMessage(self.tr("The values appear after Solve (F5)"), 5000)
        self._apply_labels()

    def _apply_labels(self) -> None:
        """The texts beside the buses and elements, as chosen in the toolbar."""
        if self.project is None:
            return
        m, net, marks = self.project.model, self.scene.net, self.scene.marks
        mode = LABELS[self.label_mode.currentIndex()]
        if mode == "names":
            net.set_labels(m.bus_names, labels.element_names(m, marks), marks)
        elif mode == "values" and self.vmin is not None and self.ctl.results is not None:
            res = self.ctl.results
            if self.powers is None:
                self.powers = {}
                self.ctl.request_powers(self._on_powers)
            kw, kvar, loading = (dict(zip(res["pd_names"], res[k].tolist())) for k in ("pd_p1", "pd_q1", "pd_loading"))
            net.set_labels(labels.bus_values(self.vmin, self.vmax),
                           labels.element_values(m, {**kw, **self.powers}, kvar, loading))
        elif mode == "none":
            net.set_labels(None, None)
        else:
            net.set_labels(None, marks)

    def _on_powers(self, kw: dict) -> None:
        self.powers = kw
        self._apply_labels()

    # ----------------------------------------------------------- selection
    def _on_explorer_selected(self, cls: str, name: str) -> None:
        self._select_object(cls, name)
        e = None if self.project is None else self.project.model.elem_index.get(f"{cls}.{name}".lower())
        if e is not None:
            self.canvas.show_element(e)

    def _on_pick(self, kind: str, index: int) -> None:
        p = self.project
        if p is None:
            return
        if kind == "element":
            cls, name = p.model.elem_names[index].split(".", 1)
            self._select_object(cls, name)
            self.explorer.reveal(cls, name)
        elif kind == "bus":
            self.canvas.set_selection([index])
            self.explorer.clear_current()
            bus = p.model.bus_names[index]
            self.selected, self.selected_bus = None, bus
            here = [p.model.elem_names[e] for e in p.model.elements_at_bus(index)]
            kv = p.model.bus_kvbase[index]
            info = (f"kV base {kv:.4g}" if kv > 0 else self.tr("no voltage base")) + f", nodes {p.model.bus_nodes[index]}"
            if self.vmin is not None and not np.isnan(self.vmin[index]):
                info += f", V {self.vmin[index]:.4f}-{self.vmax[index]:.4f} pu"
            self.props.clear_object(f"Bus {bus}", info + "\n" + ", ".join(here[:30]))
        else:
            self.selected = self.selected_bus = None
            self.canvas.set_selection()
            self.explorer.clear_current()
            self.props.clear_object()

    def _select_object(self, cls: str, name: str) -> None:
        p = self.project
        if p is None:
            return
        if self.props.current != (cls, name):
            self.props.flush()                                       # typed for the previous one: it goes in first
        self.selected, self.selected_bus = (cls, name), None
        elem = p.model.elem_index.get(f"{cls}.{name}".lower())
        self.canvas.set_selection([], [] if elem is None else [elem])
        ci = self.ctl.schema.cls(cls) if self.ctl.schema else None
        rev = p.revision

        def show(defined, operating, locs, written):
            if self.project is None or self.project.revision != rev or self.selected != (cls, name):
                return                                         # a newer change will refresh, or it is not selected now
            self.props.show_object(ci, cls, name, defined, operating, locs, written)

        self.ctl.request_properties(cls, name, show)

    def _on_hover(self, kind: str, index: int, pos) -> None:
        p = self.project
        if p is None:
            return
        if kind == "bus":
            text = p.model.bus_names[index]
            if self.vmin is not None and not np.isnan(self.vmin[index]):
                text += f"\nV min {self.vmin[index]:.4f} pu / max {self.vmax[index]:.4f} pu"
        else:
            text = p.model.elem_names[index]
            k = np.flatnonzero(p.model.branch_elem == index)
            if len(k) and self.loading_branch is not None and not np.isnan(self.loading_branch[k[0]]):
                text += f"\nLoading {self.loading_branch[k[0]]:.1f} % of NormAmps"
        QToolTip.showText(pos, text, self.canvas)

    # --------------------------------------------------------------- close
    def _confirm_discard(self) -> bool:
        self._commit_typed()
        self.ctl.wait_for_edits()
        if self.props.has_pending():                    # refused: the window shows why
            self.open_properties()
            return False
        if not self.dirty:
            return True
        r = QMessageBox.question(
            self, self.tr("Unsaved changes"), self.tr("The circuit has unsaved changes. Save them?"),
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
            QMessageBox.StandardButton.Cancel)
        if r == QMessageBox.StandardButton.Save:
            self.ctl.save()
            self.ctl.wait_for_edits()
            return not self.dirty                       # not saved (the reason is on the screen): stay
        return r == QMessageBox.StandardButton.Discard

    def _ask(self, title: str, text: str, buttons: list[str]) -> int:
        """Which of the buttons was clicked."""
        box = QMessageBox(QMessageBox.Icon.Question, title, text, parent=self)
        made = [box.addButton(b, QMessageBox.ButtonRole.AcceptRole) for b in buttons]
        box.setDefaultButton(made[0])
        box.exec()
        return made.index(box.clickedButton()) if box.clickedButton() in made else -1

    def _on_app_state(self, state) -> None:
        if state == Qt.ApplicationState.ApplicationActive and not self._asking:
            self.ctl.check_outside()                    # back from another program, maybe an editor

    def _on_outside_changed(self, files: list, saving: bool) -> None:
        if self._asking:
            return
        self._asking = True
        try:
            text = self.tr("Another program changed these files of the circuit:\n%s\n\nReload takes them as they are now")
            text += self.tr(" and drops the changes you did not save here.") \
                if self.dirty or self.props.has_pending() or self.script.pending else "."
            text += self.tr("\nKeep mine goes on with the version of this window and saves it over them.") if saving else \
                self.tr("\nKeep mine goes on with the version of this window; the next save writes it over them.")
            r = self._ask(self.tr("Files changed outside"), text % "\n".join(Path(f).name for f in files),
                          [self.tr("Reload"), self.tr("Keep mine")])
        finally:
            self._asking = False
        if r == 0:
            self.props.discard()
            self.ctl.open(self.project.master)
        elif r == 1:
            self.ctl.save(keep_mine=True) if saving else self.ctl.keep_mine()

    def _on_save_failed(self, why: str) -> None:
        QMessageBox.warning(self, self.tr("Not saved"),
                            self.tr("The circuit could not be saved; your changes are still here.\n\n%s") % why)

    def _on_recovery_found(self, copy, when: float) -> None:
        """The program stopped with this circuit open: its unsaved changes are still there."""
        at = QLocale().toString(QDateTime.fromSecsSinceEpoch(int(when)), QLocale.FormatType.ShortFormat)
        r = self._ask(self.tr("Unsaved changes found"),
                      self.tr("dssdraw stopped without closing this circuit. There are unsaved changes from %s.\n\n"
                              "Restore brings them back as one step, which Ctrl+Z undoes.") % at,
                      [self.tr("Restore"), self.tr("Discard")])
        if r == 0:
            self.ctl.restore(copy)
        elif r == 1:
            self.ctl.drop_recovery()

    def closeEvent(self, event) -> None:
        if not self._confirm_discard():
            event.ignore()
            return
        self._save_props_window()
        QGuiApplication.instance().applicationStateChanged.disconnect(self._on_app_state)
        self.ctl.shutdown()
        super().closeEvent(event)
