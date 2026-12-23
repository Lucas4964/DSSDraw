"""Handles at the terminals of the selected element: dragging one to another bus reconnects it."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPen
from PyQt6.QtWidgets import QGraphicsItem

from ..model.circuit import ATTACHED, LINE, NO_ROLE
from .network import FRAME_COLOR, NetworkItem, view_of

AWAY_PX, HALF_PX, PICK_PX = 14.0, 3.0, 7.0        # from the bus; half its size; how near a click must be
SHORTEST_PX = 6.0                                 # nearer than this to the bus it would cover it


@dataclass
class Handle:
    elem: int
    bus: int                                      # what the terminal is connected to
    x: float
    y: float
    far: tuple[float, float]                      # the other end of its wire


class HandleItem(QGraphicsItem):
    def __init__(self, net: NetworkItem):
        super().__init__()
        self.setZValue(3)
        self.net = net
        self.elem: int | None = None
        self.area = QRectF()

    def set_area(self, rect: QRectF) -> None:
        self.prepareGeometryChange()
        self.area = rect

    def boundingRect(self) -> QRectF:
        return self.area

    def set_element(self, elem: int | None) -> None:
        if elem is not None and self.net.model.elem_role[elem] in (NO_ROLE, ATTACHED):
            elem = None
        if elem != self.elem:
            self.elem = elem
            self.update()

    def handles(self, view: QRectF, px: float) -> list[Handle]:
        n, e = self.net, self.elem
        if e is None or n.model is None:
            return []
        out = []
        lines = n.element_lines(e, n.in_scene(px), n.detail(view, px).shown)
        m = n.model
        line = m.elem_role[e] == LINE
        if line:
            wires = [(m.elem_ends[e, 0], *lines[0]), (m.elem_ends[e, 1], *lines[0][[2, 3, 0, 1]])]
        else:                                     # from each bus to the symbol, in the order of the buses
            wires = [(b, *xy) for b, xy in zip(m.elem_ends[e], lines)]
        for bus, x, y, fx, fy in wires:
            length = float(np.hypot(fx - x, fy - y))
            # half of a line at most, and never on the symbol: that is what moves it
            room = 0.4 * length if line else np.hypot(n.sym_x[e] - x, n.sym_y[e] - y) - n.radius(px)[e] - HALF_PX * px
            away = min(AWAY_PX * px, room, length)
            if away >= SHORTEST_PX * px:
                t = away / length
                out.append(Handle(e, int(bus), float(x + t * (fx - x)), float(y + t * (fy - y)), (float(fx), float(fy))))
        return out

    def at(self, x: float, y: float, view: QRectF, px: float) -> Handle | None:
        """The handle under the pointer, if it is nearer to it than to the bus beside it."""
        n = self.net
        for h in sorted(self.handles(view, px), key=lambda h: np.hypot(h.x - x, h.y - y))[:1]:
            d = np.hypot(h.x - x, h.y - y)
            if d <= PICK_PX * px and d < np.hypot(n.bus_x[h.bus] - x, n.bus_y[h.bus] - y):
                return h
        return None

    def paint(self, painter: QPainter, option, widget=None) -> None:
        if self.elem is None:
            return
        px = 1.0 / max(option.levelOfDetailFromTransform(painter.worldTransform()), 1e-12)
        pen = QPen(FRAME_COLOR, 1.5)
        pen.setCosmetic(True)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(pen)
        painter.setBrush(QBrush(QColor(Qt.GlobalColor.white)))
        r = HALF_PX * px
        for h in self.handles(view_of(painter), px):
            painter.drawRect(QRectF(h.x - r, h.y - r, 2 * r, 2 * r))
