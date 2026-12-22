"""Preview graphics: what a click would create, and what the engine has not confirmed yet."""

from __future__ import annotations

from dataclasses import dataclass, field

from PyQt6.QtCore import QLineF, QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QFontMetricsF, QPainter, QPen
from PyQt6.QtWidgets import QGraphicsItem

from . import symbols
from .network import CAP_PX

GHOST = QColor("#e85d04")


@dataclass
class Shape:
    """Scene coordinates; the symbol radius is limited on the screen like the real one."""
    wires: list = field(default_factory=list)          # (x1, y1, x2, y2)
    symbol: tuple | None = None                        # (kind, x, y, radius, angle)
    dots: list = field(default_factory=list)           # new buses
    ring: tuple | None = None                          # an existing bus that will be used
    label: tuple | None = None                         # (text, x, y)


class GhostItem(QGraphicsItem):
    def __init__(self, z: float, alpha: int):
        super().__init__()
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
            pen = QPen(self.color, 1.8)
            pen.setCosmetic(True)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if s.wires:
                painter.drawLines([QLineF(*w) for w in s.wires])
            if s.symbol is not None:
                kind, x, y, radius, angle = s.symbol
                symbols.draw(painter, kind, x, y, min(radius, CAP_PX * px), angle, self.color, 1.8)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(self.color))
            r = 4.0 * px
            for x, y in s.dots:
                painter.drawRect(QRectF(x - r, y - r, 2 * r, 2 * r))
            if s.ring is not None:
                pen = QPen(self.color, 2.5)
                pen.setCosmetic(True)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(QPointF(*s.ring), 9.0 * px, 9.0 * px)
            if s.label is not None:
                self._draw_label(painter, *s.label)

    @staticmethod
    def _draw_label(painter: QPainter, text: str, x: float, y: float) -> None:
        p = painter.worldTransform().map(QPointF(x, y))
        painter.save()
        painter.resetTransform()
        box = QFontMetricsF(painter.font()).boundingRect(text).adjusted(-5, -2, 5, 2)
        box.moveTopLeft(p + QPointF(14, 12))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 225))
        painter.drawRoundedRect(box, 3, 3)
        painter.setPen(QColor("#9d3c00"))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()
