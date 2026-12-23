"""Texts beside the buses and elements of the diagram: the names of the buses, those of the
elements and the calculated values, each in its colour.

Each one takes the first free place around what it names: not over a symbol, a bus marker
or a text placed before it (the buses come first), and over a line only if there is no
other.  What finds no place is left out, so the texts come and go with the zoom.  Places are
chosen for an area around the view, which serves until the view leaves it: panning does not
make the texts move.  While something is dragged, its texts go along and the others stay.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPixmap

from ..model.circuit import ATTACHED, NO_ROLE, SHUNT, CircuitModel, phase_names

FONT_PX = 11
MAX_LABELS = 1200                    # more candidates than this in the area: none
MAX_PICTURES = 4000                  # texts kept drawn
SHORTEST_LINE_PX = 34.0
AROUND = 0.25                        # how much of a view the area goes beyond each side of it
CELL_PX = 2.0                        # precision of the free places
BUS_INK, ELEMENT_INK, VALUE_INK, PAPER = "#800000", "#000080", "#008000", "#ffffff"

BUS, SYMBOL, SEGMENT = range(3)


@dataclass(slots=True)
class Label:
    text: str
    kind: int                        # what it belongs to, and its index in the network
    of: int
    x: float                         # scene point it belongs to
    y: float
    dx: float                        # top left corner from there, in pixels
    dy: float
    w: float
    h: float


def _font() -> QFont:
    f = QFont()
    f.setPixelSize(FONT_PX)
    return f


class Labels:
    def __init__(self):
        self.serial = 0                          # changes with the places
        self._metrics: QFontMetricsF | None = None
        self._widths: dict[str, float] = {}
        self._pictures: dict[tuple[str, str], QPixmap] = {}
        self._dpr = 1.0
        self.set_texts(None, None)

    def set_texts(self, bus: list[str] | None, elem: list[str] | None, short: list[str] | None = None,
                  values: bool = False) -> None:
        """The text of each bus and element ("" for none); ``short``: what to write beside an
        element if its text does not fit; ``values``: they are results, not names."""
        self.bus, self.elem = bus, elem
        self.inks = (VALUE_INK, VALUE_INK) if values else (BUS_INK, ELEMENT_INK)
        self.short = short if short is not None else elem
        self._named_bus, self._named_elem = (np.array([bool(t) for t in texts], bool) if texts is not None else None
                                             for texts in (bus, elem))
        self.forget()

    def forget(self) -> None:
        """Something moved or changed: choose the places again."""
        self._for: tuple | None = None
        self._px = 0.0
        self._area = QRectF()
        self._placed: list[Label] = []

    def follow(self, net) -> None:
        """Something is being dragged: each text stays beside what it belongs to."""
        for lb in self._placed:
            if lb.kind == BUS:
                lb.x, lb.y = float(net.bus_x[lb.of]), float(net.bus_y[lb.of])
            elif lb.kind == SYMBOL:
                lb.x, lb.y = float(net.sym_x[lb.of]), float(net.sym_y[lb.of])
            else:
                lb.x, lb.y = float(net.x1[lb.of] + net.x2[lb.of]) / 2, float(net.y1[lb.of] + net.y2[lb.of]) / 2

    def width(self, text: str) -> float:
        w = self._widths.get(text)
        if w is None:
            if self._metrics is None:
                self._metrics = QFontMetricsF(_font())
                self.height = self._metrics.height()
            w = self._widths[text] = self._metrics.horizontalAdvance(text) + 4
        return w

    def place(self, net, view: QRectF, px: float, shown: np.ndarray, crowded: bool, buses: bool) -> list[Label]:
        """The texts that fit in ``view`` and around it, at ``px`` scene units per pixel."""
        if self.bus is None and self.elem is None:
            return []
        at = (crowded, buses)
        # (the same zoom, told by the window or by the painter, differs in the last bit)
        if self._for != at or abs(px - self._px) > 1e-9 * px or not self._area.contains(view):
            w, h = view.width() * AROUND, view.height() * AROUND
            self._for, self._px, self._area = at, px, view.adjusted(-w, -h, w, h)
            self._placed = self._choose(net, self._area, px, shown, buses)
            self.serial += 1
        return self._placed

    def _choose(self, net, area: QRectF, px: float, shown: np.ndarray, buses: bool) -> list[Label]:
        x0, y0, x1, y1 = area.left(), area.top(), area.right(), area.bottom()

        def within(x, y):
            return (x >= x0) & (x <= x1) & (y >= y0) & (y <= y1)

        room = _Room(x0, y0, px, area)
        near_bus = np.flatnonzero(within(net.bus_x, net.bus_y)) if buses else np.empty(0, np.int64)
        near_sym = np.flatnonzero(shown & within(net.sym_x, net.sym_y))
        boxes = np.stack(net.box(near_sym, net.radius(px)[near_sym] / px), axis=1)       # of the symbols, in pixels
        for x, y, (l, t, r, b) in zip(net.sym_x[near_sym].tolist(), net.sym_y[near_sym].tolist(), boxes.tolist()):
            room.take(x, y, l, t, r - l, b - t)
        for x, y in zip(net.bus_x[near_bus].tolist(), net.bus_y[near_bus].tolist()):
            room.take(x, y, -3, -3, 6, 6)

        room.draw(*self._wires(net, px, shown, area, near_sym))
        wanted: list[tuple] = []                 # (texts, kind, index, x, y, places around it)
        if self.bus is not None:
            j = near_bus[self._named_bus[near_bus]]
            if len(j) <= MAX_LABELS:
                wanted += [((self.bus[k],), BUS, k, float(net.bus_x[k]), float(net.bus_y[k]), _beside_point) for k in j.tolist()]
        if self.elem is not None:
            on = np.flatnonzero(self._named_elem[near_sym])
            on = on[np.argsort(net.model.elem_role[near_sym[on]] == ATTACHED, kind="stable")]     # controls last
            wanted += self._beside_symbols(net, near_sym[on], boxes[on])
            wanted += self._along_lines(net, within, shown, px)
        out: list[Label] = []
        for texts, kind, of, x, y, around in wanted:
            for text in dict.fromkeys(texts):
                if not text:
                    continue
                w, at = self.width(text), None
                h = self.height
                for d in around(w, h):
                    free, clear = room.free(x, y, *d, w, h)
                    if clear or free and at is None:
                        at = d
                    if clear:
                        break
                if at is not None:
                    room.take(x, y, *at, w, h)
                    out.append(Label(text, kind, of, x, y, *at, w, h))
                    break
        return out

    @staticmethod
    def _wires(net, px: float, shown: np.ndarray, area: QRectF, near_sym: np.ndarray) -> np.ndarray:
        """Ends (x1, y1, x2, y2) of the lines and wires of an area, one row each."""
        sh, at = near_sym[net.model.elem_role[near_sym] == SHUNT], net.in_scene(px)
        return np.concatenate([net.segment_ends(np.flatnonzero(net._segments_in(area)), at, shown), net.shunt_wires(sh, at)]).T

    def _beside_symbols(self, net, e, boxes) -> list[tuple]:
        if len(e) > MAX_LABELS:
            return []
        out = []
        for i, box, a in zip(e.tolist(), boxes.tolist(), net.sym_angle[e].tolist()):
            wires = ((-math.cos(a), -math.sin(a)),)                    # where they leave the symbol
            if net.model.elem_role[i] != SHUNT:
                wires += ((math.cos(a), math.sin(a)),)
            out.append(((self.elem[i], self.short[i]), SYMBOL, i, float(net.sym_x[i]), float(net.sym_y[i]),
                        lambda w, h, box=box, wires=wires: _beside_symbol(w, h, box, wires)))
        return out

    def _along_lines(self, net, within, shown, px) -> list[tuple]:
        if not len(net.seg_a) or net.step < px:                 # (from so far, only a stray long line would have one)
            return []
        e = net.seg_elem
        x, y = (net.x1 + net.x2) / 2, (net.y1 + net.y2) / 2
        dx, dy = net.x2 - net.x1, net.y2 - net.y1
        length = np.hypot(dx, dy)
        k = np.flatnonzero((net.seg_b >= 0) & self._named_elem[e] & ~shown[e] & (length >= SHORTEST_LINE_PX * px) & within(x, y))
        if len(k) > MAX_LABELS:
            return []
        out = []
        for g, i, xk, yk, nx, ny, long in zip(k.tolist(), e[k].tolist(), x[k].tolist(), y[k].tolist(), (-dy[k] / length[k]).tolist(),
                                           (dx[k] / length[k]).tolist(), (length[k] / px).tolist()):
            texts = tuple(t for t in (self.elem[i], self.short[i]) if self.width(t) <= 1.5 * long)
            out.append((texts, SEGMENT, g, xk, yk, lambda w, h, nx=nx, ny=ny, long=long: _beside_line(w, h, nx, ny, long)))
        return out

    # -------------------------------------------------------------- drawing
    def paint(self, painter: QPainter, labels: list[Label], area: QRectF) -> None:
        """Draw the labels that touch ``area`` (scene coordinates)."""
        if not labels:
            return
        dpr = painter.device().devicePixelRatioF()
        if dpr != self._dpr or len(self._pictures) > MAX_PICTURES:
            self._pictures.clear()
            self._dpr = dpr
        t = painter.worldTransform()
        part = t.mapRect(area)
        painter.save()
        painter.resetTransform()
        for lb in labels:
            p = t.map(QPointF(lb.x, lb.y))
            # on whole pixels: sharp, and the same whatever part is repainted
            x, y = round((p.x() + lb.dx) * dpr) / dpr, round((p.y() + lb.dy) * dpr) / dpr
            if part.intersects(QRectF(x - 2, y - 2, lb.w + 4, lb.h + 4)):
                painter.drawPixmap(QPointF(x - 1, y - 1), self._picture(lb))
        painter.restore()

    def _picture(self, lb: Label) -> QPixmap:
        """The text drawn once, with a thin white halo that keeps it readable over a line."""
        key = lb.text, self.inks[lb.kind != BUS]
        pm = self._pictures.get(key)
        if pm is None:
            pm = self._pictures[key] = QPixmap(math.ceil((lb.w + 2) * self._dpr), math.ceil((lb.h + 2) * self._dpr))
            pm.setDevicePixelRatio(self._dpr)
            pm.fill(Qt.GlobalColor.transparent)
            q = QPainter(pm)
            q.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            q.setFont(_font())
            box = QRectF(1, 1, lb.w, lb.h)
            q.setPen(QColor(PAPER))
            for ox, oy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                q.drawText(box.translated(ox, oy), Qt.AlignmentFlag.AlignCenter, lb.text)
            q.setPen(QColor(key[1]))
            q.drawText(box, Qt.AlignmentFlag.AlignCenter, lb.text)
            q.end()
        return pm


class _Room:
    """The free places of an area, on a grid of small cells."""

    def __init__(self, x0: float, y0: float, px: float, area: QRectF):
        self.x0, self.y0, self.k = x0, y0, 1.0 / (px * CELL_PX)
        self.taken = np.zeros((int(area.height() * self.k) + 2, int(area.width() * self.k) + 2), bool)
        self.lines = np.zeros_like(self.taken)

    def _cells(self, x, y, dx, dy, w, h) -> tuple[slice, slice]:
        c, r = (x - self.x0) * self.k + dx / CELL_PX, (y - self.y0) * self.k + dy / CELL_PX
        return (slice(max(int(r), 0), max(int(r + h / CELL_PX) + 1, 0)),
                slice(max(int(c), 0), max(int(c + w / CELL_PX) + 1, 0)))

    def take(self, *box) -> None:
        self.taken[self._cells(*box)] = True

    def draw(self, x1, y1, x2, y2) -> None:
        """Mark the cells under some lines."""
        rows, cols = self.lines.shape
        x1, x2, y1, y2 = ((v - o) * self.k for v, o in ((x1, self.x0), (x2, self.x0), (y1, self.y0), (y2, self.y0)))
        near = (np.maximum(x1, x2) >= 0) & (np.minimum(x1, x2) < cols) & (np.maximum(y1, y2) >= 0) & (np.minimum(y1, y2) < rows)
        x1, y1, dx, dy = x1[near], y1[near], (x2 - x1)[near], (y2 - y1)[near]
        # only the part inside the area, a point in each cell
        with np.errstate(divide="ignore", invalid="ignore"):
            tx, ty = np.sort([-x1 / dx, (cols - x1) / dx], axis=0), np.sort([-y1 / dy, (rows - y1) / dy], axis=0)
        t0 = np.fmax(np.fmax(np.where(dx == 0, 0.0, tx[0]), np.where(dy == 0, 0.0, ty[0])), 0.0)
        t1 = np.fmin(np.fmin(np.where(dx == 0, 1.0, tx[1]), np.where(dy == 0, 1.0, ty[1])), 1.0)
        ok = t1 > t0
        x1, y1, dx, dy, t0, t1 = (v[ok] for v in (x1, y1, dx, dy, t0, t1))
        n = (np.maximum(np.abs(dx), np.abs(dy)) * (t1 - t0)).astype(np.int64) + 2
        if not len(n):
            return
        i = np.repeat(np.arange(len(n)), n)
        t = t0[i] + (np.arange(len(i)) - np.repeat(np.cumsum(n) - n, n)) / (n[i] - 1) * (t1 - t0)[i]
        self.lines[np.clip((y1[i] + t * dy[i]).astype(np.int64), 0, rows - 1),
                   np.clip((x1[i] + t * dx[i]).astype(np.int64), 0, cols - 1)] = True

    def free(self, *box) -> tuple[bool, bool]:
        """Whether nothing is there, and whether no line passes either."""
        at = self._cells(*box)
        ok = not self.taken[at].any()
        return ok, ok and not self.lines[at].any()


def _beside_point(w, h):
    """The corners, clear of the three strokes of a line."""
    return (5, -h - 4), (5, 3), (-w - 5, -h - 4), (-w - 5, 3)


def _beside_symbol(w, h, box, wires):
    """Right, left, below, above, then the corners; the sides with a wire go last.
    ``box``: left, top, right and bottom of the symbol from its centre."""
    l, t, r, b = box
    x, y = (l + r) / 2, (t + b) / 2                      # its middle
    places = [((1, 0), (r + 2, y - h / 2)), ((-1, 0), (l - 2 - w, y - h / 2)), ((0, 1), (x - w / 2, b + 2)),
              ((0, -1), (x - w / 2, t - 2 - h)), ((0.7, 0.7), (0.8 * r, 0.8 * b)), ((0.7, -0.7), (0.8 * r, 0.8 * t - h)),
              ((-0.7, 0.7), (0.8 * l - w, 0.8 * b)), ((-0.7, -0.7), (0.8 * l - w, 0.8 * t - h))]
    return [at for (ux, uy), at in sorted(places, key=lambda p: any(p[0][0] * x + p[0][1] * y > 0.75 for x, y in wires))]


def _beside_line(w, h, nx, ny, long):
    """On both sides of its middle, then somewhat nearer to one of its ends."""
    d = abs(nx) * w / 2 + abs(ny) * h / 2 + 4
    along = max(long - abs(ny) * w - abs(nx) * h, 0.0) / 2
    return tuple((s * nx * d + k * along * ny - w / 2, s * ny * d - k * along * nx - h / 2)
                 for k in (0.0, 0.5, -0.5, 0.9, -0.9) for s in (-1, 1))


# ------------------------------------------------------------------ what they say
def phase_marks(m: CircuitModel) -> list[str]:
    """The phases of the elements that do not use just the three of them."""
    cache: dict[tuple, str] = {}
    out = []
    for role, specs, phases in zip(m.elem_role.tolist(), m.elem_specs, m.elem_phases.tolist()):
        if role in (NO_ROLE, ATTACHED):
            out.append("")
            continue
        key = (role == SHUNT, phases, *[s[s.find("."):] if "." in s else "" for s in specs])
        text = cache.get(key)
        if text is None:
            ends = [{p for p in phase_names("x" + s, phases).split() if p != "gnd"} for s in key[2:]]
            if role == SHUNT:                                  # both terminals on one bus
                ends = [set().union(*ends)]
            ends = [sorted(e, key=lambda p: ("ABCN".find(p) % 9, p)) for e in ends]
            names = list(dict.fromkeys("".join(e) if all(len(p) == 1 and p in "ABCN" for p in e) else ".".join(e)
                                       for e in ends if e))
            text = cache[key] = "" if names == ["ABC"] else "/".join(names)
        out.append(text)
    return out


def element_names(m: CircuitModel, marks: list[str]) -> list[str]:
    """Names without the class, with the phases."""
    return [n.partition(".")[2] + (f" ({p})" if p else "") for n, p in zip(m.elem_names, marks)]


def power(kw: float, unit: str = "W") -> str:
    """Three significant digits: 3.58 MW, 170 kW, 1.25 kW, 0 kW."""
    prefix, v = ("M", kw / 1000.0) if abs(kw) >= 999.5 else ("k", kw)
    if abs(v) < 0.005:
        return f"0 {prefix}{unit}"
    digits = 2 - math.floor(math.log10(abs(v)))
    return f"{round(v, digits):.{min(max(digits, 0), 2)}f} {prefix}{unit}"


def bus_values(vmin: np.ndarray, vmax: np.ndarray) -> list[str]:
    """Voltage in pu, or the lowest and the highest phase if they differ."""
    return ["" if lo != lo else f"{lo:.3f} pu" if hi - lo < 0.0005 else f"{lo:.3f}\u2013{hi:.3f} pu"
            for lo, hi in zip(vmin.tolist(), vmax.tolist())]


def element_value(m: CircuitModel, i: int, kw: dict[str, float], kvar: dict[str, float], loading: dict[str, float]) -> str:
    """Power, and how loaded it is (each by the name of the element, in small letters).  Loads
    show what they take, sources and generators what they give; capacitors and reactors on one
    bus, their kvar."""
    name = m.elem_names[i].lower()
    if name not in kw or m.elem_role[i] == ATTACHED:
        return ""
    if m.elem_role[i] == SHUNT and m.elem_class[i].lower() in ("capacitor", "reactor"):
        return power(abs(kvar.get(name, 0.0)), "var")
    pct = loading.get(name)
    return power(kw[name]) + (f", {pct:.0f}%" if pct is not None and pct == pct else "")


def element_values(m: CircuitModel, kw: dict[str, float], kvar: dict[str, float], loading: dict[str, float]) -> list[str]:
    return [element_value(m, i, kw, kvar, loading) for i in range(len(m.elem_names))]
