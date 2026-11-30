"""The central canvas: zoom (wheel), pan (middle button, or left-drag on empty
space), fit, click selection and hover tooltips."""

from __future__ import annotations

from PyQt6.QtCore import QPoint, Qt, pyqtSignal
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QGraphicsView, QToolTip

from .scene import CircuitScene


class CanvasView(QGraphicsView):
    picked = pyqtSignal(str, int)          # ("branch"|"bus"|"", index)
    hovered = pyqtSignal(str, int, QPoint)

    def __init__(self, scene: CircuitScene, parent=None):
        super().__init__(scene, parent)
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.MinimalViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setMouseTracking(True)
        self.setBackgroundBrush(Qt.GlobalColor.white)
        self._press: QPoint | None = None
        self._pan_from: QPoint | None = None

    @property
    def circuit_scene(self) -> CircuitScene:
        return self.scene()

    def fit(self) -> None:
        r = self.circuit_scene.net.boundingRect()
        if r.isValid():
            self.fitInView(r, Qt.AspectRatioMode.KeepAspectRatio)

    def wheelEvent(self, event) -> None:
        factor = 1.25 if event.angleDelta().y() > 0 else 0.8
        self.scale(factor, factor)

    def _pick_at(self, pos: QPoint):
        p = self.mapToScene(pos)
        tol = 6.0 / max(self.transform().m11(), 1e-12)
        return self.circuit_scene.net.pick(p.x(), p.y(), tol)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan_from = event.position().toPoint()
            return
        self._press = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._pan_from is not None:
            d = event.position().toPoint() - self._pan_from
            self._pan_from = event.position().toPoint()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - d.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - d.y())
            return
        if not event.buttons():
            hit = self._pick_at(event.position().toPoint())
            if hit:
                self.hovered.emit(hit[0], hit[1], event.globalPosition().toPoint())
            else:
                QToolTip.hideText()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan_from = None
            return
        super().mouseReleaseEvent(event)
        if self._press is not None and (event.position().toPoint() - self._press).manhattanLength() < 4:
            hit = self._pick_at(event.position().toPoint())
            self.picked.emit(*(hit if hit else ("", -1)))
        self._press = None
