"""Scalable circuit rendering.

No QGraphicsItem per element: a Python ``paint()`` costs ~10 us, so 100k items
would be unusable.  Instead :class:`NetworkItem` holds numpy arrays and draws
cached ``QPainterPath`` objects, one per visual group (style x colour), with
cosmetic pens.  Paths are rebuilt only when geometry or overlay change.
Bus markers and shunt glyphs appear only above a zoom threshold, culled with
numpy.  Picking is a vectorized nearest-segment / nearest-bus search.
"""

from __future__ import annotations

import numpy as np
from PyQt6.QtCore import QLineF, QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QGraphicsItem, QStyleOptionGraphicsItem

# Branch styles
S_LINE, S_XFMR, S_SERIES, S_DISABLED, S_OPEN = 0, 1, 2, 3, 4

STYLE_COLOR = {
    S_LINE: QColor("#3d5a80"), S_XFMR: QColor("#5c5c5c"), S_SERIES: QColor("#7a5195"),
    S_DISABLED: QColor("#b8b8b8"), S_OPEN: QColor("#9a9a9a"),
}
SELECT_COLOR = QColor("#ff8c00")
WIDTH_BY_PHASES = {1: 1.0, 2: 1.6}       # 3+ phases: 2.4 px


def kv_palette(kv: float) -> QColor:
    """Colour by voltage level (kV base) when no result overlay is shown."""
    if kv <= 0:
        return QColor("#3d5a80")
    if kv < 1.0:
        return QColor("#4d908e")       # LV
    if kv < 35.0:
        return QColor("#3d5a80")       # MV
    if kv < 100.0:
        return QColor("#9c4f96")       # HV
    return QColor("#c1121f")           # EHV


class NetworkItem(QGraphicsItem):
    def __init__(self):
        super().__init__()
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemUsesExtendedStyleOption, True)
        self._groups: list[tuple[QPen, np.ndarray, list]] = []
        self._bbox = (np.empty(0),) * 4
        self._rect = QRectF()
        self.x1 = self.y1 = self.x2 = self.y2 = np.empty(0)
        self.style = np.empty(0, np.int8)
        self.width = np.empty(0)
        self.base_color: list[QColor] = []
        self.overlay: list[QColor] | None = None
        self.overlay_width = None
        self.arrows = None
        self.bus_x = self.bus_y = np.empty(0)
        self.bus_color: list[QColor] | None = None
        self.shunt_x = self.shunt_y = np.empty(0)
        self.shunt_kind = np.empty(0, np.int8)

    # ------------------------------------------------------------ data
    def set_geometry(self, x1, y1, x2, y2, style, width, base_color, bus_x, bus_y, shunt_x, shunt_y, shunt_kind):
        self.prepareGeometryChange()
        if len(x1) != len(self.x1) or len(bus_x) != len(self.bus_x):
            # a different circuit: overlays of the previous one no longer apply
            self.overlay = self.overlay_width = self.arrows = None
            self.bus_color = None
        self.x1, self.y1, self.x2, self.y2 = (np.asarray(a, float) for a in (x1, y1, x2, y2))
        self.style, self.width, self.base_color = np.asarray(style), np.asarray(width), list(base_color)
        self.bus_x, self.bus_y = np.asarray(bus_x, float), np.asarray(bus_y, float)
        self.shunt_x, self.shunt_y, self.shunt_kind = (np.asarray(a) for a in (shunt_x, shunt_y, shunt_kind))
        xs = np.concatenate([self.x1, self.x2, self.bus_x]) if len(self.bus_x) or len(self.x1) else np.zeros(1)
        ys = np.concatenate([self.y1, self.y2, self.bus_y]) if len(self.bus_y) or len(self.y1) else np.zeros(1)
        w = float(xs.max() - xs.min())
        h = float(ys.max() - ys.min())
        if max(w, h) < 1e-6:                     # a single bus (new circuit): give the view some room
            w = h = 10.0
        w, h = max(w, 1e-9), max(h, 1e-9)
        m = 0.02 * max(w, h)
        cx, cy = (float(xs.max()) + float(xs.min())) / 2, (float(ys.max()) + float(ys.min())) / 2
        self._rect = QRectF(cx - w / 2 - m, cy - h / 2 - m, w + 2 * m, h + 2 * m)
        self._rebuild()

    def set_overlay(self, branch_colors: list[QColor] | None, bus_colors: list[QColor] | None = None,
                    widths: np.ndarray | None = None, arrows: np.ndarray | None = None):
        """``widths``: per-branch pixel widths (flow); ``arrows``: per-branch +1/-1/0
        (direction of active power at terminal 1)."""
        self.overlay = branch_colors
        self.bus_color = bus_colors
        self.overlay_width = widths
        self.arrows = arrows
        self._rebuild()

    def _rebuild(self) -> None:
        """Group segments by pen; keep a cached QLineF list per group.

        ``drawLines`` with a cached list is ~10x faster than stroking one
        QPainterPath made of thousands of sub-paths with antialiasing.
        """
        groups: dict[tuple, list[int]] = {}
        colors = self.overlay if self.overlay is not None else self.base_color
        for i in range(len(self.x1)):
            st = int(self.style[i])
            col = STYLE_COLOR[st] if st in (S_DISABLED, S_OPEN) else colors[i]
            w = float(self.overlay_width[i]) if self.overlay_width is not None else float(self.width[i])
            groups.setdefault((col.rgba(), round(w, 1), st), []).append(i)
        self._groups = []
        for (rgba, width, st), idx in groups.items():
            pen = QPen(QColor.fromRgba(rgba), width + (1.0 if st == S_XFMR else 0.0))
            pen.setCosmetic(True)
            if st in (S_DISABLED, S_OPEN):
                pen.setStyle(Qt.PenStyle.DashLine)
            ia = np.array(idx, dtype=np.int64)
            lines = [QLineF(self.x1[i], self.y1[i], self.x2[i], self.y2[i]) for i in idx]
            self._groups.append((pen, ia, lines))
        lo_x, hi_x = np.minimum(self.x1, self.x2), np.maximum(self.x1, self.x2)
        lo_y, hi_y = np.minimum(self.y1, self.y2), np.maximum(self.y1, self.y2)
        self._bbox = (lo_x, hi_x, lo_y, hi_y)
        self.update()

    # --------------------------------------------------------- painting
    def boundingRect(self) -> QRectF:
        return self._rect

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget=None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = option.exposedRect
        if self._groups:
            lo_x, hi_x, lo_y, hi_y = self._bbox
            vis = (hi_x >= r.left()) & (lo_x <= r.right()) & (hi_y >= r.top()) & (lo_y <= r.bottom())
            nvis = int(vis.sum())
            cap = Qt.PenCapStyle.FlatCap if nvis > 2000 else Qt.PenCapStyle.RoundCap
            everything = nvis == len(vis)
            for pen, idx, lines in self._groups:
                pen.setCapStyle(cap)
                painter.setPen(pen)
                if everything:
                    painter.drawLines(lines)
                else:
                    sel = np.flatnonzero(vis[idx])
                    if len(sel):
                        painter.drawLines([lines[k] for k in sel.tolist()])
        lod = option.levelOfDetailFromTransform(painter.worldTransform())
        px = 1.0 / max(lod, 1e-12)                   # scene units per pixel
        if self.arrows is not None and self._groups:
            self._paint_arrows(painter, vis, px)
        if not len(self.bus_x):
            return
        vis = np.flatnonzero((self.bus_x >= r.left()) & (self.bus_x <= r.right()) &
                             (self.bus_y >= r.top()) & (self.bus_y <= r.bottom()))
        if not 0 < len(vis) <= 1500:                 # markers only when zoomed in enough
            return
        s = 3.0 * px
        painter.setPen(Qt.PenStyle.NoPen)
        by_color: dict[int, list[QRectF]] = {}
        for j in vis.tolist():
            rgba = self.bus_color[j].rgba() if self.bus_color else 0xFF2B2D42
            by_color.setdefault(rgba, []).append(QRectF(self.bus_x[j] - s, self.bus_y[j] - s, 2 * s, 2 * s))
        for rgba, rects in by_color.items():
            painter.setBrush(QBrush(QColor.fromRgba(rgba)))
            painter.drawRects(rects)
        self._paint_shunts(painter, r, px)

    def _paint_arrows(self, painter: QPainter, vis: np.ndarray, px: float) -> None:
        idx = np.flatnonzero(vis & (self.arrows != 0))
        if not 0 < len(idx) <= 3000:
            return
        dx, dy = self.x2 - self.x1, self.y2 - self.y1
        length = np.hypot(dx, dy)
        s = 6.0 * px
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor("#1d3557")))
        for i in idx.tolist():
            if length[i] < 4 * s:
                continue
            ux, uy = dx[i] / length[i] * self.arrows[i], dy[i] / length[i] * self.arrows[i]
            mx, my = (self.x1[i] + self.x2[i]) / 2, (self.y1[i] + self.y2[i]) / 2
            path = QPainterPath(QPointF(mx + ux * s, my + uy * s))
            path.lineTo(QPointF(mx - ux * s - uy * s * 0.7, my - uy * s + ux * s * 0.7))
            path.lineTo(QPointF(mx - ux * s + uy * s * 0.7, my - uy * s - ux * s * 0.7))
            path.closeSubpath()
            painter.drawPath(path)

    def _paint_shunts(self, painter: QPainter, r: QRectF, px: float) -> None:
        if not len(self.shunt_x):
            return
        vis = np.flatnonzero((self.shunt_x >= r.left()) & (self.shunt_x <= r.right()) &
                             (self.shunt_y >= r.top()) & (self.shunt_y <= r.bottom()))
        if len(vis) > 3000:
            return
        pen = QPen(QColor("#6c757d"), 1.0)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        s = 4.0 * px
        for k in vis.tolist():
            x, y = float(self.shunt_x[k]), float(self.shunt_y[k])
            kind = int(self.shunt_kind[k])
            if kind == 0:                                   # load: triangle
                path = QPainterPath(QPointF(x - s, y + s))
                path.lineTo(x + s, y + s)
                path.lineTo(x, y + 2.6 * s)
                path.closeSubpath()
                painter.drawPath(path)
            elif kind == 1:                                 # generation / DER: circle
                painter.drawEllipse(QPointF(x, y + 1.8 * s), s, s)
            elif kind == 2:                                 # capacitor / reactor: double bar
                painter.drawLine(QPointF(x - s, y + 1.2 * s), QPointF(x + s, y + 1.2 * s))
                painter.drawLine(QPointF(x - s, y + 1.8 * s), QPointF(x + s, y + 1.8 * s))
            else:                                           # source / other: square
                painter.drawRect(QRectF(x - s, y + s, 2 * s, 2 * s))

    # ---------------------------------------------------------- picking
    def pick(self, x: float, y: float, tol: float) -> tuple[str, int] | None:
        if len(self.bus_x):
            d2 = (self.bus_x - x) ** 2 + (self.bus_y - y) ** 2
            j = int(np.argmin(d2))
            if d2[j] <= tol * tol:
                return "bus", j
        if len(self.x1):
            dx, dy = self.x2 - self.x1, self.y2 - self.y1
            ll = dx * dx + dy * dy
            t = np.clip(((x - self.x1) * dx + (y - self.y1) * dy) / np.where(ll > 0, ll, 1.0), 0.0, 1.0)
            px, py = self.x1 + t * dx, self.y1 + t * dy
            d2 = (px - x) ** 2 + (py - y) ** 2
            i = int(np.argmin(d2))
            if d2[i] <= tol * tol:
                return "branch", i
        return None


class SelectionItem(QGraphicsItem):
    """Highlight of the current selection (a few segments and/or buses)."""

    def __init__(self):
        super().__init__()
        self.setZValue(10)
        self._segs: list[tuple[float, float, float, float]] = []
        self._pts: list[tuple[float, float]] = []
        self._rect = QRectF()

    def set_selection(self, segs, pts) -> None:
        self.prepareGeometryChange()
        self._segs, self._pts = list(segs), list(pts)
        xs = [s[0] for s in self._segs] + [s[2] for s in self._segs] + [p[0] for p in self._pts]
        ys = [s[1] for s in self._segs] + [s[3] for s in self._segs] + [p[1] for p in self._pts]
        if xs:
            w, h = max(xs) - min(xs), max(ys) - min(ys)
            m = max(w, h, 1e-6) * 0.5 + 1e-6
            self._rect = QRectF(min(xs) - m, min(ys) - m, w + 2 * m, h + 2 * m)
        else:
            self._rect = QRectF()
        self.update()

    def boundingRect(self) -> QRectF:
        return self._rect

    def paint(self, painter: QPainter, option, widget=None) -> None:
        pen = QPen(SELECT_COLOR, 5.0)
        pen.setCosmetic(True)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        for x1, y1, x2, y2 in self._segs:
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        lod = option.levelOfDetailFromTransform(painter.worldTransform())
        s = 6.0 / max(lod, 1e-12)
        painter.setBrush(QBrush(SELECT_COLOR))
        for x, y in self._pts:
            painter.drawEllipse(QPointF(x, y), s, s)
