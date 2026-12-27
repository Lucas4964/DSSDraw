"""Scalable circuit rendering.

No QGraphicsItem per element: a Python ``paint()`` costs ~10 us, so 100k items
would be unusable.  Instead :class:`NetworkItem` holds numpy arrays and draws
whole groups (one pen each) from arrays that Qt reads directly
(``sip.array``), so moving things or changing colours is a numpy operation.

What is drawn, in black unless a choice or a result gives colours:

* *segments*: a line goes from bus to bus, with a thin stroke for each of its phases (or a
  single one, thicker); an element between buses has one wire per bus, ending at its symbol;
* *symbols* (:mod:`.symbols`) with the wires of single-bus elements, when they
  are big enough on the screen and not too many.  Their size follows the drawing
  up to ``CAP_PX``; below ``MIN_PX`` only the segments remain;
* a round dot at each bus;
* texts beside them (:mod:`.labels`), where they fit.

From near, buses and symbols sit on the centre of a pixel (:class:`Places`): thin strokes
come out sharp.  From far, lines have a single stroke and nothing is rounded.

What is left out when there is too much to draw (:class:`Detail`) is decided for the
whole view, never for the part being repainted: Qt often repaints a few pixels only
(under the pointer, a strip while panning) and they must match the rest.

Picking is a vectorized search in the same order as the eye: symbol, bus
marker, then line or wire.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PyQt6 import sip
from PyQt6.QtCore import QLineF, QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QTransform
from PyQt6.QtWidgets import QGraphicsItem, QStyleOptionGraphicsItem

from ..model.circuit import ATTACHED, LINE, SERIES, SHUNT, CircuitModel
from . import labels
from .symbols import R, SYMBOLS, circle_points, draw_texts, symbol_kinds

# Segment styles
S_LINE, S_XFMR, S_SERIES, S_DISABLED, S_OPEN = 0, 1, 2, 3, 4

FRAME_COLOR = QColor("#00e000")     # what is selected
CAP_PX, MIN_PX = 13.0, 3.5          # symbol radius on the screen: largest, smallest drawn
MAX_SYMBOLS, MAX_BUSES, MAX_TEXTS, MAX_ARROWS = 1500, 1500, 700, 3000     # more than this in view: none drawn
MAX_NEAR = 2000                     # more lines and wires in view: drawn as from far
FULL_PX, CLOSE_PX, NEAR_PX = 10.0, 7.5, 5.0       # step of the grid on the screen: at 100 %; strokes nearer
                                    # to each other below the second one, and drawn as from far below the last
SIGN_PX = 9.0                       # smallest radius with wye and delta in it
PICK_PX = 6.0
NODE_PX = 2.9                       # radius of a bus
WIRE_PX = np.array([1.1, 1.8, 2.6])               # one stroke, for one, two and three phases
FAR_PX = np.array([1.0, 1.25, 1.6])               # ... from far
STROKES = {2: (-1.0, 2.0), 3: (-3.0, 0.0, 3.0)}   # the thin strokes of a line, beside its middle: on whole
CLOSER = {2: (-1.0, 1.0), 3: (-2.0, 0.0, 2.0)}    # pixels, so that they are sharp
THIN_PX = 1.01                      # (Qt fills wider lines than 1 px much faster)
SYMBOL_PX, SMALL_PX, SIGNS_PX = 1.3, 1.0, 1.1     # strokes of the symbols, of the small ones, of wye and delta


def rgba(name: str) -> int:
    return QColor(name).rgba()


INK_RGBA = rgba("#000000")
DISABLED_RGBA, OPEN_RGBA, NEUTRAL_RGBA = rgba("#b8b8b8"), rgba("#8a8a8a"), rgba("#6c757d")
LINK_RGBA = rgba("#808080")                       # from a control to its element
KV_LIMITS = (1.0, 35.0, 230.0)                    # kV between lines: low, medium, high and extra high voltage
KV_COLORS = ("#4d908e", "#3d5a80", "#9c4f96", "#c1121f")
SAME_KV = 0.01                                    # a base this near to another one is the same


def level_color(kv: float, colors=KV_COLORS) -> str:
    """The colour of the voltage level of a base (kV between lines)."""
    return colors[int(np.searchsorted(KV_LIMITS, kv, side="right"))]


def kv_rgba(kv: np.ndarray, colors=KV_COLORS, own: tuple[tuple[float, str], ...] = ()) -> np.ndarray:
    """Colour by voltage level (kV base).  Without a base: the medium voltage one.  ``own``: the bases
    with a colour of their own, as (kV, colour)."""
    lut = np.array([rgba(c) for c in colors], np.uint32)
    out = lut[np.where(kv <= 0, 1, np.searchsorted(KV_LIMITS, kv, side="right"))]
    if own and len(kv):
        bases = np.array([b for b, _c in own])
        away = np.abs(kv[:, None] - bases) / bases
        nearest = away.argmin(axis=1)
        mine = np.array([rgba(c) for _b, c in own], np.uint32)[nearest]
        out = np.where(away[np.arange(len(kv)), nearest] <= SAME_KV, mine, out)
    return out


def line_array(xy: np.ndarray):
    """(n, 4) coordinates -> an array ``QPainter.drawLines`` reads without conversion."""
    arr = sip.array(QLineF, len(xy))
    if len(xy):
        np.frombuffer(arr, dtype=np.float64).reshape(-1, 4)[:] = xy
    return arr


def on_pixel(v, scale: float, move: float, dpr: float = 1.0):
    """Where a coordinate of the scene is on the screen: the centre of a pixel, counted from the
    origin of the scene, so that it does not change after a pan."""
    return (np.floor(v * (scale * dpr)) + 0.5) / dpr + move


def make_pen(color: int, width: float, dashed: bool = False, cap=Qt.PenCapStyle.FlatCap) -> QPen:
    pen = QPen(QColor.fromRgba(int(color)), width, Qt.PenStyle.DashLine if dashed else Qt.PenStyle.SolidLine, cap)
    pen.setCosmetic(True)
    return pen


@dataclass
class Places:
    """Where the buses and symbols are and how large the symbols: in the scene, or on the screen."""
    bus_x: np.ndarray
    bus_y: np.ndarray
    sym_x: np.ndarray
    sym_y: np.ndarray
    radius: np.ndarray


@dataclass
class _Group:
    """Segments drawn with the same pen."""
    color: int
    width: float                   # given by a result; 0: by the phases
    style: int
    phases: int                    # 1, 2 or 3 (three or more)
    line: bool                     # from bus to bus, or the wire of a symbol
    idx: np.ndarray
    full: object = None            # all of them, ready to draw in the scene


@dataclass
class Detail:
    """What is drawn of a view."""
    shown: np.ndarray              # mask of the elements whose symbol is drawn (all, also outside the view)
    symbols: bool                  # some are in view
    crowded: bool                  # there would be too many symbols: none drawn
    buses: bool
    arrows: bool
    texts: bool
    near: bool                     # sharp, with every stroke
    labels: list                   # labels.Label
    places: int                    # Labels.serial: which choice of places they come from

    @property
    def key(self) -> tuple:
        return self.symbols, self.crowded, self.buses, self.arrows, self.texts, self.near, self.places


def view_of(painter: QPainter) -> QRectF:
    """Everything the painter's device shows, in scene coordinates (not only what is being repainted)."""
    inverse, ok = painter.worldTransform().inverted()
    return inverse.mapRect(QRectF(painter.viewport())) if ok else QRectF()


class NetworkItem(QGraphicsItem):
    def __init__(self):
        super().__init__()
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemUsesExtendedStyleOption, True)
        self.model: CircuitModel | None = None
        self.extent = QRectF()                   # what the buses and symbols take
        self.area = QRectF()                     # ... and where their texts may reach
        self._groups: list[_Group] = []
        self.step = 1.0                          # of the grid (see layout.elements)
        self.by_level = False                    # colours by voltage level, or black
        self.kv_colors = KV_COLORS
        self.base_colors: tuple[tuple[float, str], ...] = ()     # of the bases that have their own
        self.thick = False                       # lines with a single stroke, or one for each phase
        self.node_size = 1.0
        self.crowded = False                     # too many symbols in the last frame: none drawn
        self._detail: tuple | None = None        # (view and scale, its Detail)
        self._on_screen: tuple | None = None     # (transform, its Places)
        self.on_screen: tuple | None = None      # Detail.key of what the window shows now
        self._widest = 0.0                       # widest line, in pixels
        self._box: tuple | None = None           # see _extents
        self.overlay = self.bus_color = self.overlay_width = self.arrows = None
        self.labels = labels.Labels()
        self._clear_arrays()

    def _clear_arrays(self) -> None:
        e, i = np.empty(0), np.empty(0, np.int64)
        self.bus_x = self.bus_y = self.sym_x = self.sym_y = self.sym_size = self.sym_angle = e
        self.x1 = self.y1 = self.x2 = self.y2 = e
        self.seg_a = self.seg_b = self.seg_s = self.seg_port = self.seg_branch = self.seg_elem = i

    # ------------------------------------------------------------ data
    def set_model(self, m: CircuitModel) -> None:
        """Everything that depends on the circuit but not on positions."""
        if self.model is not m:
            self.overlay = self.bus_color = self.overlay_width = self.arrows = None
        self.model = m
        be, b1, b2 = m.branch_elem, m.branch_b1, m.branch_b2
        nb = len(be)
        k = np.arange(nb)
        first = np.r_[True, be[1:] != be[:-1]] if nb else np.zeros(0, bool)
        ordinal = k - np.maximum.accumulate(np.where(first, k, 0)) if nb else k
        wired = m.elem_role[be] == SERIES
        lines, second = np.flatnonzero(~wired), np.flatnonzero(wired)
        start = np.flatnonzero(wired & first)
        none = np.full(len(lines), -1)
        self.seg_branch = np.concatenate([lines, start, second])
        self.seg_a = np.concatenate([b1[lines], b1[start], b2[second]])
        self.seg_b = np.concatenate([b2[lines], np.full(len(start) + len(second), -1)])
        self.seg_s = np.concatenate([none, be[start], be[second]])                   # symbol at the far end
        self.seg_port = np.concatenate([none, np.zeros(len(start), np.int64), np.minimum(ordinal[second] + 1, 2)])
        self.seg_dir = np.concatenate([np.ones(len(lines) + len(start)), -np.ones(len(second))])
        self.seg_volt = np.concatenate([b2[lines], b1[start], b2[second]])            # bus whose voltage it shows
        self.seg_elem = be[self.seg_branch]

        off = m.elem_enabled == 0
        opened = np.fromiter((bool(o) for o in m.elem_open), bool, len(m.elem_open))
        cls = [c.lower() for c in m.elem_class]
        style = np.fromiter((S_LINE if c == "line" else S_XFMR if c in ("transformer", "autotrans", "gictransformer")
                             else S_SERIES for c in cls), np.int64, len(cls))
        style[opened], style[off] = S_OPEN, S_DISABLED
        self.elem_off = off
        self.seg_style = style[self.seg_elem]
        self.wires = np.clip(m.elem_phases, 1, 3)                                    # strokes of each element

        self.kind = symbol_kinds(m)
        self.has_symbol = self.kind >= 0
        self.shunts = np.flatnonzero((m.elem_role == SHUNT) & self.has_symbol)
        self.attached = np.array([i for i in m.elem_target if self.has_symbol[i]], np.int64)
        self.attached_to = np.array([m.elem_target[i] for i in self.attached.tolist()], np.int64)
        self.inline = np.array([cls[i] in ("fuse", "relay", "recloser") for i in self.attached.tolist()], bool)
        n = len(SYMBOLS)
        self._lettered = np.array([len(s.texts) > 0 for s in SYMBOLS])
        self._round, self._boxed = np.array([s.round for s in SYMBOLS]), np.array([s.boxed for s in SYMBOLS])
        self._ports = np.array([s.port_array for s in SYMBOLS]).reshape(n, 3, 2) / R
        self._gap = np.array([s.gap for s in SYMBOLS], float).reshape(n, 2) / R
        self.reach = np.array([s.reach for s in SYMBOLS])
        self._colorize()

    def set_style(self, by_level: bool, kv_colors=KV_COLORS, thick: bool = False, node_size: float = 1.0,
                  base_colors: tuple[tuple[float, str], ...] = ()) -> None:
        """How the drawing looks while no result is shown (see View > Options and OpenDSS > Voltage bases)."""
        if (by_level, kv_colors, thick, node_size, base_colors) == (self.by_level, self.kv_colors, self.thick, self.node_size,
                                                                    self.base_colors):
            return
        self.by_level, self.kv_colors, self.thick, self.node_size = by_level, kv_colors, thick, node_size
        self.base_colors = base_colors
        if self.model is not None:
            self._colorize()
            self._fill_groups()
        self.update()

    def set_labels(self, bus: list[str] | None, elem: list[str] | None, short: list[str] | None = None,
                   values: bool = False) -> None:
        """Texts of the buses and elements (see ``Labels.set_texts``)."""
        self.labels.set_texts(bus, elem, short, values)
        self._detail = None
        self.update()

    def set_positions(self, bus_x, bus_y, sym_x, sym_y, sym_size, sym_angle, dragging: bool = False) -> None:
        """Positions in scene coordinates (the arrays are kept, not copied)."""
        self.prepareGeometryChange()
        m = self.model
        self.bus_x, self.bus_y, self.sym_x, self.sym_y, self.sym_size = bus_x, bus_y, sym_x, sym_y, sym_size
        k = np.maximum(self.kind, 0)
        quarter = self._boxed[k] | (m.elem_role == SHUNT) & ~self._round[k] if len(k) else np.zeros(0, bool)
        turned = np.where(quarter, np.round(sym_angle / (np.pi / 2)) * (np.pi / 2), sym_angle)
        self.sym_angle = np.where(m.elem_role == ATTACHED, sym_angle, turned)
        self._detail = self._on_screen = None
        self.sym_flip = np.ones(len(k))
        for e in np.flatnonzero(m.elem_nbus > 2).tolist():        # third winding on the side of its bus
            _a, b, c = m.elem_ends[e].tolist()
            nx, ny = -np.sin(self.sym_angle[e]), np.cos(self.sym_angle[e])
            if (bus_x[b] - bus_x[c]) * nx + (bus_y[b] - bus_y[c]) * ny > 0:
                self.sym_flip[e] = -1.0
        far = np.where(self.seg_b >= 0, self.seg_b, 0)
        s = np.maximum(self.seg_s, 0)
        line = self.seg_s < 0
        if len(self.seg_a):
            self.x1, self.y1 = bus_x[self.seg_a], bus_y[self.seg_a]
            self.x2 = np.where(line, bus_x[far], sym_x[s])
            self.y2 = np.where(line, bus_y[far], sym_y[s])
        else:
            self.x1 = self.y1 = self.x2 = self.y2 = np.empty(0)
        if dragging:
            self.labels.follow(self)
        else:
            self.labels.forget()
        self._box = None
        self._bound()
        self._fill_groups()
        self.update()

    def _extents(self) -> None:
        """Box of every symbol's centre with what its wire or link reaches, and the
        largest symbol of each kind."""
        m = self.model
        x0, y0 = self.sym_x.copy(), self.sym_y.copy()
        x1, y1 = x0.copy(), y0.copy()

        def reach(e, x, y):
            x0[e], x1[e] = np.fmin(x0[e], x), np.fmax(x1[e], x)
            y0[e], y1[e] = np.fmin(y0[e], y), np.fmax(y1[e], y)

        sh, a, t = self.shunts, self.attached, self.attached_to
        if len(sh):
            b = m.elem_ends[sh, 0]
            reach(sh, self.bus_x[b], self.bus_y[b])
        if len(a):
            reach(a, self.sym_x[t], self.sym_y[t])
            for k in (0, 1):                                          # a link may end anywhere on a line
                b = m.elem_ends[t, k]
                on = b >= 0
                reach(a[on], self.bus_x[b[on]], self.bus_y[b[on]])
        self._box = x0, y0, x1, y1
        self._kind_size = np.zeros(len(SYMBOLS))
        e = np.flatnonzero(self.has_symbol)
        np.maximum.at(self._kind_size, self.kind[e], np.nan_to_num(self.sym_size[e]))

    def _bound(self) -> None:
        ok = ~np.isnan(self.sym_x)
        pad = 1.7 * self.sym_size[ok]
        xs = np.concatenate([self.bus_x, self.sym_x[ok] - pad, self.sym_x[ok] + pad])
        ys = np.concatenate([self.bus_y, self.sym_y[ok] - pad, self.sym_y[ok] + pad])
        if not len(xs):
            xs = ys = np.zeros(1)
        w, h = float(xs.max() - xs.min()), float(ys.max() - ys.min())
        cx, cy = (float(xs.max()) + float(xs.min())) / 2, (float(ys.max()) + float(ys.min())) / 2
        if len(self.bus_x) < 2:                  # a single bus (new circuit): give the view some room
            w = h = max(10.0, w, h)
        w, h = max(w, 1e-9), max(h, 1e-9)
        m = 0.02 * max(w, h)
        self.extent = QRectF(cx - w / 2 - m, cy - h / 2 - m, w + 2 * m, h + 2 * m)

    def set_overlay(self, branch_colors: np.ndarray | None, bus_colors: np.ndarray | None = None,
                    widths: np.ndarray | None = None, arrows: np.ndarray | None = None, by_bus: bool = False):
        """Colours as RGBA integers per branch and per bus.  ``by_bus``: segments and
        symbols take the colour of their bus.  ``widths``: per-branch pixel widths
        (flow); ``arrows``: per-branch +1/-1/0 (direction of active power at terminal 1)."""
        self.overlay, self.bus_color, self.overlay_width, self.arrows = branch_colors, bus_colors, widths, arrows
        self._by_bus = by_bus
        self._colorize()
        self._fill_groups()
        self.update()

    _by_bus = False

    def _colorize(self) -> None:
        """Segment groups by pen, and the colours of the symbols' sides."""
        m = self.model
        n = len(m.elem_names)
        ends = np.maximum(m.elem_ends, 0)
        if self.overlay is None or self._by_bus:
            by_bus = self.bus_color if self.overlay is not None else \
                kv_rgba(m.bus_kv, self.kv_colors, self.base_colors) if self.by_level else \
                np.full(m.n_buses, INK_RGBA, np.uint32)
            seg = by_bus[self.seg_a if self.overlay is None else self.seg_volt] if m.n_buses else np.empty(0, np.uint32)
            sym = by_bus[ends] if m.n_buses else np.zeros((n, 3), np.uint32)
        else:
            seg = np.asarray(self.overlay, np.uint32)[self.seg_branch]
            sym = np.full((n, 3), NEUTRAL_RGBA, np.uint32)
            sym[self.seg_elem] = seg[:, None]
        sym = sym.astype(np.uint32)
        sym[m.elem_role == ATTACHED] = INK_RGBA
        sym[self.elem_off] = DISABLED_RGBA
        self.sym_rgba = sym
        st = self.seg_style
        seg = seg.astype(np.int64)
        seg[st == S_DISABLED] = DISABLED_RGBA
        width = np.zeros(len(st)) if self.overlay_width is None else np.asarray(self.overlay_width)[self.seg_branch]
        phases, line = self.wires[self.seg_elem], self.seg_b >= 0
        key = seg << 20 | np.round(width * 10).astype(np.int64) << 6 | st << 3 | phases << 1 | line
        self._groups = []
        self._detail = None
        self._widest = max(float(width.max()) if len(width) else 0.0, WIRE_PX[-1], STROKES[3][-1] * 2 + 1)
        if len(key):
            _, at, inv = np.unique(key, return_index=True, return_inverse=True)
            order = np.argsort(inv, kind="stable")
            for g, idx in zip(at.tolist(), np.split(order, np.cumsum(np.bincount(inv))[:-1])):
                self._groups.append(_Group(int(seg[g]), round(float(width[g]), 1), int(st[g]), int(phases[g]), bool(line[g]), idx))

    def _fill_groups(self) -> None:
        if len(self.x1) != len(self.seg_a):
            return
        for g in self._groups:
            i = g.idx
            g.full = line_array(np.stack([self.x1[i], self.y1[i], self.x2[i], self.y2[i]], axis=1))

    # ---------------------------------------------------------- symbols
    def radius(self, px: float) -> np.ndarray:
        """Drawn radius of every symbol (scene units) at ``px`` scene units per pixel."""
        return np.minimum(self.sym_size, CAP_PX * px)

    def in_scene(self, px: float) -> Places:
        return Places(self.bus_x, self.bus_y, self.sym_x, self.sym_y, self.radius(px))

    def on_pixels(self, t: QTransform, near: bool, dpr: float = 1.0) -> Places:
        """The places on the screen, for a painter with the transformation ``t``.  From near, on
        the centre of a pixel: the same after a pan and whatever part is repainted."""
        key = (t.m11(), t.m22(), t.dx(), t.dy(), near, dpr)
        if self._on_screen is None or self._on_screen[0] != key:
            def at(v, scale, move):
                return on_pixel(v, scale, move, dpr) if near else v * scale + move

            self._on_screen = key, Places(at(self.bus_x, t.m11(), t.dx()), at(self.bus_y, t.m22(), t.dy()),
                                          at(self.sym_x, t.m11(), t.dx()), at(self.sym_y, t.m22(), t.dy()),
                                          np.minimum(self.sym_size * t.m11(), CAP_PX))
        return self._on_screen[1]

    def box(self, e: np.ndarray, radius: np.ndarray) -> tuple[np.ndarray, ...]:
        """What the symbols of the elements ``e`` take, as they are turned: left, top, right and
        bottom from their centres."""
        out = np.zeros((4, len(e)))
        for k in np.unique(self.kind[e]).tolist():
            on = np.flatnonzero(self.kind[e] == k)
            i, f = e[on], (radius[on] / R)[:, None]
            c, s, flip = np.cos(self.sym_angle[i])[:, None], np.sin(self.sym_angle[i])[:, None], self.sym_flip[i][:, None]
            (u, v), (x, y) = SYMBOLS[k].outline[:, None].transpose(2, 1, 0), SYMBOLS[k].upright_outline[:, None].transpose(2, 1, 0)
            v = v * flip
            xs, ys = (f * np.concatenate([c * u - s * v, np.repeat(x, len(on), 0)], axis=1),
                      f * np.concatenate([s * u + c * v, np.repeat(y, len(on), 0)], axis=1))
            out[0, on], out[1, on], out[2, on], out[3, on] = xs.min(1), ys.min(1), xs.max(1), ys.max(1)
        return tuple(out)

    def visible_symbols(self, px: float) -> np.ndarray:
        """Mask of the elements whose symbol is big enough to draw."""
        return self.has_symbol & ~np.isnan(self.sym_x) & (self.sym_size >= MIN_PX * px)

    def _symbols_in(self, r: QRectF, px: float, shown: np.ndarray) -> np.ndarray:
        """The ``shown`` symbols of which something (wires and links too) is in ``r``."""
        if not shown.any():
            return np.empty(0, np.int64)
        if self._box is None:                             # not needed while no symbol is big enough
            self._extents()
        x0, y0, x1, y1 = self._box
        pad = 2.0 * CAP_PX * px
        return np.flatnonzero(shown & (x1 >= r.left() - pad) & (x0 <= r.right() + pad)
                              & (y1 >= r.top() - pad) & (y0 <= r.bottom() + pad))

    def detail(self, view: QRectF, px: float) -> Detail:
        """What to draw of ``view``.  Kept until the view, the positions or the colours change."""
        at = (view.x(), view.y(), view.width(), view.height(), px)
        if self._detail is not None and self._detail[0] == at:
            return self._detail[1]
        shown = self.visible_symbols(px)
        syms = self._symbols_in(view, px, shown)
        crowded = len(syms) > MAX_SYMBOLS
        if crowded:
            syms, shown = syms[:0], np.zeros(len(shown), bool)
        lettered = self._lettered[self.kind[syms]] & (self.sym_size[syms] >= 7.0 * px)
        arrows = self.arrows is not None and len(self.x1) and len(self._arrows_in(view)[0]) <= MAX_ARROWS
        buses = len(self._buses_in(view)) <= MAX_BUSES
        near = self.step >= NEAR_PX * px and int(self._segments_in(view).sum()) <= MAX_NEAR
        d = Detail(shown, bool(len(syms)), crowded, buses, bool(arrows), int(lettered.sum()) <= MAX_TEXTS, near,
                   self.labels.place(self, view, px, shown, crowded, buses), self.labels.serial)
        self._detail = at, d
        return d

    def _buses_in(self, r: QRectF) -> np.ndarray:
        return np.flatnonzero((self.bus_x >= r.left()) & (self.bus_x <= r.right()) &
                              (self.bus_y >= r.top()) & (self.bus_y <= r.bottom()))

    def _segments_in(self, r: QRectF) -> np.ndarray:
        return (np.maximum(self.x1, self.x2) >= r.left()) & (np.minimum(self.x1, self.x2) <= r.right()) & \
               (np.maximum(self.y1, self.y2) >= r.top()) & (np.minimum(self.y1, self.y2) <= r.bottom())

    def _arrows_in(self, r: QRectF) -> tuple[np.ndarray, np.ndarray]:
        sign = np.asarray(self.arrows)[self.seg_branch] * self.seg_dir
        mx, my = (self.x1 + self.x2) / 2, (self.y1 + self.y2) / 2
        return np.flatnonzero((sign != 0) & (mx >= r.left()) & (mx <= r.right())
                              & (my >= r.top()) & (my <= r.bottom())), sign

    def port(self, e: np.ndarray, which: np.ndarray, at: Places) -> tuple[np.ndarray, np.ndarray]:
        """Where the wire of terminal ``which`` meets the symbol of element ``e``."""
        return self._on_symbol(e, self._ports[self.kind[e], which], at)

    def _on_symbol(self, e: np.ndarray, uv: np.ndarray, at: Places) -> tuple[np.ndarray, np.ndarray]:
        """Points (in radii, along and across its axis) of the symbols ``e``."""
        p = uv * at.radius[e][:, None]
        v = p[:, 1] * self.sym_flip[e]
        c, s = np.cos(self.sym_angle[e]), np.sin(self.sym_angle[e])
        return at.sym_x[e] + c * p[:, 0] - s * v, at.sym_y[e] + s * p[:, 0] + c * v

    def segment_ends(self, idx: np.ndarray, at: Places, shown: np.ndarray) -> np.ndarray:
        """(n, 4) coordinates of segments, cut at the symbols that are ``shown``."""
        a, b, s = self.seg_a[idx], self.seg_b[idx], self.seg_s[idx]
        line = s < 0
        x2 = np.where(line, at.bus_x[np.maximum(b, 0)], at.sym_x[np.maximum(s, 0)])
        y2 = np.where(line, at.bus_y[np.maximum(b, 0)], at.sym_y[np.maximum(s, 0)])
        cut = np.flatnonzero(~line & shown[np.maximum(s, 0)])
        if len(cut):
            x2[cut], y2[cut] = self.port(s[cut], self.seg_port[idx][cut], at)
        return np.stack([at.bus_x[a], at.bus_y[a], x2, y2], axis=1)

    def shunt_wires(self, e: np.ndarray, at: Places) -> np.ndarray:
        b = self.model.elem_ends[e, 0]
        x, y = self.port(e, np.zeros(len(e), np.int64), at)
        return np.stack([at.bus_x[b], at.bus_y[b], x, y], axis=1)

    def element_lines(self, e: int, at: Places, shown: np.ndarray) -> np.ndarray:
        """All segments of one element as drawn (for its handles)."""
        if self.model.elem_role[e] == SHUNT:
            return self.shunt_wires(np.array([e]), at) if shown[e] else np.empty((0, 4))
        return self.segment_ends(np.flatnonzero(self.seg_elem == e), at, shown)

    # --------------------------------------------------------- painting
    def set_area(self, rect: QRectF) -> None:
        self.prepareGeometryChange()
        self.area = rect

    def boundingRect(self) -> QRectF:
        return self.area.united(self.extent)

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget=None) -> None:
        if self.model is None:
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        px = 1.0 / max(option.levelOfDetailFromTransform(painter.worldTransform()), 1e-12)   # scene units per pixel
        view = view_of(painter)
        d = self.detail(view, px)
        self.crowded = d.crowded
        if widget is not None:
            self.on_screen = d.key
        # the part to repaint (outside a window Qt gives the whole circuit, also what is
        # not in view), with what sticks out of the lines and points beside it
        pad = (10.0 + self._widest) * px
        r = option.exposedRect.intersected(view).adjusted(-pad, -pad, pad, pad)
        vis = self._segments_in(r)
        if not d.near and not d.symbols and len(vis) and vis.all():
            for g in self._groups:                    # a large circuit, all of it in view
                painter.setPen(self._line_pen(g, d))
                painter.drawLines(g.full)
            vis = np.zeros(len(vis), bool)
        at = self.on_pixels(painter.worldTransform(), d.near, painter.device().devicePixelRatioF())
        painter.save()
        painter.resetTransform()
        if vis.any():
            self._paint_segments(painter, vis, at, d, px)
        if d.arrows:
            self._paint_arrows(painter, r, at, d.shown)
        if d.buses:
            self._paint_buses(painter, r, px, at)
        syms = self._symbols_in(r, px, d.shown)
        if len(syms):
            self._paint_symbols(painter, syms, px, d.texts, at)
        painter.restore()
        self.labels.paint(painter, d.labels, r)

    def _line_pen(self, g: _Group, d: Detail, dashed: bool | None = None) -> QPen:
        """The pen of a line or wire drawn with one stroke."""
        width = g.width or float((WIRE_PX if d.near else FAR_PX)[g.phases - 1])
        if g.style == S_XFMR and not d.symbols:
            width += 1.0                              # (its symbol is too small to be seen)
        if dashed is None:
            dashed = g.style in (S_DISABLED, S_OPEN)
        return make_pen(OPEN_RGBA if dashed and g.style == S_OPEN else g.color, width, dashed)

    def _paint_segments(self, painter: QPainter, vis: np.ndarray, at: Places, d: Detail, px: float) -> None:
        beside = STROKES if self.step >= CLOSE_PX * px else CLOSER
        for g in self._groups:
            idx = g.idx[vis[g.idx]]
            if not len(idx):
                continue
            dashed = g.style in (S_DISABLED, S_OPEN)
            whole, cut = idx, idx[:0]
            if g.line:                                 # a switch in view shows its state itself
                e = self.seg_elem[idx]
                has = d.shown[e] & (self._gap[self.kind[e]] != 0).any(axis=1)
                whole, cut = idx[~has], idx[has]
            thin = g.line and d.near and not self.thick and not g.width and g.phases in STROKES
            for sel, dash in ((whole, dashed), (cut, dashed and g.style != S_OPEN)):
                if not len(sel):
                    continue
                xy = self.segment_ends(sel, at, d.shown)
                if sel is cut:
                    e = self.seg_elem[sel]
                    ends = [self._on_symbol(e, np.stack([self._gap[self.kind[e], k], np.zeros(len(e))], axis=1), at) for k in (0, 1)]
                    xy = np.concatenate([np.column_stack([xy[:, 0], xy[:, 1], *ends[0]]), np.column_stack([*ends[1], xy[:, 2], xy[:, 3]])])
                if thin and not dash:
                    xy = strokes(xy, beside[g.phases])
                    painter.setPen(make_pen(g.color, THIN_PX))
                else:
                    painter.setPen(self._line_pen(g, d, dash))
                painter.drawLines(line_array(xy))

    def _paint_arrows(self, painter: QPainter, r: QRectF, at: Places, shown: np.ndarray) -> None:
        idx, sign = self._arrows_in(r)
        if not len(idx):
            return
        xy = self.segment_ends(idx, at, shown)
        dx, dy = xy[:, 2] - xy[:, 0], xy[:, 3] - xy[:, 1]
        length = np.hypot(dx, dy)
        s = 6.0
        ok = length >= 4 * s
        ux, uy = dx[ok] / length[ok] * sign[idx][ok], dy[ok] / length[ok] * sign[idx][ok]
        cx, cy = (xy[ok, 0] + xy[ok, 2]) / 2, (xy[ok, 1] + xy[ok, 3]) / 2
        tri = np.stack([cx + ux * s, cy + uy * s, cx - ux * s - uy * s * 0.7, cy - uy * s + ux * s * 0.7,
                        cx - ux * s + uy * s * 0.7, cy - uy * s - ux * s * 0.7], axis=1)
        self._fill_polygons(painter, tri, rgba("#1d3557"))

    @staticmethod
    def _fill_polygons(painter: QPainter, pts: np.ndarray, color: int) -> None:
        """Polygons, one row each: x1 y1 x2 y2 x3 y3..."""
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.WindingFill)
        for row in pts.tolist():
            path.moveTo(row[0], row[1])
            for k in range(2, len(row), 2):
                path.lineTo(row[k], row[k + 1])
            path.closeSubpath()
        painter.fillPath(path, QBrush(QColor.fromRgba(int(color))))

    def dot(self, px: float) -> float:
        """Radius of the buses on the screen: smaller from far."""
        return NODE_PX * self.node_size * min(max(0.35 + 0.65 * self.step / px / FULL_PX, 0.45), 1.0)

    def _paint_buses(self, painter: QPainter, r: QRectF, px: float, at: Places) -> None:
        vis = self._buses_in(r)
        colors = np.full(len(vis), INK_RGBA, np.uint32) if self.bus_color is None else self.bus_color[vis]
        s = self.dot(px)
        painter.setPen(Qt.PenStyle.NoPen)
        for c in np.unique(colors).tolist():
            j = vis[colors == c]
            painter.setBrush(QBrush(QColor.fromRgba(c)))
            for x, y in zip(at.bus_x[j].tolist(), at.bus_y[j].tolist()):
                painter.drawEllipse(QPointF(x, y), s, s)
        painter.setBrush(Qt.BrushStyle.NoBrush)

    def _paint_symbols(self, painter: QPainter, idx: np.ndarray, px: float, lettered: bool, at: Places) -> None:
        """On the screen: the coordinates are pixels."""
        m, radius = self.model, at.radius
        small = min(float(self._kind_size.max()) / px, CAP_PX) < 0.6 * CAP_PX
        stroke = SMALL_PX if small else SYMBOL_PX
        square = Qt.PenCapStyle.SquareCap
        # links of controls and meters to their element, under everything else
        if len(self.attached):
            on = np.isin(self.attached, idx)
            a, t = self.attached[on], self.attached_to[on]
            if len(a):
                painter.setPen(make_pen(LINK_RGBA, THIN_PX))
                painter.drawLines(line_array(self._links(a, t, self.inline[on], at)))
        sh = idx[m.elem_role[idx] == SHUNT]
        if len(sh):
            xy, wires, colors = self.shunt_wires(sh, at), self.wires[sh], self.sym_rgba[sh, 0]
            for n in np.unique(wires).tolist():
                for c in np.unique(colors[wires == n]).tolist():
                    painter.setPen(make_pen(c, SMALL_PX if small else float(WIRE_PX[n - 1])))
                    painter.drawLines(line_array(xy[(wires == n) & (colors == c)]))

        batches, colors, signs, sign_colors, fills, texts = [], [], [], [], [], []
        paper = []
        for k in np.unique(self.kind[idx]).tolist():
            e, sym = idx[self.kind[idx] == k], SYMBOLS[k]
            f = radius[e] / R
            x, y, c, s, flip = at.sym_x[e], at.sym_y[e], np.cos(self.sym_angle[e]), np.sin(self.sym_angle[e]), \
                self.sym_flip[e]

            def turned(u, v):
                u, v = np.asarray(u)[None, :], np.asarray(v)[None, :] * flip[:, None]
                return x[:, None] + f[:, None] * (c[:, None] * u - s[:, None] * v), \
                    y[:, None] + f[:, None] * (s[:, None] * u + c[:, None] * v)

            parts = [sym.seg_array] if len(sym.seg_array) else []
            largest = min(self._kind_size[k] / px, CAP_PX)
            for u, v, r, side in sym.circle_array.tolist():
                n = int(np.clip(4.5 * np.sqrt(r / R * largest), 6, 28))
                poly = circle_points(n) * r + np.array([u, v, u, v])
                parts.append(np.column_stack([poly, np.full(n, side)]))
            if parts:
                p = np.concatenate(parts)
                (xa, ya), (xb, yb) = turned(p[:, 0], p[:, 1]), turned(p[:, 2], p[:, 3])
                batches.append(np.stack([xa, ya, xb, yb], axis=2).reshape(-1, 4))
                colors.append(self.sym_rgba[e][:, p[:, 4].astype(int)].reshape(-1))
            for p, big, xy, col in ((sym.up_array, slice(None), batches, colors),
                                    (sym.sign_array, radius[e] >= SIGN_PX, signs, sign_colors)):
                if len(p):                                # upright, at a point that turns with the symbol
                    ax, ay = turned(p[:, 0], p[:, 1])
                    to = np.stack([ax, ay, ax, ay], axis=2) + f[:, None, None] * p[None, :, 2:6]
                    xy.append(to[big].reshape(-1, 4))
                    col.append(self.sym_rgba[e][:, p[:, 6].astype(int)][big].reshape(-1))
            if sym.paper is not None:                     # nothing shows through it
                px0, py0 = x[:, None] + f[:, None] * sym.paper[None, :, 0], y[:, None] + f[:, None] * sym.paper[None, :, 1]
                paper.append(np.stack([px0, py0], axis=2).reshape(len(e), -1))
            for poly in sym.fills:
                (xa, ya) = turned([q[0] for q in poly], [q[1] for q in poly])
                fills.append((np.stack([xa, ya], axis=2).reshape(len(e), -1), self.sym_rgba[e, 0]))
            if sym.texts and lettered:
                big = radius[e] >= 7.0
                texts += [(sym, *q, QColor.fromRgba(int(col))) for *q, col in
                          zip(x[big].tolist(), y[big].tolist(), radius[e][big].tolist(), self.sym_rgba[e, 0][big])]
        for pts in paper:
            self._fill_polygons(painter, pts, rgba("#ffffff"))
        for xy, col, width in ((batches, colors, stroke), (signs, sign_colors, min(stroke, SIGNS_PX))):
            if not xy:
                continue
            xy, col = np.concatenate(xy), np.concatenate(col)
            for c in np.unique(col).tolist():
                painter.setPen(make_pen(c, width, cap=square))
                painter.drawLines(line_array(xy[col == c]))
        for pts, col in fills:
            for c in np.unique(col).tolist():
                self._fill_polygons(painter, pts[col == c], c)
        if texts:
            draw_texts(painter, texts)

    def _links(self, a, t, inline, at: Places) -> np.ndarray:
        """Links control -> target, trimmed at both symbols (none while a protective
        device sits on its line)."""
        m = self.model
        line = m.elem_role[t] == LINE
        b0, b1 = np.maximum(m.elem_ends[t, 0], 0), np.maximum(m.elem_ends[t, 1], 0)
        ax, ay = at.sym_x[a], at.sym_y[a]
        dx, dy = at.bus_x[b1] - at.bus_x[b0], at.bus_y[b1] - at.bus_y[b0]
        ll = np.where(dx * dx + dy * dy > 0, dx * dx + dy * dy, 1.0)
        u = np.clip(((ax - at.bus_x[b0]) * dx + (ay - at.bus_y[b0]) * dy) / ll, 0.1, 0.9)
        tx = np.where(line, at.bus_x[b0] + u * dx, at.sym_x[t])
        ty = np.where(line, at.bus_y[b0] + u * dy, at.sym_y[t])
        d = np.hypot(tx - ax, ty - ay)
        near, far = 1.1 * at.radius[a], np.where(line, 0.0, 1.1 * at.radius[t])
        ok = d > near + far + 1e-12
        ux, uy = (tx - ax) / np.where(d > 0, d, 1), (ty - ay) / np.where(d > 0, d, 1)
        return np.stack([ax + ux * near, ay + uy * near, tx - ux * far, ty - uy * far], axis=1)[ok]

    # ---------------------------------------------------------- picking
    def hits(self, x: float, y: float, px: float) -> list[tuple[str, int]]:
        """Everything under a point, in picking order: symbols, bus markers, then
        lines and wires.  ``("element", i)`` or ``("bus", j)``."""
        m = self.model
        if m is None:
            return []
        out: list[tuple[str, int]] = []
        tol = PICK_PX * px
        shown = self.visible_symbols(px) if not self.crowded else np.zeros(len(self.kind), bool)
        nearest_symbol = np.inf
        cand = np.flatnonzero(shown)
        if len(cand):
            rad = np.minimum(self.sym_size[cand], CAP_PX * px)
            dx, dy = x - self.sym_x[cand], y - self.sym_y[cand]
            d = np.hypot(dx, dy)
            c, s = np.cos(self.sym_angle[cand]), np.sin(self.sym_angle[cand])
            reach = self.reach[self.kind[cand]]
            u, v = np.abs(c * dx + s * dy), np.abs(-s * dx + c * dy)
            wide = np.where(m.elem_nbus[cand] > 2, 1.6, 1.0)
            pad = 2.0 * px
            inside = (u <= reach * rad + pad) & (v <= wide * rad + pad) | (d <= tol)
            order = np.flatnonzero(inside)[np.argsort(d[inside])]
            out += [("element", int(e)) for e in cand[order]]
            if len(order):
                nearest_symbol = float(d[order[0]])
        if len(self.bus_x):
            d = np.hypot(self.bus_x - x, self.bus_y - y)
            near = np.flatnonzero(d <= tol)
            near = near[np.argsort(d[near])]
            buses = [("bus", int(j)) for j in near]
            # right on the marker, and closer to it than to the symbol's centre
            on_marker = len(near) and d[near[0]] <= min(4.0 * px, nearest_symbol)
            out = buses + out if on_marker else out + buses
        xs, ys, xe, ye, el = self.x1, self.y1, self.x2, self.y2, self.seg_elem
        sh = self.shunts[shown[self.shunts]]
        if len(sh):
            b = m.elem_ends[sh, 0]
            xs, ys = np.r_[xs, self.bus_x[b]], np.r_[ys, self.bus_y[b]]
            xe, ye, el = np.r_[xe, self.sym_x[sh]], np.r_[ye, self.sym_y[sh]], np.r_[el, sh]
        if len(xs):
            dx, dy = xe - xs, ye - ys
            ll = dx * dx + dy * dy
            t = np.clip(((x - xs) * dx + (y - ys) * dy) / np.where(ll > 0, ll, 1.0), 0.0, 1.0)
            d2 = (xs + t * dx - x) ** 2 + (ys + t * dy - y) ** 2
            near = np.flatnonzero(d2 <= tol * tol)
            out += [("element", int(el[i])) for i in near[np.argsort(d2[near])]]
        return list(dict.fromkeys(out))

    def pick(self, x: float, y: float, px: float) -> tuple[str, int] | None:
        h = self.hits(x, y, px)
        return h[0] if h else None


def strokes(xy: np.ndarray, beside) -> np.ndarray:
    """Each line drawn at the distances ``beside`` from its middle (towards the same side
    whichever end comes first)."""
    dx, dy = xy[:, 2] - xy[:, 0], xy[:, 3] - xy[:, 1]
    length = np.hypot(dx, dy)
    length[length == 0] = 1.0
    length[(dx < -1e-9) | (np.abs(dx) <= 1e-9) & (dy < 0)] *= -1.0
    n = np.stack([-dy / length, dx / length] * 2, axis=1)
    return np.concatenate([xy + n * b for b in beside])


class FrameItem(QGraphicsItem):
    """A thin frame around each selected bus and element (or, if there are too many in view, all
    of them in its colour).  Reads the positions from the network item, so it follows them while
    they are dragged."""

    AWAY_PX, LINE_PX, MOST = 4.0, 6.0, 1500

    def __init__(self, net: NetworkItem, z: float):
        super().__init__()
        self.net = net
        self.setZValue(z)
        self.buses: list[int] = []
        self.elems: list[int] = []
        self.px = 1.0                                  # scene units per pixel, kept by the canvas
        self._rect = QRectF()

    def set_items(self, buses, elems) -> None:
        buses, elems = list(buses), list(elems)
        if buses == self.buses and elems == self.elems:
            return
        self.buses, self.elems = buses, elems
        self.refresh()

    def refresh(self) -> None:
        """Positions, zoom or contents changed."""
        self.prepareGeometryChange()
        n, m = self.net, self.net.model
        xs, ys, size = [], [], 0.0
        if m is not None and (self.buses or self.elems):
            e = np.array(self.elems, np.int64)
            j = np.concatenate([np.array(self.buses, np.int64), m.elem_ends[e].reshape(-1)])
            j = j[j >= 0]
            xs, ys = np.r_[n.bus_x[j], n.sym_x[e]], np.r_[n.bus_y[j], n.sym_y[e]]
            xs, ys = xs[~np.isnan(xs)], ys[~np.isnan(ys)]
            size = float(n.sym_size[e].max()) if len(e) else 0.0
        if len(xs):
            pad = 3.0 * size + 14.0 * self.px
            self._rect = QRectF(float(xs.min()) - pad, float(ys.min()) - pad,
                                float(xs.max() - xs.min()) + 2 * pad, float(ys.max() - ys.min()) + 2 * pad)
        else:
            self._rect = QRectF()
        self.update()

    def boundingRect(self) -> QRectF:
        return self._rect

    def _in_view(self, r: QRectF) -> tuple[np.ndarray, np.ndarray]:
        """The selected buses and elements of which something is in ``r``."""
        n, m = self.net, self.net.model
        j, e = np.array(self.buses, np.int64), np.array(self.elems, np.int64)
        j = j[(n.bus_x[j] >= r.left()) & (n.bus_x[j] <= r.right()) & (n.bus_y[j] >= r.top()) & (n.bus_y[j] <= r.bottom())]
        ends = m.elem_ends[e]
        x, y = (np.column_stack([np.where(ends >= 0, bus[ends], np.nan), sym[e]]) for bus, sym in
                ((n.bus_x, n.sym_x), (n.bus_y, n.sym_y)))
        x0, x1, y0, y1 = (f.reduce(v, axis=1) for v, f in ((x, np.fmin), (x, np.fmax), (y, np.fmin), (y, np.fmax)))
        return j, e[(x1 >= r.left()) & (x0 <= r.right()) & (y1 >= r.top()) & (y0 <= r.bottom())]

    def frames(self, j: np.ndarray, e: np.ndarray, at: Places, shown: np.ndarray, px: float) -> np.ndarray:
        """The sides of the frames of the buses ``j`` and the elements ``e``: (n, 4) coordinates
        on the screen."""
        n, m = self.net, self.net.model
        line = (m.elem_role[e] == LINE) & (m.elem_ends[e, 0] >= 0) & (m.elem_ends[e, 1] >= 0)
        along, e = e[line], e[~line & ~np.isnan(n.sym_x[e])]
        radius = np.where(shown[e], at.radius[e], 0.0)
        left, top, right, bottom = n.box(e, radius)
        away, dot = self.AWAY_PX, np.full(len(j), n.dot(px) + self.AWAY_PX)
        x, y = np.r_[at.sym_x[e], at.bus_x[j]], np.r_[at.sym_y[e], at.bus_y[j]]
        x0, y0, x1, y1 = (np.floor(v) + 0.5 for v in (x + np.r_[left - away, -dot], y + np.r_[top - away, -dot],
                                                      x + np.r_[right + away, dot], y + np.r_[bottom + away, dot]))
        out = [np.stack(c, axis=1) for c in ((x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0))]
        if len(along):                                 # a line: from bus to bus
            a, b = m.elem_ends[along, 0], m.elem_ends[along, 1]
            half = np.full(len(along), self.LINE_PX)
            on = np.flatnonzero(shown[along])          # a switch: also around its blade
            if len(on):
                half[on] = at.radius[along[on]] * 1.15 + away
            xy = np.stack([at.bus_x[a], at.bus_y[a], at.bus_x[b], at.bus_y[b]], axis=1)
            one, two = strokes(xy, (-half[:, None],)), strokes(xy, (half[:, None],))
            out += [one, two, np.column_stack([one[:, :2], two[:, :2]]), np.column_stack([one[:, 2:], two[:, 2:]])]
        return np.concatenate(out)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        n = self.net
        if n.model is None or not (self.buses or self.elems):
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        t, view = painter.worldTransform(), view_of(painter)
        px = 1.0 / max(option.levelOfDetailFromTransform(t), 1e-12)
        d, pad = n.detail(view, px), 40.0 * px
        at = n.on_pixels(t, d.near, painter.device().devicePixelRatioF())
        j, e = self._in_view(view.adjusted(-pad, -pad, pad, pad))
        few = len(j) + len(e) <= self.MOST
        if few:
            xy = self.frames(j, e, at, d.shown, px)
        else:
            xy = n.segment_ends(np.flatnonzero(np.isin(n.seg_elem, e)), at, d.shown)
        painter.save()
        painter.resetTransform()
        painter.setPen(make_pen(FRAME_COLOR.rgba(), 1.5 if few else 3.0, cap=Qt.PenCapStyle.SquareCap))
        painter.drawLines(line_array(xy))
        painter.restore()
