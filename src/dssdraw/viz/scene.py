"""Build the diagram scene from the circuit model."""

from __future__ import annotations

import math

import numpy as np
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QGraphicsScene

from ..layout.coords import display_positions

LAYOUT = 3          # position from the project sidecar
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


FREE_MARGIN = 10.0     # free area around the circuit, in circuit sizes (room to pan and draw)


class CircuitScene(QGraphicsScene):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.model: CircuitModel | None = None
        self.net = NetworkItem()
        self.sel = SelectionItem()
        self.marker = SelectionItem()
        self.addItem(self.net)
        self.addItem(self.sel)
        self.addItem(self.marker)
        self.px = self.py = np.empty(0)
        self.pos_kind = np.empty(0, np.int8)
        self.grid_step = 1.0

    def load(self, model: CircuitModel, overrides: dict[str, tuple[float, float]] | None = None,
             keep_view: bool = False) -> None:
        """``overrides``: sidecar positions (bus -> (x, y), y up) placed over the computed ones.
        ``keep_view``: a new revision of the same circuit; the grid stays the same and the
        free area only grows, so nothing moves on the screen."""
        self.model = model
        x, y, kind = display_positions(model)
        for bus, (ox, oy) in (overrides or {}).items():
            j = model.bus_index.get(bus)
            if j is not None:
                x[j], y[j], kind[j] = ox, oy, LAYOUT
        self.px, self.py, self.pos_kind = x, -y, kind            # scene y grows downwards
        self._rebuild_geometry()
        self.sel.set_selection([], [])
        r = self.net.boundingRect()
        size = max(r.width(), r.height())
        m = FREE_MARGIN * size
        area = r.adjusted(-m, -m, m, m)
        if keep_view:
            inner = self.sceneRect()
            grown = r.adjusted(-2 * size, -2 * size, 2 * size, 2 * size)
            area = inner if inner.contains(grown) else inner.united(area)
        else:
            self.grid_step = 10.0 ** math.floor(math.log10(max(size, 1e-9) / 40.0))
        self.setSceneRect(area)

    def move_buses(self, updates: dict[int, tuple[float, float]]) -> None:
        """Preview a move (scene coordinates) without reloading the model."""
        for j, (sx, sy) in updates.items():
            self.px[j], self.py[j] = sx, sy
        self._rebuild_geometry()

    def _rebuild_geometry(self) -> None:
        model = self.model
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

    # --------------------------------------------------------------- overlays
    def clear_overlay(self) -> None:
        self.net.set_overlay(None, None)

    def overlay_voltage(self, bands_bus: np.ndarray) -> None:
        br = mapping.branch_from_bus2(self.model, bands_bus)
        self.net.set_overlay([BAND_COLORS[int(b)] for b in br.tolist()],
                             [BAND_COLORS[int(b)] for b in bands_bus.tolist()])

    def overlay_loading(self, bands_branch: np.ndarray) -> None:
        self.net.set_overlay([LOAD_COLORS[int(b)] for b in bands_branch.tolist()], None)

    def overlay_flow(self, p_branch: np.ndarray) -> None:
        """Thickness ~ |P|, arrows in the direction of active power at terminal 1."""
        colors = [QColor("#3d5a80") if np.isfinite(p) else QColor("#c9c9c9") for p in p_branch.tolist()]
        arrows = np.sign(np.nan_to_num(p_branch)).astype(np.int8)
        self.net.set_overlay(colors, None, mapping.flow_widths(p_branch), arrows)

    def overlay_bands(self, bands_branch: np.ndarray, bands_bus: np.ndarray | None = None) -> None:
        self.net.set_overlay([LOAD_COLORS[int(b)] for b in bands_branch.tolist()],
                             None if bands_bus is None else [LOAD_COLORS[int(b)] for b in bands_bus.tolist()])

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

    def select_many(self, buses: list[int], branches: list[int]) -> None:
        segs = [(self.px[self.model.branch_b1[k]], self.py[self.model.branch_b1[k]],
                 self.px[self.model.branch_b2[k]], self.py[self.model.branch_b2[k]]) for k in branches]
        self.sel.set_selection(segs, [(self.px[j], self.py[j]) for j in buses])

    def buses_in(self, x0: float, y0: float, x1: float, y1: float) -> list[int]:
        lo_x, hi_x, lo_y, hi_y = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
        return np.flatnonzero((self.px >= lo_x) & (self.px <= hi_x) & (self.py >= lo_y) & (self.py <= hi_y)).tolist()

    def set_marker(self, pos: tuple[float, float] | None) -> None:
        """Temporary marker (first terminal of a two-click placement)."""
        self.marker.set_selection([], [] if pos is None else [pos])
