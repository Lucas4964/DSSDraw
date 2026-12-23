"""Window > Map: the whole circuit in small.  The rectangle is what the drawing shows; a click or
a drag moves it, the wheel zooms the drawing."""

from __future__ import annotations

import numpy as np
from PyQt6 import sip
from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QWidget

from ..viz.canvas import CanvasView
from ..viz.network import line_array

LINES, DOTS, FRAME = QColor("#8a98a5"), QColor("#000000"), QColor("#c00000")
MOST_DOTS = 3000                   # more buses than this: only the lines


class MapView(QWidget):
    def __init__(self, canvas: CanvasView, parent=None):
        super().__init__(parent)
        self.canvas = canvas
        self._picture: QPixmap | None = None
        self._late = QTimer(self, singleShot=True, interval=60)      # the lines, while something is dragged
        self._late.timeout.connect(self._forget)
        canvas.view_changed.connect(self.update)
        canvas.circuit_scene.moved.connect(self._on_moved)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMinimumSize(120, 90)

    def _on_moved(self) -> None:
        if self.isVisible() and not self._late.isActive():
            self._late.start()
        elif not self.isVisible():
            self._picture = None

    def _forget(self) -> None:
        self._picture = None
        self.update()

    def resizeEvent(self, event) -> None:
        self._picture = None
        super().resizeEvent(event)

    # ------------------------------------------------------------- places
    def _fit(self) -> tuple[float, float, float]:
        """Pixels per scene unit, and where the origin of the scene is."""
        r = self.canvas.circuit_scene.net.extent
        k = min((self.width() - 16) / r.width(), (self.height() - 16) / r.height())
        return k, self.width() / 2 - k * r.center().x(), self.height() / 2 - k * r.center().y()

    def frame(self) -> QRectF:
        """What the drawing shows, on this map; at its edge if it is beyond it."""
        k, x0, y0 = self._fit()
        v = self.canvas.view_rect()
        r = QRectF(v.x() * k + x0, v.y() * k + y0, v.width() * k, v.height() * k)
        inside = QRectF(1.5, 1.5, self.width() - 4, self.height() - 4)
        left, top = (min(max(a, lo), hi - 4) for a, lo, hi in ((r.left(), inside.left(), inside.right()),
                                                               (r.top(), inside.top(), inside.bottom())))
        right, bottom = (min(max(b, a + 4), hi) for b, a, hi in ((r.right(), left, inside.right()),
                                                                 (r.bottom(), top, inside.bottom())))
        return QRectF(left, top, right - left, bottom - top)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        net = self.canvas.circuit_scene.net
        if net.model is None:
            p.fillRect(self.rect(), Qt.GlobalColor.white)
            return
        if self._picture is None:
            self._picture = self._draw(net)
        p.drawPixmap(0, 0, self._picture)
        p.setPen(QPen(FRAME, 1.0))
        p.drawRect(self.frame())

    def _draw(self, net) -> QPixmap:
        dpr = self.devicePixelRatioF()
        pm = QPixmap(self.size() * dpr)
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.white)
        k, x0, y0 = self._fit()
        p = QPainter(pm)
        p.setPen(QPen(LINES, 1.0))
        p.drawLines(line_array(np.stack([net.x1 * k + x0, net.y1 * k + y0, net.x2 * k + x0, net.y2 * k + y0], axis=1)))
        if len(net.bus_x) <= MOST_DOTS:
            dots = sip.array(QPointF, len(net.bus_x))
            if len(net.bus_x):
                np.frombuffer(dots, np.float64).reshape(-1, 2)[:] = np.stack([net.bus_x * k + x0, net.bus_y * k + y0], axis=1)
            p.setPen(QPen(DOTS, 2.0))
            p.drawPoints(dots)
        p.end()
        return pm

    # -------------------------------------------------------------- mouse
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._go(event.position())

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._go(event.position())

    def wheelEvent(self, event) -> None:
        if event.angleDelta().y():
            self.canvas.zoom_by(1.25 ** (event.angleDelta().y() / 120.0))
        event.accept()

    def _go(self, pos: QPointF) -> None:
        if self.canvas.circuit_scene.net.model is not None:
            k, x0, y0 = self._fit()
            self.canvas.centre_on((pos.x() - x0) / k, (pos.y() - y0) / k)
