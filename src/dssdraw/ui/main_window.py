"""Main window: the drawing in the middle, the side bar at its left, one toolbar and the menus."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import numpy as np
from PyQt6.QtCore import QDateTime, QLocale, QPoint, QPointF, QSize, Qt, QTimer
from PyQt6.QtGui import QGuiApplication, QIcon
from PyQt6.QtWidgets import (QDockWidget, QFileDialog, QFrame, QHBoxLayout, QLabel, QMainWindow, QMenu, QMessageBox,
                             QPushButton, QToolButton, QToolTip, QVBoxLayout, QWidget)

from ..model.circuit import SHUNT
from ..project import cables, circuit, connection, line_geometry
from ..project.arrangement import Arrangement
from ..project.operations import VARIANTS, attaches, terminal_count
from ..project.planner import PlanError, RawText, SetProperty
from ..project.renaming import Rename, RenameBus
from ..results import mapping
from ..results.quantities import BUS
from ..schema import curated
from ..viz import labels
from ..viz.canvas import CanvasView
from ..viz.scene import CircuitScene
from . import cable_file, errors, help, icons, settings, theme
from .actions import Actions
from .bases_dialog import BasesDialog
from .cables_dialog import CablesDialog
from .circuit_dialog import CircuitDialog
from .connection_dialog import ConnectionDialog
from .controller import LoadedProject, ProjectController
from .editing import Editing
from .line_boxes import told, why
from .line_code_dialog import LineCodeDialog
from .line_geometry_dialog import LineGeometryDialog
from .map_window import MapView
from .panels import ConsolePanel, MessagesPanel
from .place_tool import PlaceTool
from .results_panel import ResultsPanel
from .property_panel import MADE, PropertyPanel
from .script_editor import ScriptEditor
from .selection import ClassDialog, draw_menu, fill_menu
from .side_bar import (COLOR_BLACK, COLOR_FLOW, COLOR_LEVELS, COLOR_LOADING, COLOR_LOSSES, COLOR_UNBALANCE, COLOR_VOLTAGE,
                       LABELS, WIDTH, SideBar)
from .status_line import StatusLine
from .table_dialog import TableDialog
from .view_options import OptionsDialog, ViewOptions
from .windows import BELOW, RIGHT, ToolWindow, beside, over


class Notice(QFrame):
    """A line above the diagram: something to know about it, and the button that solves it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("Notice { background: #fdf3c4; border: 0; border-bottom: 1px solid #c9b458; }")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 3, 3, 3)
        self.text = QLabel(wordWrap=True)
        self.button = QPushButton()
        close = QToolButton(icon=QIcon("theme:close.svg"), clicked=self.hide)
        close.setToolTip(self.tr("Close"))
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
        self.resize(1280, 820)
        self.ctl = controller or ProjectController(self)
        self.project: LoadedProject | None = None
        self.vmin = self.vmax = self.powers = self.loading_branch = self.flow_branch = self.losses_branch = self.vuf = None
        self.dirty = False
        self.placing: str | None = None                       # class being drawn, placed or attached
        # What the component window is about, at once, before the engine answers: an object (class, name),
        # or a bus, or of a group the class that is shown and its names (the canvas has all that is selected).
        self.selected: tuple[str, str] | None = None
        self.selected_bus: str | None = None
        self.group: tuple[str, tuple[str, ...]] | None = None
        self.menu: QMenu | None = None                        # the last one of the right button
        self.select_menu = QMenu(self)                        # the one of an empty place: what to put there
        self._clicked_at: QPointF | None = None               # where it was opened
        self._then = None                                     # what waits for the results
        self._answering = 0                                   # windows waiting for an answer: they show the errors
        self.view = ViewOptions.load()
        self._asking = self._closed = False

        self.scene = CircuitScene(self)
        self.canvas = CanvasView(self.scene, self)
        self.notice = Notice()
        self.center = QWidget()
        lay = QVBoxLayout(self.center)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.notice)
        lay.addWidget(self.canvas, 1)
        self.setCentralWidget(self.center)
        self._side_bar()
        self._tool_windows()
        self.status = StatusLine()
        self.progress = self.status.progress
        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().addPermanentWidget(self.status, 1)      # its hint shows the messages of the status bar
        self.statusBar().messageChanged.connect(self.status.show_message)
        self.status.progress_clicked.connect(lambda: self.act_messages.trigger())
        self.tool = PlaceTool(self)
        self.editing = Editing(self)
        self.commands = Actions(self)
        self._connect()
        self.set_view()
        self._sync_tools()
        self.sync_actions()
        self._update_title()

    # ----------------------------------------------------------- building
    def _side_bar(self) -> None:
        side = self.side = SideBar()
        self.library, self.explorer = side.selection.tree, side.project
        self.place_name, self.place_bus = side.selection.name, side.selection.bus
        side.selection.more.clicked.connect(lambda _on: self.line_codes(side.selection.line_code, side.selection.arrangement))
        boxes = side.selection.boxes
        boxes.geometries_requested.connect(lambda name: self.line_geometries(name, lambda new: boxes.choose(geometry=new)))
        boxes.cables_requested.connect(self.choose_cable_file)
        self.color_mode, self.label_mode = side.simulation.color, side.simulation.labels
        d = self.side_dock = QDockWidget(self.tr("Side bar"), self)
        d.setObjectName("side-bar")
        d.setTitleBarWidget(QWidget())                        # always at the left; View shows and hides it
        d.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        d.setWidget(side)
        left = Qt.DockWidgetArea.LeftDockWidgetArea
        d.setAllowedAreas(left)
        self.addDockWidget(left, d)
        self.setCorner(Qt.Corner.BottomLeftCorner, left)      # as high as the window
        self.resizeDocks([d], [int(settings.store().value("side/width", WIDTH))], Qt.Orientation.Horizontal)
        d.setVisible(str(settings.store().value("side/shown", "true")).lower() == "true")

    def _tool_windows(self) -> None:
        self.props, self.script, self.results = PropertyPanel(), ScriptEditor(), ResultsPanel()
        self.messages, self.console = MessagesPanel(), ConsolePanel()
        page = self.center

        def low(size: QSize) -> QPoint:
            return page.mapToGlobal(QPoint(20, max(page.height() - size.height() - 40, 40)))

        def window(key, title, widget, w, h, side, room, corner) -> ToolWindow:
            return ToolWindow(self, key, title, widget, QSize(w, h), side, room, corner)

        self.props_dock = window("component", self.tr("Component"), self.props, 565, 400, RIGHT, 380, beside(page))
        self.script_dock = window("script", self.tr("Script"), self.script, 760, 520, BELOW, 260, over(page))
        self.results_dock = window("results", self.tr("Results"), self.results, 720, 460, BELOW, 260, over(page, 24, 24))
        self.messages_dock = window("messages", self.tr("Messages"), self.messages, 620, 200, BELOW, 160, low)
        self.console_dock = window("console", self.tr("Console"), self.console, 560, 320, BELOW, 220, over(page, 48, 48))
        self.map = MapView(self.canvas)
        self.map_dock = window("map", self.tr("Map"), self.map, 240, 190, RIGHT, 240, lambda size: page.mapToGlobal(
            QPoint(max(page.width() - size.width() - 30, 10), max(page.height() - size.height() - 30, 10))))
        self.windows = [self.props_dock, self.script_dock, self.results_dock, self.messages_dock, self.console_dock, self.map_dock]
        self.props.set_floating(self.props_dock.isFloating())
        self.props_dock.docked.connect(lambda on: self.props.set_floating(not on))
        self.props_dock.closing.connect(self.props.discard)                      # the X of the window is Cancel
        self.props.dock_requested.connect(lambda: self.props_dock.set_docked(True))
        self.props.close_requested.connect(self.props_dock.close)
        self.props.titled.connect(self.props_dock.setWindowTitle)
        self.messages_dock.visibilityChanged.connect(lambda on: on and self.status.set_unread(False))
        self.results_dock.visibilityChanged.connect(lambda on: on and self._with_details())
        self.results.set_floating(self.results_dock.isFloating())
        self.results_dock.docked.connect(lambda on: self.results.set_floating(not on))
        self.results.close_requested.connect(self.results_dock.close)

    def _connect(self) -> None:
        c = self.ctl
        c.schema_ready.connect(self._on_schema)
        c.project_loaded.connect(self._on_project)
        c.model_changed.connect(self._on_model_changed)
        c.dirty_changed.connect(self._on_dirty)
        c.tx_done.connect(self._on_tx)
        c.solved.connect(self._on_solved)
        c.study_started.connect(lambda _l: self._on_running(True))
        c.study_finished.connect(self._on_finished)
        c.message.connect(self._on_message)
        c.busy.connect(self._on_busy)
        c.message.connect(errors.log_message)
        c.outside_changed.connect(self._on_outside_changed)
        c.save_failed.connect(self._on_save_failed)
        c.recovery_found.connect(self._on_recovery_found)
        c.confirm_expression = self._confirm_expression
        QGuiApplication.instance().applicationStateChanged.connect(self._on_app_state)
        v = self.canvas
        v.picked.connect(self._on_pick)
        v.activated.connect(lambda *_: self.open_properties())
        v.menu_requested.connect(self._on_canvas_menu)
        v.turn_requested.connect(self._on_turn_click)
        v.tool_menu_requested.connect(self._on_tool_menu)
        v.hovered.connect(self._on_hover)
        v.view_changed.connect(lambda: self.status.zoom.show_value(self.canvas.zoom()))
        self.status.zoom.chosen.connect(lambda z: (self.canvas.set_zoom(z), self.canvas.setFocus()))
        self.status.node_size.chosen.connect(lambda size: (self.set_view(node_size=min(max(size, 0.1), 5.0)), self.canvas.setFocus()))
        v.attach_clicked.connect(self.tool.attach)
        v.place_pressed.connect(self.tool.press)
        v.place_moved.connect(self.tool.moved)
        v.place_released.connect(self.tool.release)
        v.place_left.connect(self.tool.left)
        v.finish_requested.connect(self._on_finish)
        v.mode_changed.connect(lambda _mode: self._sync_tools())
        v.items_moved.connect(self.move_items)
        v.reconnected.connect(self._on_reconnected)
        v.message.connect(lambda text: self.statusBar().showMessage(text, 6000))
        v.group_selected.connect(self._on_group)
        v.mode_cancelled.connect(self._cancel_place)
        self.tool.created.connect(self.show_created)
        self.tool.incomplete.connect(self._tell_no_code)
        self.tool.placed.connect(self._on_placed)
        self.tool.prompt.connect(self.statusBar().showMessage)
        self.library.chosen.connect(self.start_place)
        self.explorer.object_selected.connect(self._on_explorer_selected)
        self.explorer.object_activated.connect(self._on_explorer_activated)
        self.explorer.object_menu.connect(self._on_explorer_menu)
        self.console.submitted.connect(lambda line: c.console(line, self.console.show_result))
        self.props.edit_requested.connect(self._edit_properties)
        self.props.values_requested.connect(self._request_table)
        self.props.table_requested.connect(lambda cls, name: c.request_table(cls, name, self.props.show_table))
        self.props.connection_requested.connect(self.connection_dialog)
        self.props.class_chosen.connect(self._show_group)
        self.props.element_chosen.connect(self.show_created)
        self.props.help_requested.connect(self.show_help)
        self.props.geometries_requested.connect(lambda name: self._open_geometries(name, self.props.choose_geometry))
        self.props.cables_requested.connect(self.choose_cable_file)
        self.script.commit_requested.connect(self._commit_script)
        self.script.pending_changed.connect(self._on_script_pending)
        self.color_mode.currentIndexChanged.connect(self._on_color_mode)
        self.label_mode.currentIndexChanged.connect(self._on_label_mode)

    def sync_actions(self) -> None:
        """Grey out what cannot be done now."""
        v, cls = self.canvas, self.selected[0].lower() if self.selected is not None else ""
        some = bool(v.selected_buses or v.selected_elems)
        self.commands.sync(self.project is not None, some or bool(cls), v.locked)
        self.side.selection.set_ready(self.project is not None)
        ready, free = self.project is not None and not self.script.pending, not v.locked
        for a, on in ((self.act_solve, ready), (self.act_results, ready), (self.act_plot, ready),
                      (self.act_split, free and cls == "line"), (self.act_values, cls in curated.tables()),
                      (self.act_connection, bool(cls) and connection.has_buses(self.ctl.schema.cls(cls))),
                      (self.act_paste, free and self.project is not None and self.editing.can_paste),
                      *((a, free and (some or self.tool.turns)) for a in (self.act_rotate_r, self.act_rotate_l, self.act_flip))):
            a.setEnabled(on)

    # ------------------------------------------------------------ windows
    def open_properties(self) -> None:
        """Open the component window: the element, the bus or the group that is selected."""
        shown = self.props_dock.isVisible()
        if not shown and self.selected is not None and self.props.current != self.selected:
            self.props.clear(self.tr("Component: %s.%s") % self.selected)          # until the engine answers
        self.props_dock.open(self.props.first())
        if not shown and self.group is not None:
            self._show_group()

    def show_help(self, what: str) -> None:
        """Help of the component window: about a class of OpenDSS, or about the window."""
        ci = self.ctl.schema.cls(what) if self.ctl.schema else None
        help.show_class(ci, self.props_dock) if ci is not None else help.show_topic(what, self.props_dock)

    def all_classes(self) -> None:
        d = ClassDialog(self.ctl.schema, self)
        d.chosen.connect(self.start_place)
        d.open()

    def show_keys(self) -> None:
        help.KeysDialog(self).show()

    def show_map(self) -> None:
        """Open the map, or close it if it is there."""
        if self.map_dock.isVisible():
            self.map_dock.close()
        else:
            self.map_dock.open(activate=False)

    # --------------------------------------------------- look of the drawing
    def set_view(self, **changes) -> None:
        """Change some of the view options, and keep them for the next time."""
        if changes:
            self.view = replace(self.view, **changes)
            self.view.save()
        v = self.view
        self.scene.net.set_style(v.by_level, v.colors, v.thick, v.node_size, v.base_colors)
        self.canvas.set_grid(v.grid)
        self.canvas.set_snap(v.snap)
        self.canvas.wheel_zooms = v.wheel_zooms
        self.act_grid.setChecked(v.grid)
        self.act_snap.setChecked(v.snap)
        self.status.node_size.show_value(v.node_size)
        if self.color_mode.currentIndex() in (COLOR_BLACK, COLOR_LEVELS):
            self.color_mode.setCurrentIndex(self._plain_color())

    def _plain_color(self) -> int:
        """The colours while there are no results."""
        return COLOR_LEVELS if self.view.by_level else COLOR_BLACK

    def options_dialog(self) -> None:
        d = OptionsDialog(self.view, self)
        d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        d.applied.connect(lambda o: self.set_view(**{k: getattr(o, k) for k in o.__dataclass_fields__ if k != "node_size"}))
        d.open()

    def show_about(self) -> None:
        try:
            own = version("dssdraw")
        except PackageNotFoundError:                          # run from the source folder
            own = ""
        engine = self.ctl.schema.engine_version.split(";")[0] if self.ctl.schema else "-"
        QMessageBox.about(self, self.tr("About dssdraw"),
                          self.tr("dssdraw %s\nGraphical editor for OpenDSS\n\nCalculation: OpenDSS of EPRI, %s") % (own, engine))

    # -------------------------------------------------------------- menus
    def _take(self, kind: str, index: int) -> None:
        """Select what the right button is on; a group that it belongs to stays selected."""
        if index not in (self.canvas.selected_buses if kind == "bus" else self.canvas.selected_elems):
            self._on_pick(kind, index)

    def _on_canvas_menu(self, kind: str, index: int, pos: QPoint) -> None:
        if kind:
            self._take(kind, index)
            self._show_menu(pos)
        else:                                             # an empty place: what to put there
            self._clicked_at = self.canvas.mapToScene(self.canvas.viewport().mapFromGlobal(pos))
            self.menu = self.select_menu
            self.select_menu.popup(pos)

    def _on_turn_click(self, kind: str, index: int) -> None:
        if kind:
            self._take(kind, index)
        self.editing.turn()

    def _on_tool_menu(self, pos: QPoint) -> None:
        """A right click while something is drawn or placed."""
        if not self.tool.turns:
            self._on_finish()
            return
        m = self._new_menu()
        for a in (self.act_rotate_r, self.act_rotate_l, self.act_flip):
            m.addAction(a)
        m.addSeparator()
        m.addAction(self.tr("Cancel") + "\tEsc", lambda: self.use_mode("select"))
        m.popup(pos)

    def _new_menu(self) -> QMenu:
        self.menu = m = QMenu(self)
        m.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return m

    def _on_explorer_activated(self, cls: str, name: str) -> None:
        self._select_object(cls, name)
        self.open_properties()

    def _on_explorer_menu(self, cls: str, name: str, pos: QPoint) -> None:
        self._select_object(cls, name)
        self._show_menu(pos)

    def _show_menu(self, pos: QPoint) -> None:
        """What can be done with what is selected: an element, a bus, a group, or data of the tree."""
        v, m = self.canvas, self._new_menu()
        if self.selected is not None or self.selected_bus is not None or self.group is not None:
            m.setDefaultAction(m.addAction(icons.icon("component"), self.tr("Open"), self.open_properties))
        for a in (self.act_connection, self.act_values):
            if a.isEnabled():
                m.addAction(a)
        if v.selected_elems:
            on = m.addAction(self.tr("Enabled"))
            on.setCheckable(True)
            on.setChecked(self.editing.is_enabled())
            on.triggered.connect(self.editing.enable)
        if v.selected_elems or self.selected is not None:
            m.addSeparator()
            for a in (self.act_cut, self.act_copy, self.act_delete, self.act_duplicate):
                m.addAction(a)
        if v.selected_elems or v.selected_buses:
            m.addSeparator()
            for a in (self.act_rotate_r, self.act_rotate_l, self.act_flip):
                m.addAction(a)
            if len(v.selected_elems) + len(v.selected_buses) > 1:
                m.addMenu(self.commands.align)
        if self.act_split.isEnabled():
            m.addSeparator()
            m.addAction(self.act_split)
        m.popup(pos)

    def _draw_action(self, cls: str) -> None:
        """A letter, or the button of the line: draw click after click."""
        if self.placing == cls and not self.tool.whole:
            self.use_mode("select")                           # the button again: leave the tool
        else:
            self.start_drawing(cls)
            self._sync_tools()

    # ------------------------------------------------------ graphical editing
    def _can_place(self, cls: str) -> bool:
        ci = self.ctl.schema.cls(cls) if self.project is not None else None
        if ci is None:
            self._need_circuit()
        elif not ci.properties:
            self.messages.add("warning", f"{cls}: {ci.probe_error}")
        elif self.canvas.locked and (terminal_count(self.ctl.schema, cls) or attaches(self.ctl.schema, cls)):
            self.statusBar().showMessage(self.tr("The drawing is locked: View > Lock unlocks it"), 6000)
        else:
            return True
        return False

    def start_drawing(self, cls: str) -> None:
        """Draw elements of a class click after click."""
        if self._can_place(cls):
            self._begin(cls, "place")
            self.tool.start(cls)
            self._sync_tools()

    def start_place(self, what: str, at: QPointF | None = None) -> None:
        """Something chosen in a menu (a class, or a variant of one).  A component goes with the pointer,
        whole, from ``at``, until a click puts it in its place; a control waits for a click on an element;
        data (a curve, a line code...) is created at once."""
        cls = VARIANTS.get(what, (what,))[0]
        if not self._can_place(cls):
            return
        schema = self.ctl.schema
        if terminal_count(schema, cls) or attaches(schema, cls):
            self._on_pick("", -1)                       # the frame is the one of the new component now
            self._begin(what, "place" if terminal_count(schema, cls) else "attach")
            p = self.canvas.mapToScene(self.canvas.viewport().rect().center()) if at is None else at
            self.tool.carry(what, (p.x(), p.y()))
            self._sync_tools()
            self.sync_actions()
            return
        self.use_mode("select")
        name = self.place_name.text().strip() or None

        def build(ops):
            c, created = ops.create_element(cls, [], name=name)
            return [c], None, (cls, created)

        self.place_name.clear()
        self.ctl.edit(f"New {cls}", build, on_done=lambda info: self._after_define(*info))

    def _begin(self, what: str, mode: str) -> None:
        self.tool.stop()
        self.placing = what
        self.canvas.set_mode(mode)
        self.canvas.setFocus()                          # Enter, Esc and Ctrl+R belong to the drawing now

    def _on_placed(self) -> None:
        """A component is in its place: done, unless Shift was held for another one."""
        if not self.canvas.shift:
            self.use_mode("select")

    def _on_phase_button(self, c: str, on: bool) -> None:
        if not on and not any(self.phase_buttons[p].isChecked() for p in "ABC"):
            self.phase_buttons[c].setChecked(True)                  # an element has one phase at least
        self.side.selection.set_letters("".join(p for p, b in self.phase_buttons.items() if b.isChecked()))
        self.tool.refresh()

    def take_place_options(self) -> tuple[str | None, str, list[str]]:
        """Name, phases ("ABC", "AN"...) and new bus names chosen for the next element; names are used once."""
        name = self.place_name.text().strip() or None
        letters = "".join(c for c, b in self.phase_buttons.items() if b.isChecked())
        buses = [b.strip() for b in self.place_bus.text().split(",") if b.strip()]
        self.place_name.clear()
        self.place_bus.clear()
        return name, letters, buses

    def _on_finish(self) -> None:
        """Enter puts a component in its place.  While drawing, it or a right click ends the sequence of
        lines, or leaves the tool if there is none."""
        if self.tool.turns:
            self.canvas.shift = False
            self.tool.put()
        elif self.placing is not None and not self.tool.end_sequence():
            self.use_mode("select")

    def _sync_tools(self) -> None:
        """Show the tool in use: its button and the mode in the status line."""
        mode = self.canvas.mode
        self.act_select.setChecked(mode == "select")
        self.act_pan.setChecked(mode == "pan")
        for cls, a in self.draw_actions.items():
            a.setChecked(mode == "place" and self.placing == cls and not self.tool.whole)
        self.status.set_mode(self.tr("PAN") if mode == "pan" else (self.placing or self.tr("EDIT")).upper())

    def use_mode(self, mode: str) -> None:
        self._cancel_place()
        self.canvas.set_mode(mode)
        self._sync_tools()

    def _on_pan_tool(self) -> None:
        self.use_mode("select" if self.canvas.mode == "pan" else "pan")

    def _cancel_place(self) -> None:
        self.placing = None
        self.tool.stop()
        self._sync_tools()
        self.sync_actions()
        self.statusBar().clearMessage()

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
        self.show_created(cls, name)
        self.open_properties()
        self.statusBar().showMessage(self.tr("%s.%s created: fill in its values") % (cls, name), 8000)

    def show_created(self, cls: str, name: str) -> None:
        self._select_object(cls, name)
        self.explorer.reveal(cls, name)

    def move_items(self, buses: dict, elems: dict) -> None:
        if self.project is None:
            return
        self.ctl.apply([], self.tr("Move %d item(s)") % (len(buses) + len(elems)), layout=self.scene.drop(buses, elems))

    def _on_group(self, buses: list, elems: list) -> None:
        """Something else is selected on the drawing: by a rectangle, a polygon, Shift or a command."""
        if self.project is None:
            return
        self._take_group(buses, elems)
        if len(buses) + len(elems) > 1:
            self.statusBar().showMessage(self.tr("%d bus(es), %d element(s) selected") % (len(buses), len(elems)), 4000)

    def _take_group(self, buses: list, elems: list) -> None:
        m = self.project.model
        if len(buses) + len(elems) < 2:
            self._on_pick(*(("bus", buses[0]) if buses else ("element", elems[0]) if elems else ("", -1)))
        elif len(elems) == 1 and set(buses) <= set(m.elem_buses[elems[0]]):
            cls, name = m.elem_names[elems[0]].split(".", 1)              # an element with its buses
            self._show_object(cls, name)
            self.explorer.reveal(cls, name)
            self.results.elements.follow(cls, name)
        else:
            self.explorer.clear_current()
            self._show_group()
            self.results.elements.follow()
            self.sync_actions()

    def _show_group(self, cls: str = "") -> None:
        """What the selected elements of a class have in common.  It is read only while the window is there."""
        m, by_class = self.project.model, {}
        for e in self.canvas.selected_elems:
            c, name = m.elem_names[e].split(".", 1)
            by_class.setdefault(c, []).append(name)
        by_class = dict(sorted(by_class.items(), key=lambda x: -len(x[1])))
        cls = next((c for c in (cls, self.group[0] if self.group else "", *by_class) if c in by_class), "")
        group = (cls, tuple(by_class[cls])) if cls else None
        if self.props.current != group:
            self.props.flush()                                       # typed for the previous one: it goes in first
        self.selected = self.selected_bus = None
        self.group = group
        if group is None or not self.props_dock.isVisible():
            self.props.clear(text=self.tr("Only buses are selected: open one of them, or select elements.") if group is None else "")
            return
        ci, rev = self.ctl.schema.cls(cls), self.project.revision

        def show(objects: list, written: set) -> None:
            if self.project is not None and self.project.revision == rev and self.group == group:
                self.props.show_group(ci, cls, {c: len(n) for c, n in by_class.items()}, group[1], objects, written)

        self.ctl.request_group(cls, group[1], lambda: self.group == group, show)

    def export_dialog(self) -> None:
        d = QFileDialog.getExistingDirectory(self, self.tr("Export folder (OpenDSS Save Circuit)"))
        if d:
            self.ctl.export_native(d)

    def import_cables(self) -> None:
        """WireData from a CSV file; OK makes them one undoable edit."""
        self.commit_typed()
        d = CablesDialog(self.ctl.schema.cls(cables.CLASS), {n.lower() for n in self.project.objects.get(cables.CLASS, ())}, self)
        if not d.start():
            d.deleteLater()
            return

        def submit() -> None:
            intents = d.intents()
            d.setEnabled(False)
            self._apply_edits(self.tr("Import %d cable(s)") % len(intents), intents,
                              lambda taken, error: answer(taken, error, len(intents)))

        def answer(taken: bool, error: str, n: int) -> None:
            d.setEnabled(True)
            d.finish(taken, error or self.tr("OpenDSS did not take these cables"))
            if taken:
                self.statusBar().showMessage(self.tr("%d cable(s) imported: tab Project, WireData") % n, 8000)

        d.submitted.connect(submit)
        d.finished.connect(lambda _r: self._sync_choices())             # (it may be another file)
        d.open()

    def choose_cable_file(self) -> None:
        """The cables that the lists have besides the ones of the circuit."""
        if path := cable_file.choose(self, self.tr("File of cables")):
            try:
                cable_file.read(path, self.ctl.schema.cls(cables.CLASS))
            except ValueError as e:
                self.ctl.message.emit("error", str(e))
            self._sync_choices()

    def _sync_choices(self, named=lambda what: what) -> None:
        """What the lines can be made of now.  ``named``: as in ``SelectionPage.set_choices``."""
        if self.project is not None:
            choices = self.project.choices(cable_file.remembered(self.ctl.schema.cls(cables.CLASS)))
            self.props.set_choices(choices)
            self.side.selection.set_choices(choices, named)

    def line_codes(self, name: str = "", new: Arrangement | None = None) -> None:
        """The window that makes a LineCode of the cables of a line.  ``name``: one of the circuit, to begin with, or
        else ``new``."""
        self.commit_typed()

        def show(known) -> None:
            if self.findChildren(LineCodeDialog):
                return                                  # clicked twice while OpenDSS was busy
            d = LineCodeDialog(self.ctl, known, self.ctl.schema.cls(cables.CLASS), self)

            def submit() -> None:
                a, intents = d.arrangement(), d.intents()
                if intents:
                    d.setEnabled(False)
                    self._apply_edits(self.tr("Line code %s") % a.name, intents, lambda taken, error: answer(taken, error, a))
                else:
                    answer(True, "", a)

            def answer(taken: bool, error: str, a) -> None:
                d.setEnabled(True)
                d.finish(taken, error or self.tr("OpenDSS did not take these cables"))
                if taken:
                    page = self.side.selection
                    page.choose_code(a.name)
                    self.statusBar().showMessage(
                        self.tr("The next lines have the LineCode %s: it is in the side bar") % a.name if page.line_code == a.name
                        else self.tr("The LineCode %s is in the circuit, for the lines with %d conductor(s)") % (a.name, len(a.phases)),
                        8000)

            d.submitted.connect(submit)
            d.finished.connect(lambda _r: self._sync_choices())
            d.open()
            if name.lower() in known.geometries and known.geometries[name.lower()][2]:
                d.open_arrangement(known.geometries[name.lower()][0])
            elif new is not None and name.lower() not in known.codes:
                d.begin_with(new)

        self.ctl.request_lines(show)

    def line_geometries(self, name: str = "", then=None) -> None:
        """The geometries of the circuit, all in one undoable edit."""
        self.commit_typed()
        self._open_geometries(name, then)

    def _open_geometries(self, name: str = "", then=None) -> None:
        """``name``: the one to begin with.  ``then``: it gets the name of the one that is there at OK."""
        def show() -> None:
            if self.findChildren(LineGeometryDialog):
                return                                  # clicked twice while OpenDSS was busy
            p = self.project
            of = p.choices().made_of
            made = Counter(m.geometry.lower() for code, *_ in p.codes.values() if (m := of(code)) is not None)
            others = {n.lower() for n in p.objects.get(line_geometry.CLASS, ())} - p.geometries.keys()
            d = LineGeometryDialog(p.geometries, made, others, self)

            def submit() -> None:
                edited = d.edited()
                if not d.changed():
                    answer(True, "")
                    return
                d.setEnabled(False)
                self._apply_edits(self.tr("Line geometries"), lambda ops: line_geometry.changes(
                    ops.s, edited, self.ctl.calculator.calculate), answer, self._tell_stays)

            def answer(taken: bool, error: str) -> None:
                d.setEnabled(True)
                d.finish(taken, error or self.tr("OpenDSS did not take these geometries"))
                if taken and then is not None and d.current is not None and not d.current.blank:
                    then(d.current.arrangement().name)

            d.submitted.connect(submit)
            d.open()
            if name:
                d.show_name(name)

        self.ctl.after_edits(show)

    def _tell_stays(self, stays: list[line_geometry.Stays]) -> None:
        """The lines and the LineCodes that an edit left as they were, and why."""
        if not stays:
            return
        for x in stays:
            self.ctl.message.emit("warning", f"{x.name}: {why(x.why)}")
        self._tell(self.tr("Not changed: %s.") % told(stays))

    def _tell_no_code(self, name: str, reason: line_geometry.Why) -> None:
        """A line was drawn, but its letters have no LineCode of the geometry and the cable of the side bar."""
        text = self.tr("The line %s has no LineCode: %s") % (name, why(reason))
        self.ctl.message.emit("warning", text)
        self._tell(text + ".")

    def _tell(self, text: str) -> None:
        """In the bar above the drawing, with the way to the messages."""
        self.notice.show_text(text, self.tr("Messages"), lambda: self.messages_dock.open())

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
        self.commit_typed()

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

    def bases_dialog(self) -> None:
        """The voltage bases of the open circuit, in one undoable edit, and their colours, which are of the
        user and not of the circuit."""
        self.commit_typed()

        def show(info) -> None:
            d = BasesDialog(info, self.view, self)

            def submit() -> None:
                intents = circuit.changes(info, replace(info.settings, bases=d.bases()))
                if intents:
                    d.setEnabled(False)
                    self._apply_edits(self.tr("Voltage bases"), intents, answer)
                else:
                    answer(True, "")

            def answer(taken: bool, error: str) -> None:
                d.setEnabled(True)
                if taken and (chosen := d.colors()):
                    self.set_view(base_colors=self.view.with_colors(chosen))
                    self.color_mode.setCurrentIndex(COLOR_LEVELS)          # where they are seen
                d.finish(taken, error or self.tr("OpenDSS did not take these voltage bases"))

            d.submitted.connect(submit)
            d.open()

        self.ctl.request_circuit(show)

    def connection_dialog(self) -> None:
        """Buses, phases, wye or delta of the selected element; OK makes them one undoable edit."""
        if self.selected is None:
            return
        self.commit_typed()

        def show(c) -> None:
            d = ConnectionDialog(c, list(self.project.model.bus_names), self.props.choices, self)

            def submit() -> None:
                intents, label = connection.changes(c, d.value), self.tr("Connection of %s.%s") % (c.cls, c.name)
                if not intents and d.code is None:
                    d.finish(True)
                    return
                d.setEnabled(False)
                if c.cls.lower() == "line":
                    values = [(i.prop, i.value) for i in intents] + [("linecode", d.code)] * (d.code is not None)
                    self._apply_edits(label, self._line_edits(c.name, values), answer, self._tell_stays)
                else:
                    self._apply_edits(label, intents, answer)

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
        self.commit_typed()
        self.ctl.save()

    def solve(self) -> None:
        """Solve with the mode of the Simulation tab.  While it calculates, the same key stops it."""
        if self.ctl.study_running:
            self.ctl.cancel_study()
            return
        self.commit_typed()
        spec = self.side.simulation.spec()
        self.ctl.solve() if spec is None else self.ctl.run_study(spec)

    def show_results(self, plot: bool = False) -> None:
        """The results window, or the curves in it; a circuit that changed is solved first."""
        self.commit_typed()
        if self.vmin is None or self.ctl.edits_running:
            self.ctl.stop_recording()                              # (of what is not on the drawing any more)
            self._then = lambda: self.show_results(plot)
            if not self.ctl.study_running:
                self.solve()
            return
        self.results_dock.open(self.results)
        self._with_details(lambda: self.results.turn_to(plot))

    def _with_details(self, then=lambda: None) -> None:
        """The tables and curves of the last solution: a plain Solve reads them only when they are looked at."""
        res = self.ctl.results
        if res is None or "elements" in res:
            then()
        else:
            self.ctl.request_details(lambda: (self._take_details(), then()))

    def undo(self) -> None:
        """The last value typed in the properties, or the last change of the circuit."""
        if self.props.has_pending():
            self.props.undo_typing()
        else:
            self.ctl.undo()

    def commit_typed(self) -> None:
        """What was typed in the properties or in the script goes to the circuit before it is used."""
        self.props.flush()
        self.script.commit()

    def _edit_properties(self, cls: str, name: str | tuple[str, ...], edits: list) -> None:
        """What was typed in the component window, as one undoable edit: of an object, of all those of a
        group, or the name of a bus (of the class "")."""
        made = next((v for p, v, _w in edits if p == MADE), None)            # the geometry and the cable of a line
        typed = [e for e in edits if e[0] != MADE]
        what = [(p or self.tr("Name")) + (f" [w{w}]" if w else "") for p, _v, w in edits]
        names = name if isinstance(name, tuple) else (name,)
        label = (f"{cls} ({len(names)}): " if name is names else self.tr("Bus %s: ") % name if not cls else
                 f"{cls}.{name}." if typed else f"{cls}.{name}: ") + (
            f"{what[0]} = {edits[0][1]}" if len(edits) == len(typed) == 1 else ", ".join(what))

        def answer(ok: bool, error: str) -> None:
            error = "" if ok else error or self.tr("OpenDSS did not take these values")
            of = self.project.named((cls, name)) if ok else (cls, name)
            bus = None if self.selected_bus is None else ("", self.selected_bus)
            if self.props.finished(*of, edits, error, of not in (self.selected, self.group, bus)):
                return
            m = self.project.model                                   # refused after the window went on: back to it
            if name is names:
                self.group = cls, names
                self.canvas.select_group([], [i for n in names if (i := m.elem_index.get(f"{cls}.{n}".lower())) is not None])
            elif cls:
                self.show_created(cls, name)
            else:
                self._on_pick("bus", m.bus_index[name.lower()])
            self.open_properties()

        if cls.lower() == "line":
            self._apply_edits(label, self._line_edits(name, [(p, v) for p, v, _w in typed if p], made,
                                                      [Rename(cls, name, v) for p, v, _w in typed if not p]), answer, self._tell_stays)
        else:
            self._apply_edits(label, [SetProperty(cls, n, p, v, winding=w) if p else Rename(cls, n, v) if cls else RenameBus(n, v)
                                      for n in names for p, v, w in typed], answer)

    def _line_edits(self, name: str | tuple[str, ...], values: list[tuple[str, str]], made: line_geometry.Choice | None = None, more=()):
        """What was typed for one line, or for several: with the LineCodes of their phases, for ``_apply_edits``."""
        found, names = cable_file.remembered(self.ctl.schema.cls(cables.CLASS)), name if isinstance(name, tuple) else (name,)

        def build(ops) -> tuple[list, list]:
            f = line_geometry.edits(ops.s, names, values, made, found, self.ctl.calculator.calculate)
            if f.stays and not f.intents:
                raise PlanError(told(f.stays if name is names else [x._replace(name="") for x in f.stays]))
            return [*f.intents, *more], f.stays

        return build

    def edit_values(self) -> None:
        """The lists or matrices of the selected object, in a table."""
        self.commit_typed()
        if self.selected is not None:
            self._request_table(*self.selected)

    def _request_table(self, cls: str, name: str) -> None:
        self.ctl.request_table(cls, name, self._open_table)

    def _open_table(self, table) -> None:
        if table is not None:
            d = TableDialog(table, self)
            d.accepted_edits.connect(lambda edits: self._save_table(d, edits))
            d.show()

    def _save_table(self, d: TableDialog, edits: list) -> None:
        """One undoable edit; the grid stays open if OpenDSS refuses it."""
        self._apply_edits(self.tr("Values of %s.%s") % (d.table.cls, d.table.name), edits, d.finish)

    def _apply_edits(self, label: str, intents, answer, done=None) -> None:
        """One undoable edit; ``answer(taken, error)`` when OpenDSS took or refused it.  ``intents`` can also be a function
        for the thread of the session, ``build(ops) -> (intents, info)``: then ``done(info)`` comes before the answer."""
        taken, errors = [], []

        def build(ops) -> tuple:
            found, info = intents(ops) if callable(intents) else (intents, None)
            return found, None, info

        def accepted(info) -> None:
            taken.append(True)
            if done is not None:
                done(info)

        def heard(level: str, text: str) -> None:
            if level == "error":
                errors.append(text)

        def end() -> None:
            self._answering -= 1
            self.ctl.message.disconnect(heard)
            answer(bool(taken), errors[-1].removeprefix(label + ": ") if errors else "")

        self._answering += 1
        self.ctl.message.connect(heard)
        if self.ctl.edit(label, build, on_done=accepted, on_end=end) is None:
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

    def _on_message(self, level: str, text: str) -> None:
        """Messages opens by itself when something went wrong, unless the window where it was asked says it."""
        self.messages.add(level, text)
        if level == "error" and not self._answering:
            self.messages_dock.open(activate=False)
        elif level in ("error", "warning") and not self.messages_dock.isVisible():
            self.status.set_unread(True)

    def _on_running(self, on: bool) -> None:
        """While it calculates, Solve is Stop."""
        self.act_solve.setIcon(icons.icon("stop" if on else "solve"))
        self.act_solve.setText(self.tr("&Stop") if on else self.tr("&Solve"))
        self.act_solve.setToolTip(self.tr("Stop the calculation (F2)") if on else self.tr("Solve (F2)"))

    def _on_finished(self, ok: bool) -> None:
        self._on_running(False)
        if not ok:
            self._then = None                                      # stopped or failed: nothing to show
            self.results.elements.go_on()

    def _on_schema(self, schema) -> None:
        self.library.set_schema(schema)
        self.explorer.set_schema(schema)
        fill_menu(self.library_menu, schema, self.start_place, self.all_classes)
        draw_menu(self.library_menu, self.draw_actions)
        fill_menu(self.select_menu, schema, lambda what: self.start_place(what, self._clicked_at), self.all_classes)
        self.script.set_catalog(self.ctl.catalog)

    def _on_project(self, p: LoadedProject) -> None:
        self.project = p
        self.vmin = self.vmax = self.loading_branch = None
        self.tool.reset()
        if self.placing is not None:
            self.use_mode("select")
        self.selected = self.selected_bus = self.group = None
        self.results.elements.show_values(None)
        self.canvas.set_selection()
        self.editing.forget()
        self.act_lock.setChecked(False)
        self.canvas.locked = False
        self.scene.load(p.model, p.layout, unit=p.unit)
        self._apply_labels()
        self.canvas.fit(1.0)
        self.explorer.set_objects(p.objects)
        self.props.set_objects(p.objects)
        self._sync_choices(None)
        self.props.discard()                            # typed for the circuit that was open
        self.props.clear()
        self.script.set_document(p.doc)
        self.notice.hide()
        self.ctl.request_options(self.side.simulation.show_script)
        self.sync_actions()
        self.color_mode.setCurrentIndex(self._plain_color())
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
        if p.renamed:
            self.selected, self.group = p.named(self.selected), p.named(self.group)
            self.selected_bus = None if self.selected_bus is None else p.named(("", self.selected_bus))[1]
            self.props.follow(p.named)
        old, buses, elems = self.scene.model, self.canvas.selected_buses, self.canvas.selected_elems
        same_texts = same_circuit and p.model is old
        if p.model is not old:                                # the same buses and elements, in the new model
            buses, elems = ([k for i in here if (k := new.get(p.renamed.get(low := names[i].lower(), low))) is not None]
                            for here, names, new in ((buses, old.bus_names, p.model.bus_index),
                                                     (elems, old.elem_names, p.model.elem_index)))
            self.canvas.set_selection()
        self.scene.load(p.model, p.layout, keep_view=True, unit=p.unit)
        if p.model is not old:
            self.canvas.set_selection(buses, elems)
        self.canvas.restore_view(view)
        if not same_texts:
            self._apply_labels()
        self.tool.model_changed()
        if not same_circuit:
            self.explorer.set_objects(p.objects)
            if p.renamed and self.selected is not None:
                self.explorer.reveal(*self.selected)
            self.props.set_objects(p.objects)
            self._sync_choices(p.named)
            self.script.set_document(p.doc)
            self.ctl.request_options(self.side.simulation.show_script)
        if not same_circuit:
            self.color_mode.setCurrentIndex(self._plain_color())
        self._apply_coloring()
        if not same_circuit:
            self._refresh_selected()

    def _refresh_selected(self) -> None:
        """Show the current values of what is selected, if it still exists."""
        p = self.project
        if self.selected is not None:
            cls, name = self.selected
            if name.lower() in (n.lower() for n in p.objects.get(cls, [])):
                self._show_object(cls, name)
            else:
                self._on_pick("", -1)
        elif self.selected_bus is not None:
            j = p.model.bus_index.get(self.selected_bus.lower())
            self._on_pick("", -1) if j is None else self._show_bus(j)
        elif self.group is not None:
            self._take_group(self.canvas.selected_buses, self.canvas.selected_elems)
        else:
            self.sync_actions()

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
        self.sync_actions()

    def _update_title(self) -> None:
        self.setWindowTitle(f"dssdraw - [{self.project.master.name}]" if self.project else "dssdraw")
        self.status.set_modified(self.dirty)

    def _on_solved(self, res: dict) -> None:
        m = self.project.model
        self.vmin, self.vmax = mapping.bus_vpu(m, res["node_names"], res["node_vpu"], res["no_base"])
        self._tell_bases(res)
        self.loading_branch = mapping.per_branch(m, res["pd_names"], res["pd_loading"])
        self.flow_branch = mapping.per_branch(m, res["pd_names"], res["pd_p1"])
        self._take_details()
        self.powers = None                              # of the loads and sources: read when they are shown
        self._apply_labels()
        if self.color_mode.currentIndex() == COLOR_BLACK:       # (the colours of the voltage levels were asked for)
            self.color_mode.setCurrentIndex(COLOR_VOLTAGE)
        else:
            self._apply_coloring()
        self._refresh_selected()                        # operating values, bus voltage
        if not res["converged"]:
            self.messages_dock.open(activate=False)
        then, self._then = self._then, None
        if then is not None:
            then()
        elif self.results_dock.isVisible():
            self._with_details()

    def _take_details(self) -> None:
        res, m = self.ctl.results, self.project.model
        el, seq = res.get("elements"), res.get("sequence")
        self.losses_branch = mapping.per_branch(m, el["names"], el["loss_kw"]) if el and "names" in el else None
        self.vuf = None
        if seq and "names" in seq:
            v1 = mapping.per_bus(m, seq["names"], np.asarray(seq["v1"]))
            v2 = mapping.per_bus(m, seq["names"], np.asarray(seq["v2"]))
            self.vuf, self.vuf_band = mapping.unbalance_band(v1, v2)
        self.results.show_results(res, m, self.vmin, self.vmax, self.vuf)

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
            self.notice.show_text(text, self.tr("Voltage bases..."), self.bases_dialog)
            self.messages.add("warning", text)

    def _on_color_mode(self, mode: int) -> None:
        if mode in (COLOR_BLACK, COLOR_LEVELS) and self.view.by_level != (mode == COLOR_LEVELS):
            self.set_view(by_level=mode == COLOR_LEVELS)
        self._apply_coloring()

    def _apply_coloring(self) -> None:
        mode = self.color_mode.currentIndex()
        if self.project is None:
            return
        if mode in (COLOR_LOSSES, COLOR_UNBALANCE) and self.ctl.results is not None and "elements" not in self.ctl.results:
            self._with_details(self._apply_coloring)
            return
        if mode == COLOR_VOLTAGE and self.vmin is not None and self.ctl.results:
            self.scene.overlay_voltage(mapping.voltage_band(self.vmin, self.vmax, self.ctl.results["limits"]))
        elif mode == COLOR_LOADING and self.loading_branch is not None:
            self.scene.overlay_loading(mapping.loading_band(self.loading_branch))
        elif mode == COLOR_FLOW and self.flow_branch is not None and self.vmin is not None:
            self.scene.overlay_flow(self.flow_branch)
        elif mode == COLOR_LOSSES and self.losses_branch is not None and self.vmin is not None:
            self.scene.overlay_bands(mapping.relative_band(self.losses_branch))
        elif mode == COLOR_UNBALANCE and self.vuf is not None and self.vmin is not None:
            self.scene.overlay_bands(mapping.branch_from_bus2(self.project.model, self.vuf_band), self.vuf_band)
        else:
            self.scene.clear_overlay()

    def _on_label_mode(self, index: int) -> None:
        settings.store().setValue("labels", LABELS[index])
        if LABELS[index] == "values" and self.vmin is None:
            self.statusBar().showMessage(self.tr("The values appear after Solve (F2)"), 5000)
        self._apply_labels()

    def _apply_labels(self) -> None:
        """The texts beside the buses and elements, as chosen in the side bar."""
        if self.project is None:
            return
        m, net, marks = self.project.model, self.scene.net, self.scene.marks
        mode = LABELS[self.label_mode.currentIndex()]
        if mode == "names":
            net.set_labels(m.bus_names, labels.element_names(m, marks), marks)
        elif mode == "values" and self.vmin is not None and self.ctl.results is not None:
            net.set_labels(labels.bus_values(self.vmin, self.vmax), labels.element_values(m, *self._flows()), values=True)
        elif mode == "none":
            net.set_labels(None, None)
        else:
            net.set_labels(None, marks)

    def _flows(self) -> tuple[dict, dict, dict]:
        """kW, kvar and loading by element, in small letters.  The powers of the loads and sources
        are read when they are to be shown for the first time."""
        res = self.ctl.results
        if self.powers is None:
            names = [n.lower() for n in res["pd_names"]]
            self.powers = tuple(dict(zip(names, res[k].tolist())) for k in ("pd_p1", "pd_q1", "pd_loading"))
            self.ctl.request_powers(self._on_powers)
        return self.powers

    def _on_powers(self, kw: dict) -> None:
        self.powers[0].update({n.lower(): p for n, p in kw.items()})
        if LABELS[self.label_mode.currentIndex()] == "values":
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
            self._show_bus(index)
            self.results.elements.follow(BUS, self.selected_bus)
        else:
            self.selected = self.selected_bus = self.group = None
            self.canvas.set_selection()
            self.explorer.clear_current()
            self.props.clear()
            self.results.elements.follow()
        self.sync_actions()

    def _select_object(self, cls: str, name: str) -> None:
        """Only this one: on the drawing, if it is there, and in the properties."""
        if self.project is None:
            return
        elem = self.project.model.elem_index.get(f"{cls}.{name}".lower())
        self.canvas.set_selection([], [] if elem is None else [elem])
        self._show_object(cls, name)
        self.results.elements.follow(cls, name)

    def _show_bus(self, j: int) -> None:
        """Its voltages and what is connected to it."""
        p = self.project
        self.selected, self.selected_bus, self.group = None, p.model.bus_names[j], None
        self.props.show_node(p.model, j, {} if self.vmin is None else mapping.node_voltages(p.model, j, self.ctl.results))
        self.sync_actions()

    def _show_object(self, cls: str, name: str) -> None:
        """Its properties, whatever else is selected."""
        p = self.project
        if self.props.current != (cls, name):
            self.props.flush()                                       # typed for the previous one: it goes in first
        self.selected, self.selected_bus, self.group = (cls, name), None, None
        self.sync_actions()
        ci = self.ctl.schema.cls(cls) if self.ctl.schema else None
        rev = p.revision

        def show(defined, operating, *about):
            if self.project is None or self.project.revision != rev or self.selected != (cls, name):
                return                                         # a newer change will refresh, or it is not selected now
            self.props.show_object(ci, cls, name, defined, operating, *about)

        self.ctl.request_properties(cls, name, show)

    def _on_hover(self, kind: str, index: int, pos) -> None:
        """Say in the status line what the pointer is over."""
        text = "" if self.project is None or not kind else self.tr("Drag this terminal to another bus to reconnect it") \
            if kind == "handle" else self._about_bus(index) if kind == "bus" else self._about_element(index)
        self.status.show_over(text)
        if self.view.tips and text:
            QToolTip.showText(pos, text, self.canvas)
        else:
            QToolTip.hideText()

    def _about_bus(self, j: int) -> str:
        m = self.project.model
        kv = m.bus_kv[j]
        text = self.tr("Bus %s: ") % m.bus_names[j] + (f"{kv:.4g} kV" if kv > 0 else self.tr("no voltage base"))
        if self.vmin is not None and not np.isnan(self.vmin[j]):
            text += ", " + labels.bus_values(self.vmin[j:j + 1], self.vmax[j:j + 1])[0]
        return text

    def _about_element(self, i: int) -> str:
        """Its power after Solve; before it, where it is connected."""
        m = self.project.model
        name = m.elem_names[i]
        if self.vmin is not None and self.ctl.results is not None:
            value = labels.element_value(m, i, *self._flows())
            if value:
                return f"{name}: {value}"
        return f"{name}: " + ", ".join(m.elem_specs[i]) if m.elem_specs[i] else name

    # --------------------------------------------------------------- close
    def showEvent(self, event) -> None:
        theme.frame(self)
        super().showEvent(event)

    def _confirm_discard(self) -> bool:
        self.commit_typed()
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
        if self._closed:                                # Qt may ask again
            return super().closeEvent(event)
        if not self._confirm_discard():
            event.ignore()
            return
        self._closed = True
        for w in self.windows:
            w.save()
        settings.store().setValue("side/width", self.side_dock.width() or WIDTH)
        settings.store().setValue("side/shown", not self.side_dock.isHidden())
        QGuiApplication.instance().applicationStateChanged.disconnect(self._on_app_state)
        self.ctl.shutdown()
        super().closeEvent(event)
