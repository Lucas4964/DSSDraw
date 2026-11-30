"""Main window: canvas in the centre, docks around it, one toolbar."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PyQt6.QtCore import QSettings, Qt
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import (QComboBox, QDockWidget, QFileDialog, QLabel, QMainWindow, QProgressBar,
                             QTabWidget, QToolBar, QToolTip)

from ..results import mapping
from ..viz.canvas import CanvasView
from ..viz.scene import CircuitScene
from .controller import LoadedProject, ProjectController
from .panels import ConsolePanel, ExplorerPanel, LibraryPanel, MessagesPanel, PropertyPanel, ResultsPanel

COLOR_LEVELS, COLOR_VOLTAGE, COLOR_LOADING = 0, 1, 2


class MainWindow(QMainWindow):
    def __init__(self, controller: ProjectController | None = None):
        super().__init__()
        self.setWindowTitle("dssdraw - OpenDSS")
        self.resize(1500, 900)
        self.ctl = controller or ProjectController(self)
        self.project: LoadedProject | None = None
        self.vmin = self.vmax = None
        self.loading_branch = None

        self.scene = CircuitScene(self)
        self.canvas = CanvasView(self.scene, self)
        self.setCentralWidget(self.canvas)

        self.library = LibraryPanel()
        self.explorer = ExplorerPanel()
        self.props = PropertyPanel()
        self.console = ConsolePanel()
        self.messages = MessagesPanel()
        self.results = ResultsPanel()
        left = self._dock(self.tr("Library"), self.library, Qt.DockWidgetArea.LeftDockWidgetArea)
        self._dock(self.tr("Explorer"), self.explorer, Qt.DockWidgetArea.LeftDockWidgetArea)
        right = self._dock(self.tr("Properties"), self.props, Qt.DockWidgetArea.RightDockWidgetArea)
        bottom = QTabWidget()
        bottom.addTab(self.messages, self.tr("Messages"))
        bottom.addTab(self.console, self.tr("Console"))
        bottom.addTab(self.results, self.tr("Results"))
        self.bottom_tabs = bottom
        out = self._dock(self.tr("Output"), bottom, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.resizeDocks([left, right], [260, 460], Qt.Orientation.Horizontal)
        self.resizeDocks([out], [220], Qt.Orientation.Vertical)

        self._toolbar()
        self.status_engine = QLabel()
        self.progress = QProgressBar(maximumWidth=160, maximum=0)
        self.progress.hide()
        self.statusBar().addPermanentWidget(self.progress)
        self.statusBar().addPermanentWidget(self.status_engine)

        c = self.ctl
        c.schema_ready.connect(self._on_schema)
        c.project_loaded.connect(self._on_project)
        c.solved.connect(self._on_solved)
        c.message.connect(self.messages.add)
        c.busy.connect(self._on_busy)
        self.canvas.picked.connect(self._on_pick)
        self.canvas.hovered.connect(self._on_hover)
        self.explorer.object_selected.connect(self._select_object)
        self.console.submitted.connect(lambda line: c.console(line, self.console.show_result))

    # ----------------------------------------------------------- building
    def _dock(self, title: str, widget, area) -> QDockWidget:
        d = QDockWidget(title, self)
        d.setObjectName(title)
        d.setWidget(widget)
        self.addDockWidget(area, d)
        return d

    def _toolbar(self) -> None:
        tb = QToolBar(self.tr("Main"), self)
        tb.setObjectName("main-toolbar")
        tb.setMovable(False)
        self.addToolBar(tb)
        self.act_open = QAction(self.tr("Open..."), self, shortcut=QKeySequence.StandardKey.Open,
                                triggered=self.open_dialog)
        self.act_solve = QAction(self.tr("Solve"), self, shortcut=QKeySequence("F5"), triggered=self.ctl.solve)
        self.act_fit = QAction(self.tr("Fit"), self, shortcut=QKeySequence("F"), triggered=self.canvas.fit)
        for a in (self.act_open, self.act_solve, self.act_fit):
            tb.addAction(a)
        tb.addSeparator()
        tb.addWidget(QLabel(self.tr(" Color: ")))
        self.color_mode = QComboBox()
        self.color_mode.addItems([self.tr("Voltage level (kV base)"), self.tr("Voltage (results)"),
                                  self.tr("Loading (results)")])
        self.color_mode.currentIndexChanged.connect(self._apply_coloring)
        tb.addWidget(self.color_mode)
        self.act_solve.setEnabled(False)

    # ------------------------------------------------------------- actions
    def open_dialog(self) -> None:
        last = QSettings("dssdraw", "dssdraw").value("last_dir", "")
        path, _ = QFileDialog.getOpenFileName(self, self.tr("Open OpenDSS master file"), last,
                                              self.tr("OpenDSS scripts (*.dss *.DSS);;All files (*)"))
        if path:
            QSettings("dssdraw", "dssdraw").setValue("last_dir", str(Path(path).parent))
            self.ctl.open(path)

    # ------------------------------------------------------------- signals
    def _on_busy(self, on: bool, text: str) -> None:
        self.progress.setVisible(on)
        if on:
            self.statusBar().showMessage(text + "...")
        else:
            self.statusBar().clearMessage()

    def _on_schema(self, schema) -> None:
        self.library.set_schema(schema)
        self.status_engine.setText(schema.engine_version.split(";")[0])

    def _on_project(self, p: LoadedProject) -> None:
        self.project = p
        self.vmin = self.vmax = self.loading_branch = None
        self.scene.load(p.model)
        self.canvas.fit()
        self.explorer.set_objects(p.objects)
        self.props.clear_object()
        self.act_solve.setEnabled(True)
        self.color_mode.setCurrentIndex(COLOR_LEVELS)
        self.setWindowTitle(f"dssdraw - {p.master}")
        self._apply_coloring()

    def _on_solved(self, res: dict) -> None:
        m = self.project.model
        self.vmin, self.vmax = mapping.bus_vpu(m, res["node_names"], res["node_vpu"])
        self.loading_branch = mapping.per_branch(m, res["pd_names"], res["pd_loading"])
        self.results.show_results(res, m.bus_names, self.vmin, self.vmax)
        if self.color_mode.currentIndex() == COLOR_LEVELS:
            self.color_mode.setCurrentIndex(COLOR_VOLTAGE)
        else:
            self._apply_coloring()

    def _apply_coloring(self) -> None:
        mode = self.color_mode.currentIndex()
        if self.project is None:
            return
        if mode == COLOR_VOLTAGE and self.vmin is not None:
            bands = mapping.voltage_band(self.vmin, self.vmax, self.ctl.results["limits"])
            self.scene.overlay_voltage(bands)
        elif mode == COLOR_LOADING and self.loading_branch is not None:
            self.scene.overlay_loading(mapping.loading_band(self.loading_branch))
        else:
            self.scene.clear_overlay()

    # ----------------------------------------------------------- selection
    def _on_pick(self, kind: str, index: int) -> None:
        p = self.project
        if p is None:
            return
        if kind == "branch":
            elem = int(p.model.branch_elem[index])
            cls, name = p.model.elem_names[elem].split(".", 1)
            self._select_object(cls, name)
            self.explorer.reveal(cls, name)
        elif kind == "bus":
            self.scene.select_bus(index)
            self.props.clear_object()
            bus = p.model.bus_names[index]
            here = [p.model.elem_names[e] for e in p.model.elements_at_bus(index)]
            self.props.title.setText(f"Bus {bus}")
            info = f"kV base {p.model.bus_kvbase[index]:.4g}, nodes {p.model.bus_nodes[index]}"
            if self.vmin is not None and not np.isnan(self.vmin[index]):
                info += f", V {self.vmin[index]:.4f}-{self.vmax[index]:.4f} pu"
            self.props.where.setText(info + "\n" + ", ".join(here[:30]))
        else:
            self.scene.select_element(None)

    def _select_object(self, cls: str, name: str) -> None:
        p = self.project
        if p is None:
            return
        ci = self.ctl.schema.cls(cls) if self.ctl.schema else None
        defined = self.ctl.defined_properties(cls, name)
        operating = self.ctl.operating_properties(cls, name)
        locs = [p.doc.location(p.doc.statements[i]) for i in p.prov.statements_of(cls, name)]
        self.props.show_object(ci, cls, name, defined, operating, locs)
        elem = p.model.elem_index.get(f"{cls}.{name}".lower())
        self.scene.select_element(elem)

    def _on_hover(self, kind: str, index: int, pos) -> None:
        p = self.project
        if p is None:
            return
        if kind == "bus":
            text = p.model.bus_names[index]
            if self.vmin is not None and not np.isnan(self.vmin[index]):
                text += f"\nV min {self.vmin[index]:.4f} pu / max {self.vmax[index]:.4f} pu"
        else:
            elem = int(p.model.branch_elem[index])
            text = p.model.elem_names[elem]
            if self.loading_branch is not None and not np.isnan(self.loading_branch[index]):
                text += f"\nLoading {self.loading_branch[index]:.1f} % of NormAmps"
        QToolTip.showText(pos, text, self.canvas)

    def closeEvent(self, event) -> None:
        self.ctl.shutdown()
        super().closeEvent(event)
