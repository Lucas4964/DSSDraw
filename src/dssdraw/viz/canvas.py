"""The central canvas: navigation, selection and editing gestures.

Modes
  select : click selects; drag a bus (or the selected buses) to move them;
           drag on empty space draws a selection rectangle.
  place  : click a bus or empty space (placing elements; see MainWindow).
  attach : click a branch (controls/meters attach to an element).
Navigation: wheel zooms, middle button pans, Esc cancels the current mode.
Grid and snap use one spacing derived from the circuit size.
"""

from __future__ import annotations

import math

from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QGraphicsView, QRubberBand, QToolTip

from .scene import CircuitScene

SELECT, PLACE, ATTACH = "select", "place", "attach"


class CanvasView(QGraphicsView):
    picked = pyqtSignal(str, int)                   # ("branch"|"bus"|"", index)
    hovered = pyqtSignal(str, int, QPoint)
    place_clicked = pyqtSignal(float, float, str, int)   # scene x, y (snapped), hit kind, hit index
    buses_moved = pyqtSignal(object)                # {bus index: (scene x, scene y)}
    rubber_selected = pyqtSignal(object, object)    # bus indices, branch indices
    mode_cancelled = pyqtSignal()

    def __init__(self, scene: CircuitScene, parent=None):
        super().__init__(scene, parent)
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.MinimalViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setMouseTracking(True)
        self.setBackgroundBrush(Qt.GlobalColor.white)
        self.mode = SELECT
        self.grid = False
        self.snap = False
        self.selected_buses: list[int] = []
        self._press: QPoint | None = None
        self._pan_from: QPoint | None = None
        self._drag: dict | None = None
        self._band: QRubberBand | None = None

    @property
    def circuit_scene(self) -> CircuitScene:
        return self.scene()

    # ------------------------------------------------------------ helpers
    def fit(self) -> None:
        r = self.circuit_scene.net.boundingRect()
        if r.isValid():
            self.fitInView(r, Qt.AspectRatioMode.KeepAspectRatio)

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.viewport().setCursor(Qt.CursorShape.CrossCursor if mode != SELECT else Qt.CursorShape.ArrowCursor)

    def grid_step(self) -> float:
        r = self.circuit_scene.net.boundingRect()
        extent = max(r.width(), r.height(), 1e-9)
        return 10.0 ** math.floor(math.log10(extent / 40.0))

    def snapped(self, x: float, y: float) -> tuple[float, float]:
        if not self.snap:
            return x, y
        g = self.grid_step()
        return round(x / g) * g, round(y / g) * g

    def _pick_at(self, pos: QPoint):
        p = self.mapToScene(pos)
        tol = 6.0 / max(self.transform().m11(), 1e-12)
        return self.circuit_scene.net.pick(p.x(), p.y(), tol)

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawBackground(painter, rect)
        if not self.grid or self.circuit_scene.model is None:
            return
        g = self.grid_step()
        while (rect.width() / g) * (rect.height() / g) > 40000:
            g *= 5
        pen = QPen(QColor(220, 224, 230), 0)
        pen.setCosmetic(True)
        painter.setPen(pen)
        x = math.floor(rect.left() / g) * g
        while x <= rect.right():
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            x += g
        y = math.floor(rect.top() / g) * g
        while y <= rect.bottom():
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            y += g

    # ------------------------------------------------------------- events
    def wheelEvent(self, event) -> None:
        factor = 1.25 if event.angleDelta().y() > 0 else 0.8
        self.scale(factor, factor)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.set_mode(SELECT)
            self.circuit_scene.set_marker(None)
            self.mode_cancelled.emit()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        pos = event.position().toPoint()
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan_from = pos
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        self._press = pos
        if self.mode == SELECT:
            hit = self._pick_at(pos)
            if hit and hit[0] == "bus":
                buses = self.selected_buses if hit[1] in self.selected_buses else [hit[1]]
                sc = self.circuit_scene
                self._drag = {"start": self.mapToScene(pos), "buses": buses,
                              "orig": {j: (sc.px[j], sc.py[j]) for j in buses}, "moved": False}
            elif not hit:
                self._band = QRubberBand(QRubberBand.Shape.Rectangle, self.viewport())
                self._band.setGeometry(QRect(pos, QSize()))
                self._band.show()

    def mouseMoveEvent(self, event) -> None:
        pos = event.position().toPoint()
        if self._pan_from is not None:
            d = pos - self._pan_from
            self._pan_from = pos
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - d.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - d.y())
            return
        if self._drag is not None and (pos - self._press).manhattanLength() >= 4:
            p = self.mapToScene(pos)
            dx, dy = p.x() - self._drag["start"].x(), p.y() - self._drag["start"].y()
            upd = {}
            for j, (x, y) in self._drag["orig"].items():
                upd[j] = self.snapped(x + dx, y + dy)
            self.circuit_scene.move_buses(upd)
            self._drag["moved"], self._drag["last"] = True, upd
            return
        if self._band is not None:
            self._band.setGeometry(QRect(self._press, pos).normalized())
            return
        if not event.buttons():
            hit = self._pick_at(pos)
            if hit:
                self.hovered.emit(hit[0], hit[1], event.globalPosition().toPoint())
            else:
                QToolTip.hideText()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        pos = event.position().toPoint()
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan_from = None
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mouseReleaseEvent(event)
        click = self._press is not None and (pos - self._press).manhattanLength() < 4
        if self._drag is not None:
            drag, self._drag = self._drag, None
            if drag["moved"]:
                self.buses_moved.emit(drag["last"])
                self._press = None
                return
        if self._band is not None:
            band, self._band = self._band, None
            band.hide()
            if not click:
                a, b = self.mapToScene(self._press), self.mapToScene(pos)
                sc = self.circuit_scene
                buses = sc.buses_in(a.x(), a.y(), b.x(), b.y())
                inside = set(buses)
                m = sc.model
                branches = [k for k in range(len(m.branch_elem))
                            if m.branch_b1[k] in inside and m.branch_b2[k] in inside] if m else []
                self.selected_buses = buses
                self.rubber_selected.emit(buses, branches)
                self._press = None
                return
        if click:
            hit = self._pick_at(pos)
            if self.mode in (PLACE, ATTACH):
                p = self.mapToScene(pos)
                x, y = self.snapped(p.x(), p.y())
                self.place_clicked.emit(x, y, *(hit if hit else ("", -1)))
            else:
                self.selected_buses = [hit[1]] if hit and hit[0] == "bus" else []
                self.picked.emit(*(hit if hit else ("", -1)))
        self._press = None
