"""The central canvas: navigation, selection and editing gestures.

Modes
  select : click selects (again at the same point: the next thing under it);
           double click opens the properties, right click a menu;
           drag a symbol or a bus, or the whole selection, to move it - wires and
           lines follow, Shift carries a bus's loads and sources along; drag on
           empty space or on a line draws a selection rectangle.  The terminals of the
           selected element have handles: drag one to another bus to reconnect it.
  place  : clicks, drags and moves go to the drawing tool (see ui/place_tool.py).
  attach : click an element (controls/meters attach to an element).
  pan    : drag with the left button to pan (the "Pan" tool).
Navigation in every mode: the wheel zooms at the cursor (or scrolls, see View > Options);
dragging with the right or the middle button, or with Space held, pans; so do the arrow keys
and the scroll bars.  Esc cancels the current mode.

The grid has about eight steps in a typical line (``layout.elements.grid_step``).  At a zoom of
100 % a step takes ten pixels.  With snap on, what is moved goes to the grid: the item under the
pointer lands on it, the others of the selection keep their distances to it.
"""

from __future__ import annotations

import math

import numpy as np
from PyQt6 import sip
from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen, QTransform
from PyQt6.QtWidgets import QGraphicsView, QRubberBand

from .ghost import Shape
from .handles import Handle
from .network import FULL_PX
from .scene import CircuitScene

SELECT, PLACE, ATTACH, PAN = "select", "place", "attach", "pan"
MAGNET_PX = 14.0           # a bus this near attracts the pointer
CLICK_PX = 4               # a press that moves less than this is a click
DRAW_PX = 10               # ... and while drawing (a fast click may slip a little)
SEEN_PX, SHOWN_PX = 8.0, 40.0      # an element smaller than this is hard to see; how large to show it then
MAX_EXTENT_PX = 1e9        # largest zoomed scene (the scroll bars hold 32-bit integers)
GRID_PX, GRID_COLOR = 8.0, "#8d9aa6"                # dots of the grid: at least this far from each other

_ARROWS = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}


class CanvasView(QGraphicsView):
    picked = pyqtSignal(str, int)                   # ("element"|"bus"|"", index)
    activated = pyqtSignal(str, int)                # double click: ("element"|"bus", index)
    menu_requested = pyqtSignal(str, int, QPoint)   # right click on something, global position
    hovered = pyqtSignal(str, int, QPoint)          # what the pointer is over; ("", -1) when it leaves it
    view_changed = pyqtSignal()                     # another zoom, or another part of the drawing
    place_pressed = pyqtSignal(float, float)        # drawing: scene x, y
    place_moved = pyqtSignal(float, float, bool)    # ... and whether the button is dragging
    place_released = pyqtSignal(float, float, bool)
    place_left = pyqtSignal()                       # the pointer left the canvas
    finish_requested = pyqtSignal()                 # Enter, or a right click with a tool
    attach_clicked = pyqtSignal(str, int)           # hit kind, hit index
    items_moved = pyqtSignal(object, object)        # {bus: (x, y)}, {element: (x, y)} in scene coordinates
    rubber_selected = pyqtSignal(object, object)    # bus indices, element indices
    reconnected = pyqtSignal(int, int, int)         # element, the bus it was at, the bus its terminal was dropped on
    message = pyqtSignal(str)
    mode_changed = pyqtSignal(str)
    mode_cancelled = pyqtSignal()

    def __init__(self, scene: CircuitScene, parent=None):
        super().__init__(scene, parent)
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.MinimalViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)     # see zoom_at
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setMouseTracking(True)
        self.setBackgroundBrush(Qt.GlobalColor.white)
        self.mode = SELECT
        self.grid = False                           # its dots are shown
        self.snap = True
        self.wheel_zooms = True                     # or it scrolls, and zooms with Ctrl
        self.selected_buses: list[int] = []
        self.selected_elems: list[int] = []
        # last click: position, what was under it, which was taken, which had been taken before
        self._cycle: tuple | None = None
        self._press: QPoint | None = None
        self._pan_from: QPoint | None = None
        self._panned = False                        # the pan moved: not a right click
        self._fitted: float | None = None           # everything in view, at this zoom at most, until a pan or a zoom
        self._space = False                         # Space held: the left button pans
        self._drag: dict | None = None
        self._wire: Handle | None = None            # the terminal being dragged to another bus
        self._over: tuple | None = None             # what the pointer is over: ("handle", 0) or a hit
        self._band: QRubberBand | None = None

    @property
    def circuit_scene(self) -> CircuitScene:
        return self.scene()

    # ------------------------------------------------------------ helpers
    def fit(self, most: float = 4.0) -> None:
        """The whole circuit in the window, at a zoom of ``most`` at most (1.0 is 100 %)."""
        r, vp = self.circuit_scene.net.extent, self.viewport().size()
        if r.isValid():
            w, h = max(vp.width() - 110, vp.width() // 2, 1), max(vp.height() - 40, vp.height() // 2, 1)      # room for the texts
            k = min(w / r.width(), h / r.height(), most * FULL_PX / self.grid_step())
            self.setTransform(QTransform.fromScale(k, k))
            self.centerOn(r.center())
            self._zoomed()
            self._fitted = most

    def zoom(self) -> float:
        """1.0 at 100 %: a step of the grid in ten pixels."""
        return self.grid_step() / self.pixel() / FULL_PX

    def set_zoom(self, zoom: float) -> None:
        self.zoom_by(zoom / self.zoom())

    def show_element(self, e: int) -> None:
        """Bring an element into view.  The view moves only if it is not there already, and
        comes nearer only if it is too small to be seen."""
        sc, view = self.circuit_scene, self.view_rect()
        net, m, px = sc.net, sc.model, self.pixel()
        ends = [j for j in dict.fromkeys(m.elem_ends[e].tolist()) if j >= 0]
        has_symbol = net.has_symbol[e] and not np.isnan(net.sym_x[e])
        x = [float(net.sym_x[e])] if has_symbol else [float(sc.px[j]) for j in ends]
        y = [float(net.sym_y[e])] if has_symbol else [float(sc.py[j]) for j in ends]
        if not x:
            return
        middle = QPointF((min(x) + max(x)) / 2, (min(y) + max(y)) / 2)
        extent = math.hypot(max(x) - min(x), max(y) - min(y)) if len(x) > 1 else 2.0 * float(net.sym_size[e])
        seen = extent >= SEEN_PX * px and (len(x) > 1 or net.detail(view, px).shown[e])
        margin = min(view.width(), view.height()) * 0.05
        if seen and view.adjusted(margin, margin, -margin, -margin).contains(middle):
            return
        if not seen and extent > 0:
            self.zoom_at(self.viewport().rect().center(), px / min(px, extent / SHOWN_PX))
        d = self.mapFromScene(middle) - self.viewport().rect().center()
        self.pan_by(-d.x(), -d.y())
        self._cycle = None

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        """Panning moves the pixels on the screen and paints only the new strip: if the
        new view shows more or less detail than those pixels, paint it all."""
        super().scrollContentsBy(dx, dy)
        net = self.circuit_scene.net if self.scene() is not None else None
        if net is not None and net.model is not None:
            if net.detail(self.view_rect(), self.pixel()).key != net.on_screen:
                self.viewport().update()
            self.view_changed.emit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._fitted is not None:                # e.g. a panel was docked: still show everything
            self.fit(self._fitted)
        self.view_changed.emit()

    def _zoomed(self) -> None:
        self._cycle = None
        self.circuit_scene.set_pixel(self.pixel())
        self.view_changed.emit()

    def view_rect(self) -> QRectF:
        """What the window shows, in scene coordinates."""
        return self.viewportTransform().inverted()[0].mapRect(QRectF(self.viewport().rect()))

    def pixel(self) -> float:
        """Scene units per pixel."""
        return 1.0 / max(self.transform().m11(), 1e-12)

    def set_mode(self, mode: str) -> None:
        changed, self.mode = mode != self.mode, mode
        self._hover(None)
        self._update_cursor()
        if changed:
            self.mode_changed.emit(mode)

    def _update_cursor(self) -> None:
        c = Qt.CursorShape
        if self._pan_from is not None:
            shape = c.ClosedHandCursor
        elif self._space or self.mode == PAN:
            shape = c.OpenHandCursor
        elif self.mode != SELECT or self._over is not None and self._over[0] == "handle":
            shape = c.CrossCursor
        else:
            shape = c.ArrowCursor if self._over is None else c.PointingHandCursor
        if self.viewport().cursor().shape() != shape:
            self.viewport().setCursor(shape)

    def _hover(self, over: tuple | None, pos: QPoint | None = None) -> None:
        """The pointer is over something else now (``pos``: on the screen)."""
        if over != self._over:
            self._over = over
            self._update_cursor()
            self.hovered.emit(*(over or ("", -1)), pos or QPoint())

    # --------------------------------------------------------- navigation
    def pan_by(self, dx: int, dy: int) -> None:
        """Move the drawing by (dx, dy) pixels."""
        self._fitted = None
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
        self._zoomed()

    def zoom_by(self, factor: float) -> None:
        """Zoom at the middle of the window."""
        self.zoom_at(self.viewport().rect().center(), factor)

    def set_grid(self, on: bool) -> None:
        self.grid = on
        self.viewport().update()

    def set_snap(self, on: bool) -> None:
        self.snap = on

    def centre_on(self, x: float, y: float) -> None:
        """Bring a point of the drawing to the middle of the window."""
        self._fitted = self._cycle = None
        self.centerOn(x, y)

    def view_state(self) -> tuple:
        return self.transform(), self.horizontalScrollBar().value(), self.verticalScrollBar().value()

    def restore_view(self, state: tuple) -> None:
        self.setTransform(state[0])
        self.horizontalScrollBar().setValue(state[1])
        self.verticalScrollBar().setValue(state[2])
        self._zoomed()

    def grid_step(self) -> float:
        return self.circuit_scene.grid_step

    def snapped(self, x: float, y: float) -> tuple[float, float]:
        if not self.snap:
            return x, y
        g = self.grid_step()
        return round(x / g) * g, round(y / g) * g

    def _pick_at(self, pos: QPoint):
        p = self.mapToScene(pos)
        return self.circuit_scene.net.pick(p.x(), p.y(), self.pixel())

    def _is_selected(self, hit) -> bool:
        return hit is not None and hit[1] in (self.selected_buses if hit[0] == "bus" else self.selected_elems)

    def _pick_next(self, pos: QPoint):
        """The hit of a click: clicking again at the same point takes the next thing there."""
        p = self.mapToScene(pos)
        hits = self.circuit_scene.net.hits(p.x(), p.y(), self.pixel())
        if not hits:
            self._cycle = None
            return None
        k, before = 0, None
        if self._cycled(pos) and self._cycle[1] == hits:
            before = self._cycle[2]
            k = (before + 1) % len(hits)
        self._cycle = (pos, hits, k, before)
        return hits[k]

    def _cycled(self, pos: QPoint) -> bool:
        """Whether the last click was at this point (and the circuit has not changed since)."""
        return self._cycle is not None and (pos - self._cycle[0]).manhattanLength() < CLICK_PX

    def _hit_here(self, pos: QPoint):
        """What the last click at this point selected, or else the first thing there."""
        return self._cycle[1][self._cycle[2]] if self._cycled(pos) else self._pick_at(pos)

    def set_selection(self, buses=(), elems=()) -> None:
        self.selected_buses, self.selected_elems = list(buses), list(elems)
        self.circuit_scene.select(self.selected_buses, self.selected_elems)

    def _start_drag(self, pos: QPoint, hit, carry: bool) -> None:
        """Prepare to move ``hit`` (or the selection it belongs to)."""
        sc = self.circuit_scene
        if self._is_selected(hit):
            buses, elems = self.selected_buses, self.selected_elems
        else:
            buses, elems = ([hit[1]], []) if hit[0] == "bus" else ([], [hit[1]])
        elems = [e for e in elems if sc.movable(e)]
        if carry:
            elems = list(dict.fromkeys(elems + [e for j in buses for e in sc.hanging(j)]))
        at = {("bus", j): (float(sc.px[j]), float(sc.py[j])) for j in buses} | {("element", e): sc.symbol_pos(e) for e in elems}
        self._drag = {"start": self.mapToScene(pos), "hit": hit, "moved": False, "at": at,
                      "grabbed": at.get(hit, next(iter(at.values())))}         # (a line has no place of its own)

    def _dragged_to(self, pos: QPoint) -> tuple[dict, dict]:
        """Where the buses and the elements being dragged are now."""
        d, p = self._drag, self.mapToScene(pos)
        dx, dy = p.x() - d["start"].x(), p.y() - d["start"].y()
        x, y = d["grabbed"]
        if self.snap:
            sx, sy = self.snapped(x + dx, y + dy)
            dx, dy = sx - x, sy - y
        return tuple({i: (x + dx, y + dy) for (kind, i), (x, y) in d["at"].items() if kind == what}
                     for what in ("bus", "element"))

    def _handle_at(self, pos: QPoint) -> Handle | None:
        p = self.mapToScene(pos)
        return self.circuit_scene.handles.at(p.x(), p.y(), self.view_rect(), self.pixel()) if self.mode == SELECT else None

    def _pull_wire(self, pos: QPoint) -> int | None:
        """The terminal follows the pointer; the bus that attracts it."""
        sc, h, p = self.circuit_scene, self._wire, self.mapToScene(pos)
        j = sc.bus_near(p.x(), p.y(), MAGNET_PX * self.pixel())
        end = (p.x(), p.y()) if j is None else (float(sc.px[j]), float(sc.py[j]))
        text = self.tr("drop it on a bus") if j is None else self.tr("bus %s") % sc.model.bus_names[j]
        sc.ghost.set_shapes([Shape([(*h.far, *end)], ring=None if j is None else end, label=(text, p.x(), p.y()))])
        return j

    def _drop_wire(self) -> None:
        self._wire = self._press = self._cycle = None
        self.circuit_scene.ghost.set_shapes([])

    def _grabs(self, hit) -> bool:
        """Whether pressing on ``hit`` drags it (a line has no position of its own)."""
        if hit is None:
            return False
        if hit[0] == "bus" or self.circuit_scene.movable(hit[1]):
            return True
        return self._is_selected(hit) and bool(self.selected_buses)

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawBackground(painter, rect)
        if not self.grid or self.circuit_scene.model is None:
            return
        t = painter.worldTransform()
        g = self.grid_step() * t.m11()                   # in pixels
        k = 10.0 ** max(math.ceil(math.log10(GRID_PX / g / 5.0)), 0)
        g *= next(k * n for n in (1, 2, 5, 10) if g * k * n >= GRID_PX)
        r = t.mapRect(rect)

        def places(low: float, high: float, move: float) -> np.ndarray:
            return np.floor(np.arange(math.floor((low - move) / g), math.ceil((high - move) / g) + 1) * g) + move + 0.5

        x, y = np.meshgrid(places(r.left(), r.right(), t.dx()), places(r.top(), r.bottom(), t.dy()))
        dots = sip.array(QPointF, x.size)
        np.frombuffer(dots, np.float64).reshape(-1, 2)[:] = np.stack([x.ravel(), y.ravel()], axis=1)
        painter.save()
        painter.resetTransform()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setPen(QPen(QColor(GRID_COLOR), 1.0))
        painter.drawPoints(dots)
        painter.restore()

    # ------------------------------------------------------------- events
    def wheelEvent(self, event) -> None:
        d = event.angleDelta()
        if bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier) == self.wheel_zooms:
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier and not d.x():
                d = QPoint(d.y(), 0)
            self.pan_by(d.x() // 2, d.y() // 2)          # (sixty pixels a notch, like the arrows)
        elif d.y():
            self.zoom_at(event.position().toPoint(), 1.25 ** (d.y() / 120.0))     # touchpads and fine wheels send fractions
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
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.finish_requested.emit()
            return
        if key == Qt.Key.Key_Escape and self._wire is not None:
            self._drop_wire()
            return
        if key == Qt.Key.Key_Escape:
            self.set_mode(SELECT)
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
            self._pan_from, self._pan_button, self._pan_start = pos, b, pos
            self._panned = False
            self._update_cursor()
            return
        if b != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        self._press = pos
        if self.mode == PLACE:
            p = self.mapToScene(pos)
            self.place_pressed.emit(p.x(), p.y())
        elif self.mode == SELECT:
            hit = self._hit_here(pos)
            if (handle := self._handle_at(pos)) is not None:
                self._wire = handle
            elif self._grabs(hit):
                self._start_drag(pos, hit, bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            else:
                self._band = QRubberBand(QRubberBand.Shape.Rectangle, self.viewport())
                self._band.setGeometry(QRect(pos, QSize()))
                self._band.show()

    def mouseDoubleClickEvent(self, event) -> None:
        pos = event.position().toPoint()
        if self.mode != SELECT or self._space or event.button() != Qt.MouseButton.LeftButton:
            self.mousePressEvent(event)                  # the second press of two quick clicks
            return
        if self._pan_from is not None or self._press is not None:
            return
        if self._cycled(pos) and self._cycle[3] is not None:
            # the first of the two clicks went on to the next thing under the pointer:
            # open what was selected before it
            _pos, hits, _k, before = self._cycle
            self._cycle = (pos, hits, before, None)
            self.picked.emit(*hits[before])
        hit = self._hit_here(pos)
        if hit is not None:
            self.activated.emit(*hit)

    def mouseMoveEvent(self, event) -> None:
        pos = event.position().toPoint()
        if self._pan_from is not None:
            self._panned = self._panned or (pos - self._pan_start).manhattanLength() >= CLICK_PX
            d = pos - self._pan_from
            self._pan_from = pos
            self.pan_by(d.x(), d.y())
            return
        if self.mode == PLACE:
            p = self.mapToScene(pos)
            self.place_moved.emit(p.x(), p.y(), self._drawing(pos))
            return
        if self._wire is not None:
            if (pos - self._press).manhattanLength() >= CLICK_PX:
                self._pull_wire(pos)
            return
        if self._drag is not None and (pos - self._press).manhattanLength() >= CLICK_PX:
            d = self._drag
            if not d["moved"]:
                d["moved"] = True
                if not self._is_selected(d["hit"]):
                    kind, i = d["hit"]
                    self.set_selection([i] if kind == "bus" else [], [i] if kind == "element" else [])
            to = self._dragged_to(pos)
            if to != d.get("last"):                      # (with snap, the grid step it is on may be the same)
                d["last"] = to
                self.circuit_scene.preview_move(*to)
            return
        if self._band is not None:
            self._band.setGeometry(QRect(self._press, pos).normalized())
            return
        if not event.buttons() and self.mode != PAN:
            self._hover(("handle", 0) if self._handle_at(pos) is not None else self._pick_at(pos),
                        event.globalPosition().toPoint())
        super().mouseMoveEvent(event)

    def _drawing(self, pos: QPoint) -> bool:
        return self._press is not None and (pos - self._press).manhattanLength() >= DRAW_PX

    def leaveEvent(self, event) -> None:
        self._hover(None)
        self.place_left.emit()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        pos = event.position().toPoint()
        if self._pan_from is not None:
            if event.button() == self._pan_button:
                self._pan_from = None
                self._update_cursor()
                if self._pan_button == Qt.MouseButton.RightButton and not self._panned and \
                        (pos - self._pan_start).manhattanLength() < CLICK_PX:
                    if self.mode != SELECT:
                        self.finish_requested.emit()
                    elif (hit := self._hit_here(pos)) is not None:
                        self.menu_requested.emit(*hit, event.globalPosition().toPoint())
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mouseReleaseEvent(event)
        if self.mode == PLACE:
            drawing, pressed, self._press = self._drawing(pos), self._press is not None, None
            if pressed:
                p = self.mapToScene(pos)
                self.place_released.emit(p.x(), p.y(), drawing)
            return
        if self._wire is not None:
            h, moved = self._wire, (pos - self._press).manhattanLength() >= CLICK_PX
            j = self._pull_wire(pos) if moved else None
            self._drop_wire()
            if j is not None and j != h.bus:
                self.reconnected.emit(h.elem, h.bus, j)
            elif moved and j is None:
                self.message.emit(self.tr("Not reconnected: drop the terminal on a bus"))
            return
        click = self._press is not None and (pos - self._press).manhattanLength() < CLICK_PX
        if self._drag is not None:
            drag, self._drag = self._drag, None
            if drag["moved"]:
                self._press = self._cycle = None
                if len(self.selected_buses) + len(self.selected_elems) == 1:
                    self.picked.emit(*drag["hit"])           # show what was moved in the panels
                if any(to != drag["at"][kind, i] for kind, places in zip(("bus", "element"), drag["last"])
                       for i, to in places.items()):          # (with snap, it may be where it was)
                    self.items_moved.emit(*drag["last"])
                return
        if self._band is not None:
            band, self._band = self._band, None
            band.hide()
            if not click:
                a, b = self.mapToScene(self._press), self.mapToScene(pos)
                self.set_selection(*self.circuit_scene.items_in(a.x(), a.y(), b.x(), b.y()))
                self._press = self._cycle = None
                self.rubber_selected.emit(self.selected_buses, self.selected_elems)
                return
        if click:
            hit = self._pick_next(pos) if self.mode == SELECT else self._pick_at(pos)
            if self.mode == ATTACH:
                self.attach_clicked.emit(*(hit if hit else ("", -1)))
            else:
                self.picked.emit(*(hit if hit else ("", -1)))
        self._press = None
