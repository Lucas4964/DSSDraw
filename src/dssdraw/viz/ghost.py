"""Preview graphics: what a click would create, and what the engine has not confirmed yet.

A line drawn click after click is a green dashed one.  A component chosen in a menu looks like
what it will be, in the frame of what is selected, until it is put in its place (``solid``)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from PyQt6.QtCore import QLineF, QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QFontMetricsF, QPainter, QPen
from PyQt6.QtWidgets import QGraphicsItem

from . import symbols
from .network import (CAP_PX, FRAME_COLOR, INK_RGBA, STROKES, SYMBOL_PX, THIN_PX, WIRE_PX, NetworkItem, line_array, make_pen,
                      on_pixel, strokes)

GHOST = QColor("#00a000")
AWAY_PX, LINE_PX = 5.0, 6.0        # from a component to its frame; from the middle of a line


@dataclass
class Shape:
    """Scene coordinates; the symbol radius is limited on the screen like the real one."""
    wires: list = field(default_factory=list)          # (x1, y1, x2, y2)
    symbol: tuple | None = None                        # (kind, x, y, radius, angle)
    dots: list = field(default_factory=list)           # new buses
    ring: tuple | None = None                          # an existing bus that will be used
    label: tuple | None = None                         # (text, x, y)
    solid: bool = False                                # like the real one:
    ends: list = field(default_factory=list)           # ... the terminals, wired to the symbol
    phases: int = 3
    hangs: bool = False                                # ... from a bus
    frame: bool = False
    note: str = ""                                     # beside the frame


class GhostItem(QGraphicsItem):
    def __init__(self, net: NetworkItem, z: float, alpha: int):
        super().__init__()
        self.net = net                                 # the lines and buses look like the ones there
        self.setZValue(z)
        self.color = QColor(GHOST)
        self.color.setAlpha(alpha)
        self.shapes: list[Shape] = []
        self.area = QRectF()

    def set_shapes(self, shapes: list[Shape]) -> None:
        if not shapes and not self.shapes:
            return
        self.shapes = list(shapes)
        self.update()

    def set_area(self, rect: QRectF) -> None:
        self.prepareGeometryChange()
        self.area = rect

    def boundingRect(self) -> QRectF:
        return self.area

    def paint(self, painter: QPainter, option, widget=None) -> None:
        if not self.shapes:
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        px = 1.0 / max(option.levelOfDetailFromTransform(painter.worldTransform()), 1e-12)
        for s in self.shapes:
            if s.solid:
                self._draw_solid(painter, s, px)
                self._draw_ring(painter, s, px)
                continue
            pen = QPen(self.color, 1.5)
            pen.setCosmetic(True)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if s.wires:
                painter.drawLines([QLineF(*w) for w in s.wires])
            if s.symbol is not None:
                kind, x, y, radius, angle = s.symbol
                symbols.draw(painter, kind, x, y, min(radius, CAP_PX * px), angle, self.color, 1.5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(self.color))
            for x, y in s.dots:
                painter.drawEllipse(QPointF(x, y), 3.2 * px, 3.2 * px)
            self._draw_ring(painter, s, px)
            if s.label is not None:
                text, x, y = s.label
                p = painter.worldTransform().map(QPointF(x, y))
                self._draw_label(painter, text, p.x() + 14, p.y() + 12)

    def _draw_ring(self, painter: QPainter, s: Shape, px: float) -> None:
        if s.ring is not None:
            pen = QPen(self.color, 1.5)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(*s.ring), 8.0 * px, 8.0 * px)

    def _draw_solid(self, painter: QPainter, s: Shape, px: float) -> None:
        """On the screen, with the strokes and the places of the drawing."""
        t, dpr = painter.worldTransform(), painter.device().devicePixelRatioF()

        def at(x: float, y: float) -> np.ndarray:
            return np.array([on_pixel(x, t.m11(), t.dx(), dpr), on_pixel(y, t.m22(), t.dy(), dpr)])

        ink = QColor.fromRgba(INK_RGBA)
        painter.save()
        painter.resetTransform()
        painter.setOpacity(self.color.alphaF())
        lines = np.array([np.r_[at(a, b), at(c, d)] for a, b, c, d in s.wires]).reshape(-1, 4)
        points = [at(x, y) for x, y in s.ends]
        if s.symbol is not None:
            kind, x, y, radius, angle = s.symbol
            sym, (cx, cy) = symbols.SYMBOLS[kind], at(x, y)
            r = min(radius / px, CAP_PX)
            k, angle = r / symbols.R, sym.angle(angle, s.hangs)
            c, sn = math.cos(angle), math.sin(angle)

            def on(u: float, v: float) -> np.ndarray:
                return np.array([cx + k * (c * u - sn * v), cy + k * (sn * u + c * v)])

            if len(lines) and any(sym.gap):                         # a switch takes a part of its line
                lines = np.array([np.r_[lines[0, :2], on(sym.gap[0], 0)], np.r_[on(sym.gap[1], 0), lines[0, 2:]]])
            painter.setPen(make_pen(INK_RGBA, float(WIRE_PX[s.phases - 1])))
            painter.drawLines(line_array(np.array([np.r_[p, on(*q)] for p, q in zip(points, sym.port_array)]).reshape(-1, 4)))
            symbols.draw(painter, kind, cx, cy, r, angle, ink, SYMBOL_PX, signs=True)
            around = np.concatenate([[on(u, v) for u, v in sym.outline], np.array([cx, cy]) + k * sym.upright_outline])
            points += [around.min(axis=0), around.max(axis=0)]
        if len(lines):
            thin = s.phases in STROKES and not self.net.thick
            painter.setPen(make_pen(INK_RGBA, THIN_PX if thin else float(WIRE_PX[s.phases - 1])))
            painter.drawLines(line_array(strokes(lines, STROKES[s.phases]) if thin else lines))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(ink))
        for x, y in s.dots:
            painter.drawEllipse(QPointF(*at(x, y)), self.net.dot(px), self.net.dot(px))
        if s.frame:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(make_pen(FRAME_COLOR.rgba(), 1.5, cap=Qt.PenCapStyle.SquareCap))
            if len(lines):                                          # along the line, as when it is selected
                whole = np.array([np.r_[lines[0, :2], lines[-1, 2:]]])
                half = LINE_PX if s.symbol is None else CAP_PX * 1.15 + AWAY_PX
                (one,), (two,) = strokes(whole, (-half,)), strokes(whole, (half,))
                painter.drawLines(line_array(np.array([one, two, np.r_[one[:2], two[:2]], np.r_[one[2:], two[2:]]])))
                corner = np.array([max(one[0], one[2], two[0], two[2]), min(one[1], one[3], two[1], two[3])])
            else:
                low, high = np.floor(np.min(points, axis=0) - AWAY_PX) + 0.5, np.floor(np.max(points, axis=0) + AWAY_PX) + 0.5
                painter.drawRect(QRectF(QPointF(*low), QPointF(*high)))
                corner = np.array([high[0], low[1]])
            if s.note:
                painter.setOpacity(1.0)
                self._draw_label(painter, s.note, corner[0] + 6, corner[1])
        painter.restore()

    @staticmethod
    def _draw_label(painter: QPainter, text: str, x: float, y: float) -> None:
        """A tip at a place of the screen."""
        painter.save()
        painter.resetTransform()
        box = QFontMetricsF(painter.font()).boundingRect(text).adjusted(-3, -1, 3, 1)
        box.moveTopLeft(QPointF(round(x) + 0.5, round(y) + 0.5))
        painter.setPen(QPen(QColor("#767676"), 1.0))                # like a tip of Windows
        painter.setBrush(QColor("#ffffe1"))
        painter.drawRect(box)
        painter.setPen(QColor("#000000"))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()
