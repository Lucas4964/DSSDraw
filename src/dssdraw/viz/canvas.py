"""The central canvas: navigation, selection and editing gestures.

Modes
  select : click selects; drag a bus (or the selected buses) to move them;
           drag on empty space draws a selection rectangle.
  place  : click a bus or empty space (placing elements; see MainWindow).
  attach : click a branch (controls/meters attach to an element).
  pan    : drag with the left button to pan (the "Pan" tool).
Navigation in every mode: the wheel zooms at the cursor; dragging with the
right or the middle button, or with Space held, pans; so do the arrow keys.
Esc cancels the current mode.
Grid and snap use one spacing, chosen from the circuit size when it is opened.
"""

from __future__ import annotations

import math

from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QGraphicsView, QRubberBand, QToolTip

from .scene import CircuitScene

SELECT, PLACE, ATTACH, PAN = "select", "place", "attach", "pan"
CLICK_PX = 4               # a press that moves less than this is a click
MAX_EXTENT_PX = 1e9        # largest zoomed scene (the scroll bars hold 32-bit integers)

_ARROWS = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}


class CanvasView(QGraphicsView):
    picked = pyqtSignal(str, int)                   # ("branch"|"bus"|"", index)
    hovered = pyqtSignal(str, int, QPoint)
    place_clicked = pyqtSignal(float, float, str, int)   # scene x, y (snapped), hit kind, hit index
    buses_moved = pyqtSignal(object)                # {bus index: (scene x, scene y)}
    rubber_selected = pyqtSignal(object, object)    # bus indices, branch indices
    mode_changed = pyqtSignal(str)
    mode_cancelled = pyqtSignal()

    def __init__(self, scene: CircuitScene, parent=None):
        super().__init__(scene, parent)
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.MinimalViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)     # see zoom_at
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setMouseTracking(True)
        self.setBackgroundBrush(Qt.GlobalColor.white)
        self.mode = SELECT
        self.grid = False
        self.snap = False
        self.selected_buses: list[int] = []
        self._press: QPoint | None = None
        self._pan_from: QPoint | None = None
        self._space = False                         # Space held: the left button pans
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
        changed, self.mode = mode != self.mode, mode
        self._update_cursor()
        if changed:
            self.mode_changed.emit(mode)

    def _update_cursor(self) -> None:
        c = Qt.CursorShape
        if self._pan_from is not None:
            shape = c.ClosedHandCursor
        elif self._space or self.mode == PAN:
            shape = c.OpenHandCursor
        else:
            shape = c.ArrowCursor if self.mode == SELECT else c.CrossCursor
        self.viewport().setCursor(shape)

    # --------------------------------------------------------- navigation
    def pan_by(self, dx: int, dy: int) -> None:
        """Move the drawing by (dx, dy) pixels."""
        h, v = self.horizontalScrollBar(), self.verticalScrollBar()
        h.setValue(h.value() - dx)
        v.setValue(v.value() - dy)

    def zoom_at(self, pos: QPoint, factor: float) -> None:
        """Zoom keeping the scene point under ``pos`` where it is.

        (Qt's AnchorUnderMouse uses the last mouse move the base class saw, which
        is stale after a pan or a drag.)"""
        r = self.sceneRect()
        if r.isEmpty():
            return
        size, old = self.viewport().size(), self.transform().m11()
        lowest = max(size.width() / r.width(), size.height() / r.height())    # the free area still fills the view
        new = min(max(old * factor, lowest), MAX_EXTENT_PX / max(r.width(), r.height()))
        if new == old:
            return
        p = self.mapToScene(pos)
        self.scale(new / old, new / old)
        d = self.mapFromScene(p) - pos
        self.pan_by(-d.x(), -d.y())

    def view_state(self) -> tuple:
        return self.transform(), self.horizontalScrollBar().value(), self.verticalScrollBar().value()

    def restore_view(self, state: tuple) -> None:
        self.setTransform(state[0])
        self.horizontalScrollBar().setValue(state[1])
        self.verticalScrollBar().setValue(state[2])

    def grid_step(self) -> float:
        return self.circuit_scene.grid_step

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
        steps = event.angleDelta().y() / 120.0           # touchpads and fine wheels send fractions
        if steps:
            self.zoom_at(event.position().toPoint(), 1.25 ** steps)
        event.accept()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key.Key_Space:
            if not event.isAutoRepeat():
                self._space = True
                self._update_cursor()
            return
        if key in _ARROWS:
            ux, uy = _ARROWS[key]
            self.pan_by(-60 * ux, -60 * uy)              # the view moves in the arrow's direction
            return
        if key == Qt.Key.Key_Escape:
            self.set_mode(SELECT)
            self.circuit_scene.set_marker(None)
            self.mode_cancelled.emit()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space:
            if not event.isAutoRepeat():
                self._space = False
                self._update_cursor()
            return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event) -> None:
        self._space = False                              # its release goes to another widget
        self._update_cursor()
        super().focusOutEvent(event)

    def mousePressEvent(self, event) -> None:
        pos = event.position().toPoint()
        b = event.button()
        if self._pan_from is not None or self._press is not None:
            return                                       # another button during a gesture
        if b in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton) or \
                b == Qt.MouseButton.LeftButton and (self._space or self.mode == PAN):
            self._pan_from, self._pan_button = pos, b
            self._update_cursor()
            return
        if b != Qt.MouseButton.LeftButton:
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

    def mouseDoubleClickEvent(self, event) -> None:
        self.mousePressEvent(event)                      # the second press of two quick clicks

    def mouseMoveEvent(self, event) -> None:
        pos = event.position().toPoint()
        if self._pan_from is not None:
            d = pos - self._pan_from
            self._pan_from = pos
            self.pan_by(d.x(), d.y())
            return
        if self._drag is not None and (pos - self._press).manhattanLength() >= CLICK_PX:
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
        if self._pan_from is not None:
            if event.button() == self._pan_button:
                self._pan_from = None
                self._update_cursor()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mouseReleaseEvent(event)
        click = self._press is not None and (pos - self._press).manhattanLength() < CLICK_PX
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
