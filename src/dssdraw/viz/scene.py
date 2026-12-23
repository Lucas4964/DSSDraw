"""The diagram scene: positions of buses and element symbols, overlays, selection.

Scene coordinates are the layout's with y growing downwards."""

from __future__ import annotations

import numpy as np
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QGraphicsScene

from ..layout.coords import STORED, display_positions
from ..layout.elements import Placement, grid_step, place, place_attached, series_axis, series_size, shunt_size, typical_unit
from ..layout.turn import Turn, turn
from ..model.circuit import ATTACHED, LINE, SERIES, SHUNT, CircuitModel
from ..results import mapping
from .ghost import GhostItem
from .handles import HandleItem
from .labels import phase_marks
from .network import FrameItem, NetworkItem, rgba

GREY = rgba("#c9c9c9")
BAND_COLORS = {
    mapping.UNKNOWN: GREY, mapping.NORMAL: rgba("#2a9d8f"), mapping.LOW: rgba("#e9a03b"),
    mapping.LOW_EMERG: rgba("#d62828"), mapping.HIGH: rgba("#5e60ce"), mapping.HIGH_EMERG: rgba("#7209b7"),
}
LOAD_COLORS = {
    mapping.UNKNOWN: GREY, mapping.LOAD_OK: rgba("#2a9d8f"),
    mapping.LOAD_WARN: rgba("#e9a03b"), mapping.LOAD_OVER: rgba("#d62828"),
}

FREE_MARGIN = 5.0      # free area around the circuit, in circuit sizes (room to pan and draw)


def _colors(table: dict[int, int], bands: np.ndarray) -> np.ndarray:
    lut = np.full(max(table) + 2, GREY, np.uint32)              # index -1 (unknown) wraps to the last entry
    for band, color in table.items():
        lut[band] = color
    return lut[np.asarray(bands, np.int64)]


class CircuitScene(QGraphicsScene):
    moved = pyqtSignal()                                       # something is at another place

    def __init__(self, parent=None):
        super().__init__(parent)
        self.model: CircuitModel | None = None
        self.net = NetworkItem()
        self.sel = FrameItem(self.net, z=2)
        self.ghost = GhostItem(self.net, z=5, alpha=235)           # what a click would create
        self.provisional = GhostItem(self.net, z=4, alpha=170)     # sent to the engine, not confirmed yet
        self.handles = HandleItem(self.net)
        for it in (self.net, self.sel, self.ghost, self.provisional, self.handles):
            self.addItem(it)
        for it in (self.net, self.handles, self.ghost, self.provisional):
            self.sceneRectChanged.connect(it.set_area)
        self.px = self.py = np.empty(0)
        self.pos_kind = np.empty(0, np.int8)
        self.sym: Placement | None = None                         # y up, like the layout
        self.grid_step = 1.0
        self.unit = 1.0
        self.marks: list[str] = []                                # the phases of each element, "" for the three

    # ------------------------------------------------------------- positions
    def load(self, model: CircuitModel, overrides: dict[str, tuple[float, float]] | None = None,
             keep_view: bool = False, unit: float | None = None) -> None:
        """``overrides``: sidecar positions (key -> (x, y[, degrees]), y up) placed over the computed ones.
        ``keep_view``: a new revision of the same circuit; the free area only grows, so
        nothing moves on the screen.  ``unit``: typical length of a line, which gives the grid
        and the size of the symbols."""
        if model is not self.model:
            self.model = model
            self._computed = display_positions(model)
            self.sel.set_items([], [])
            self.handles.set_element(None)
            self.net.set_model(model)
            self.net.set_labels(None, None)                       # (the texts of the other one)
            self.marks = phase_marks(model)
        self.unit = unit = unit or typical_unit(model, self._computed[0], self._computed[1])
        self.grid_step = self.net.step = grid_step(unit)
        x, y, kind = (a.copy() for a in self._computed)
        self.overrides = overrides or {}
        for key, pos in self.overrides.items():
            j = model.bus_index.get(key)
            if j is not None:
                x[j], y[j], kind[j] = pos[0], pos[1], STORED
        self.px, self.py, self.pos_kind = x, -y, kind
        self.sym = place(model, x, y, unit, self.overrides)
        self._show()
        r = self.net.extent
        size = max(r.width(), r.height())
        m = FREE_MARGIN * size
        area = r.adjusted(-m, -m, m, m)
        if keep_view:
            inner = self.sceneRect()
            grown = r.adjusted(-2 * size, -2 * size, 2 * size, 2 * size)
            area = inner if inner.contains(grown) else inner.united(area)
        if area != self.sceneRect():
            self.setSceneRect(area)

    def _show(self, dragging: bool = False) -> None:
        s = self.sym
        self.net.set_positions(self.px, self.py, s.x, -s.y, s.size, -s.angle, dragging)
        self.sel.refresh()
        self.moved.emit()

    def preview_move(self, buses: dict[int, tuple[float, float]], elems: dict[int, tuple[float, float]]) -> None:
        """Move buses and symbols (scene coordinates) without a transaction.  Elements
        that are not in ``elems`` stay where they are; what sits on a line, and the
        controls beside a moved element, follow."""
        m, s = self.model, self.sym
        for j, (x, y) in buses.items():
            self.px[j], self.py[j] = x, y
        for e, (x, y) in elems.items():
            s.x[e], s.y[e] = x, -y
        by = -self.py
        ends = m.elem_ends
        moved = np.zeros(m.n_buses + 1, bool)
        moved[list(buses)] = True
        touched = moved[ends].any(axis=1)                          # (-1 looks at the spare last entry)
        for e in np.flatnonzero(touched & s.fixed & (m.elem_role == LINE)).tolist():
            a, b = ends[e, 0], ends[e, 1]
            s.x[e], s.y[e] = (self.px[a] + self.px[b]) / 2, (by[a] + by[b]) / 2
        touched[list(elems)] = True
        t = np.flatnonzero(touched)
        series = t[(m.elem_role[t] == SERIES) | (m.elem_role[t] == LINE)]
        axis, length = series_axis(m, series, self.px, by)
        s.angle[series], s.size[series] = np.where(s.turned[series], s.angle[series], axis), series_size(length, self.unit)
        sh = t[(m.elem_role[t] == SHUNT)]
        dx, dy = s.x[sh] - self.px[ends[sh, 0]], s.y[sh] - by[ends[sh, 0]]
        s.angle[sh], s.size[sh] = np.arctan2(dy, dx), shunt_size(np.hypot(dx, dy), self.unit)
        targets = set(t.tolist())
        keep = {i: (s.x[i], s.y[i]) for i, tg in m.elem_target.items() if tg in targets and (s.stored[i] or i in elems)}
        place_attached(m, s, self.px, by, self.unit, keep, only=targets)
        self._show(dragging=True)

    def drop(self, buses: dict[int, tuple[float, float]], elems: dict[int, tuple[float, float]]) -> dict:
        """Layout entries for a finished move.  Symbols that were at a computed position
        next to a moved bus get their current position, so that they stay there."""
        m, s = self.model, self.sym
        out = {m.bus_names[j].lower(): (float(x), float(-y)) for j, (x, y) in buses.items()}
        moved = np.zeros(m.n_buses + 1, bool)
        moved[list(buses)] = True
        rest = moved[m.elem_ends].any(axis=1) & np.isin(m.elem_role, (SERIES, SHUNT)) & ~s.stored & ~np.isnan(s.x)
        for e in set(np.flatnonzero(rest).tolist()) | set(elems):
            x, y = elems.get(e, (s.x[e], -s.y[e]))
            out[m.elem_names[e].lower()] = (float(x), float(-y), *self._turned(e))
        return out

    def _turned(self, e: int) -> tuple[float, ...]:
        """The third number of a position: only of a symbol that was turned."""
        return (round(float(np.degrees(self.sym.angle[e])) % 360.0, 6),) if self.sym.turned[e] else ()

    def placed(self, e: int) -> tuple[float, ...]:
        """Where a symbol is, as in the layout."""
        return (float(self.sym.x[e]), float(self.sym.y[e]), *self._turned(e))

    def turn(self, how: str, buses: list[int], elems: list[int], pivot=None) -> tuple[dict, Turn]:
        """Layout entries of the selection after a quarter turn or a flip (see ``layout.turn``)."""
        m, t = self.model, turn(self.model, self.px, self.py, self.sym, how, buses, elems, self.grid_step, pivot)
        out = {m.bus_names[j].lower(): (x, -y) for j, (x, y) in t.buses.items()}
        for e, (x, y) in t.elems.items():
            angle = t.angles[e] if e in t.angles else next(iter(self._turned(e)), None)
            out[m.elem_names[e].lower()] = (x, -y) if angle is None else (x, -y, angle)
        return out, t

    def show(self, layout: dict) -> None:
        """Show these layout entries at once, before the edit that stores them is done."""
        self.load(self.model, {**self.overrides, **layout}, keep_view=True, unit=self.unit)

    def bus_near(self, x: float, y: float, reach: float) -> int | None:
        """The bus nearest to a point, if it is within ``reach``."""
        if not len(self.px):
            return None
        d = np.hypot(self.px - x, self.py - y)
        j = int(np.argmin(d))
        return j if d[j] <= reach else None

    def movable(self, e: int) -> bool:
        return self.sym is not None and not np.isnan(self.sym.x[e]) and not self.sym.fixed[e]

    def symbol_pos(self, e: int) -> tuple[float, float]:
        return float(self.sym.x[e]), float(-self.sym.y[e])

    def hanging(self, bus: int) -> list[int]:
        """Elements connected to this bus only (they can be carried along with it)."""
        m = self.model
        return [int(e) for e in np.flatnonzero((m.elem_role == SHUNT) & (m.elem_ends[:, 0] == bus)) if self.movable(e)]

    # --------------------------------------------------------------- overlays
    def clear_overlay(self) -> None:
        """No results: black, or by voltage level (``NetworkItem.set_style``)."""
        self.net.set_overlay(None, None)

    def overlay_voltage(self, bands_bus: np.ndarray) -> None:
        by_bus = _colors(BAND_COLORS, bands_bus)
        self.net.set_overlay(mapping.branch_from_bus2(self.model, by_bus), by_bus, by_bus=True)

    def overlay_loading(self, bands_branch: np.ndarray) -> None:
        self.net.set_overlay(_colors(LOAD_COLORS, bands_branch), None)

    def overlay_flow(self, p_branch: np.ndarray) -> None:
        """Thickness ~ |P|, arrows in the direction of active power at terminal 1."""
        colors = np.where(np.isfinite(p_branch), rgba("#3d5a80"), GREY).astype(np.uint32)
        arrows = np.sign(np.nan_to_num(p_branch)).astype(np.int8)
        self.net.set_overlay(colors, None, mapping.flow_widths(p_branch), arrows)

    def overlay_bands(self, bands_branch: np.ndarray, bands_bus: np.ndarray | None = None) -> None:
        self.net.set_overlay(_colors(LOAD_COLORS, bands_branch),
                             None if bands_bus is None else _colors(LOAD_COLORS, bands_bus))

    # -------------------------------------------------------------- selection
    def select(self, buses=(), elems=()) -> None:
        self.sel.set_items(buses, elems)
        self.handles.set_element(elems[0] if len(elems) == 1 and not len(buses) else None)

    def items_in(self, x0: float, y0: float, x1: float, y1: float) -> tuple[list[int], list[int]]:
        """Buses, and elements whose symbol (or both ends of a line) are inside."""
        lo_x, hi_x, lo_y, hi_y = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
        return self._items(lambda x, y: (x >= lo_x) & (x <= hi_x) & (y >= lo_y) & (y <= hi_y))

    def items_inside(self, corners: list[tuple[float, float]]) -> tuple[list[int], list[int]]:
        """The same, inside a polygon."""
        def inside(x, y):
            odd = np.zeros(len(x), bool)                    # crossed by a ray to the right an odd number of times
            for (xa, ya), (xb, yb) in zip(corners, corners[1:] + corners[:1]):
                across = (ya > y) != (yb > y)
                odd ^= across & (x < xa + (y - ya) * (xb - xa) / ((yb - ya) or 1.0))
            return odd

        return self._items(inside)

    def all_items(self) -> tuple[list[int], list[int]]:
        return self._items(lambda x, _y: ~np.isnan(x))

    def _items(self, inside) -> tuple[list[int], list[int]]:
        m = self.model
        if m is None:
            return [], []
        bus = inside(self.px, self.py)
        sym = inside(self.sym.x, -self.sym.y) & np.isin(m.elem_role, (SERIES, SHUNT, ATTACHED))
        line = np.zeros(len(sym), bool)
        if m.n_buses:
            line = (m.elem_role == LINE) & bus[np.maximum(m.elem_ends[:, 0], 0)] & bus[np.maximum(m.elem_ends[:, 1], 0)]
        return np.flatnonzero(bus).tolist(), np.flatnonzero(sym | line).tolist()

    def set_pixel(self, px: float) -> None:
        """The zoom changed: scene units per pixel (what the frames take)."""
        self.sel.px = px
        if self.sel.buses or self.sel.elems:
            self.sel.refresh()
