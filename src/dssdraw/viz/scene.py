"""Build the diagram scene from the circuit model."""

from __future__ import annotations

import numpy as np
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QGraphicsScene

from ..layout.coords import display_positions
from ..model.circuit import CircuitModel
from ..results import mapping
from .network import (S_DISABLED, S_LINE, S_OPEN, S_SERIES, S_XFMR, WIDTH_BY_PHASES, NetworkItem,
                      SelectionItem, kv_palette)

_XFMR = {"transformer", "autotrans", "gictransformer"}
_LOADS = {"load"}
_GEN = {"generator", "pvsystem", "storage", "windgen", "indmach012", "vsconverter", "generic5"}
_SHUNT_PD = {"capacitor", "reactor"}

BAND_COLORS = {
    mapping.UNKNOWN: QColor("#c9c9c9"), mapping.NORMAL: QColor("#2a9d8f"), mapping.LOW: QColor("#e9a03b"),
    mapping.LOW_EMERG: QColor("#d62828"), mapping.HIGH: QColor("#5e60ce"), mapping.HIGH_EMERG: QColor("#7209b7"),
}
LOAD_COLORS = {
    mapping.UNKNOWN: QColor("#c9c9c9"), mapping.LOAD_OK: QColor("#2a9d8f"),
    mapping.LOAD_WARN: QColor("#e9a03b"), mapping.LOAD_OVER: QColor("#d62828"),
}


class CircuitScene(QGraphicsScene):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.model: CircuitModel | None = None
        self.net = NetworkItem()
        self.sel = SelectionItem()
        self.addItem(self.net)
        self.addItem(self.sel)
        self.px = self.py = np.empty(0)
        self.pos_kind = np.empty(0, np.int8)

    def load(self, model: CircuitModel) -> None:
        self.model = model
        x, y, kind = display_positions(model)
        self.px, self.py, self.pos_kind = x, -y, kind            # scene y grows downwards
        b1, b2, be = model.branch_b1, model.branch_b2, model.branch_elem
        style = np.full(len(be), S_LINE, dtype=np.int8)
        width = np.empty(len(be))
        colors: list[QColor] = []
        for k, e in enumerate(be.tolist()):
            cls = model.elem_class[e].lower()
            if not model.elem_enabled[e]:
                style[k] = S_DISABLED
            elif model.elem_open[e]:
                style[k] = S_OPEN
            elif cls in _XFMR:
                style[k] = S_XFMR
            elif cls != "line":
                style[k] = S_SERIES
            width[k] = WIDTH_BY_PHASES.get(int(model.elem_phases[e]), 2.4)
            colors.append(kv_palette(float(model.bus_kvbase[b1[k]]) if len(model.bus_kvbase) else 0.0))
        se, sb = model.shunt_elem, model.shunt_bus
        skind = np.array([0 if model.elem_class[e].lower() in _LOADS else
                          1 if model.elem_class[e].lower() in _GEN else
                          2 if model.elem_class[e].lower() in _SHUNT_PD else 3 for e in se.tolist()], dtype=np.int8)
        self.net.set_geometry(self.px[b1], self.py[b1], self.px[b2], self.py[b2], style, width, colors,
                              self.px, self.py, self.px[sb] if len(sb) else [], self.py[sb] if len(sb) else [],
                              skind)
        self.sel.set_selection([], [])
        self.setSceneRect(self.net.boundingRect())

    # --------------------------------------------------------------- overlays
    def clear_overlay(self) -> None:
        self.net.set_overlay(None, None)

    def overlay_voltage(self, bands_bus: np.ndarray) -> None:
        br = mapping.branch_from_bus2(self.model, bands_bus)
        self.net.set_overlay([BAND_COLORS[int(b)] for b in br.tolist()],
                             [BAND_COLORS[int(b)] for b in bands_bus.tolist()])

    def overlay_loading(self, bands_branch: np.ndarray) -> None:
        self.net.set_overlay([LOAD_COLORS[int(b)] for b in bands_branch.tolist()], None)

    # -------------------------------------------------------------- selection
    def select_element(self, elem: int | None) -> None:
        m = self.model
        if m is None or elem is None:
            self.sel.set_selection([], [])
            return
        segs = [(self.px[a], self.py[a], self.px[b], self.py[b])
                for k, (a, b) in enumerate(zip(m.branch_b1.tolist(), m.branch_b2.tolist()))
                if m.branch_elem[k] == elem]
        pts = [(self.px[j], self.py[j]) for j in m.elem_buses[elem] if j >= 0] if not segs else []
        self.sel.set_selection(segs, pts)

    def select_bus(self, bus: int | None) -> None:
        self.sel.set_selection([], [] if bus is None else [(self.px[bus], self.py[bus])])
