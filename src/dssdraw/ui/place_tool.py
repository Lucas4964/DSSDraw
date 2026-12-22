"""Drawing elements on the canvas.

The tool shows what a click will do before it is done: the line (or the symbol)
follows the pointer, and the nearest bus attracts it.  A finished element is
drawn as provisional until the engine confirms it, and drawing goes on in the
meantime - also from a bus that does not exist for the engine yet: its name is
resolved when the queued edit runs, on the session thread.

* two buses: click, click - or press, drag, release.  Lines go on from the last
  bus until Enter or a right click.
* one bus: click a bus (the symbol takes a free place beside it) or empty space
  (a new bus); press on a bus and drag to choose where the symbol goes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from PyQt6.QtCore import QObject, pyqtSignal

from ..layout.elements import SYMBOL, free_spot
from ..model.circuit import SERIES, SHUNT
from ..project import connection
from ..project.operations import terminal_count
from ..project.planner import PlanError
from ..viz.canvas import MAGNET_PX
from ..viz.ghost import Shape
from ..viz.symbols import kind_for_class


class NewBus:
    """A bus that does not exist yet; ``name`` is set by the edit that creates it."""

    def __init__(self):
        self.name: str | None = None
        self.sent = False                      # an edit that creates it is on its way


@dataclass
class Terminal:
    x: float                                   # scene coordinates
    y: float
    bus: str | None = None                     # an existing bus
    new: NewBus | None = None                  # or one being created

    @property
    def name(self) -> str | None:
        return self.bus or (self.new.name if self.new is not None else None)

    def same_bus(self, other: "Terminal") -> bool:
        if self.new is not None and self.new is other.new:
            return True
        return self.name is not None and other.name is not None and self.name.lower() == other.name.lower()


@dataclass(eq=False)
class _Pending:
    """An element the engine has not confirmed yet."""
    shape: Shape
    buses: list[Terminal] = field(default_factory=list)      # the buses it creates


class PlaceTool(QObject):
    created = pyqtSignal(str, str)             # class, name
    prompt = pyqtSignal(str)

    def __init__(self, window):
        super().__init__(window)
        self.w = window
        self.cls: str | None = None
        self.first: Terminal | None = None
        self.pressed: Terminal | None = None
        self.pending: list[_Pending] = []
        self._cursor: tuple[float, float] | None = None
        self._dragging = False

    # ---------------------------------------------------------------- state
    @property
    def scene(self):
        return self.w.scene

    def start(self, cls: str) -> None:
        self.cls = cls
        self.terminals = terminal_count(self.w.ctl.schema, cls)
        self.kind = None if cls.lower() == "line" else kind_for_class(cls, SERIES if self.terminals > 1 else SHUNT)
        self.first = self.pressed = None
        self._dragging = False
        self._say()
        self.refresh()

    def reset(self) -> None:
        """Another circuit was opened."""
        self.pending.clear()
        self.stop()

    def stop(self) -> None:
        self.cls = self.first = self.pressed = self._cursor = None
        self.refresh()

    def end_sequence(self) -> bool:
        """Enter / right click: stop continuing from the last bus.  False if there was nothing to stop."""
        if self.cls is None or self.first is None:
            return False
        self.first = self.pressed = None
        self._say()
        self.refresh()
        return True

    def _say(self) -> None:
        if self.terminals < 2:
            text = self.tr("%s: click a bus, or press on a bus and drag to place the symbol; "
                           "click empty space for a new bus (Esc to stop)") % self.cls
        elif self.first is None:
            text = self.tr("%s: click the first bus or empty space, or drag from bus to bus (Esc to stop)") % self.cls
        else:
            text = self.tr("%s: click the next bus or empty space (right click or Enter ends, Esc stops)") % self.cls
        self.prompt.emit(text)

    # -------------------------------------------------------------- pointer
    def _target(self, x: float, y: float) -> Terminal:
        """The bus that attracts the pointer, or a new one at the (snapped) point."""
        best, found, sc = MAGNET_PX * self.w.canvas.pixel(), None, self.scene
        if (j := sc.bus_near(x, y, best)) is not None:
            found = Terminal(float(sc.px[j]), float(sc.py[j]), bus=sc.model.bus_names[j])
            best = math.hypot(found.x - x, found.y - y)
        waiting = [t for p in self.pending for t in p.buses]
        for t in waiting + ([self.first] if self.first is not None else []):
            d = math.hypot(t.x - x, t.y - y)
            if d <= best:
                best, found = d, t
        if found is not None:
            return found
        x, y = self.w.canvas.snapped(x, y)
        return Terminal(x, y, new=NewBus())

    def _away(self, x: float, y: float) -> bool:
        """The pointer left the pressed point: a drag, not a click that slipped a little."""
        p = self.pressed
        return p is not None and math.hypot(x - p.x, y - p.y) > MAGNET_PX * self.w.canvas.pixel()

    def moved(self, x: float, y: float, dragging: bool) -> None:
        self._cursor, self._dragging = (x, y), dragging and self._away(x, y)
        self.refresh()

    def left(self) -> None:
        self._cursor = None
        self.refresh()

    def press(self, x: float, y: float) -> None:
        self._cursor = (x, y)
        self.pressed = self._target(x, y)
        self.refresh()

    def release(self, x: float, y: float, dragged: bool) -> None:
        dragged = dragged and self._away(x, y)
        start, self.pressed, self._dragging = self.pressed, None, False
        self._cursor = (x, y)
        if self.cls is None or start is None:
            return
        if self.terminals < 2:
            spot = self.w.canvas.snapped(x, y) if dragged else self._spot(start)
            self._create([start], spot)
        else:
            a, b = self._ends(start, x, y, dragged)
            if a is None:                                 # the first click
                self.first = b
                self._say()
            elif a.same_bus(b):
                self.w.statusBar().showMessage(self.tr("Both ends are on the same bus: choose another one"), 4000)
            else:
                self._create([a, b], None)
                self.first = b if self.cls.lower() == "line" else None
                self._say()
        self.refresh()

    def _is_new(self, t: Terminal) -> bool:
        """A click on it would create a bus."""
        return t.new is not None and t is not self.first and not any(t is b for p in self.pending for b in p.buses)

    def _ends(self, start: Terminal | None, x: float, y: float, dragged: bool) -> tuple[Terminal | None, Terminal]:
        """Both ends of a line for the pointer at (x, y).  Dragging away from a bus starts there,
        also in the middle of a sequence."""
        if start is not None and not dragged:
            return self.first, start
        t = self._target(x, y)
        if start is not None and (self.first is None or not self._is_new(start)):
            return start, t
        return self.first, t

    # ------------------------------------------------------------- previews
    def _spot(self, t: Terminal) -> tuple[float, float]:
        """A free place for a symbol beside a bus (scene coordinates)."""
        sc = self.scene
        taken = [(p.shape.symbol[1], -p.shape.symbol[2]) for p in self.pending if p.shape.symbol is not None]
        j = sc.model.bus_index.get(t.bus.lower()) if t.bus else None
        x, y = free_spot(sc.model, sc.sym, sc.px, -sc.py, sc.unit, j, (t.x, -t.y), taken)
        return x, -y

    def _shape(self, terminals: list[Terminal], spot: tuple[float, float] | None) -> Shape:
        u = self.scene.unit
        dots = [(t.x, t.y) for t in terminals if t.new is not None]
        if self.terminals < 2:
            t = terminals[0]
            d = math.hypot(spot[0] - t.x, spot[1] - t.y)
            r = min(SYMBOL * u, max(0.33 * d, 0.03 * u))
            return Shape([(t.x, t.y, *spot)], (self.kind, *spot, r, math.atan2(spot[1] - t.y, spot[0] - t.x)), dots)
        a, b = terminals
        line = (a.x, a.y, b.x, b.y)
        if self.kind is None:
            return Shape([line], None, dots)
        length = math.hypot(b.x - a.x, b.y - a.y)
        r = min(max(0.2 * length, 0.25 * SYMBOL * u), SYMBOL * u)
        return Shape([line], (self.kind, (a.x + b.x) / 2, (a.y + b.y) / 2, r, math.atan2(b.y - a.y, b.x - a.x)), dots)

    def refresh(self) -> None:
        """Redraw the preview at the pointer and the elements waiting for the engine."""
        sc = self.scene
        sc.provisional.set_shapes([p.shape for p in self.pending])
        if self.cls is None or self._cursor is None or sc.model is None:
            sc.ghost.set_shapes([])
            return
        if self.terminals < 2:
            if self.pressed is not None:
                t = self.pressed
                shape = self._shape([t], self.w.canvas.snapped(*self._cursor) if self._dragging else self._spot(t))
            else:
                t = self._target(*self._cursor)
                shape = self._shape([t], self._spot(t))
        else:
            a, t = self._ends(self.pressed, *self._cursor, self._dragging)
            if a is None or a.same_bus(t):
                shape = Shape(dots=[(t.x, t.y)] if t.new is not None else [])
            else:
                shape = self._shape([a, t], None)
        new = self._is_new(t)
        if not new:
            shape.ring = (t.x, t.y)
        shape.label = (self.tr("new bus") if new else (self.tr("bus %s") % t.name if t.name else self.tr("bus")),
                       *self._cursor)
        sc.ghost.set_shapes([shape])

    def model_changed(self) -> None:
        """A new revision is on the screen: forget a starting bus that no longer exists."""
        t, m = self.first, self.scene.model
        if t is not None:
            name = t.name
            waiting = any(t is b for p in self.pending for b in p.buses)
            if name is not None and name.lower() in m.bus_index:
                j = m.bus_index[name.lower()]
                self.first = Terminal(float(self.scene.px[j]), float(self.scene.py[j]), bus=m.bus_names[j])
            elif not waiting and (t.new is None or t.new.name is not None or t.new.sent):
                self.first = None                          # deleted, undone or refused by the engine
                self._say()
        self.refresh()

    # ------------------------------------------------------------- creating
    def _create(self, terminals: list[Terminal], spot: tuple[float, float] | None) -> None:
        w, cls = self.w, self.cls
        name, letters, wanted = w.take_place_options()
        s = w.ctl.session
        owned = [t for t in terminals if t.new is not None and not t.new.sent]       # the buses this edit creates
        for t in owned:
            t.new.sent = True

        def build(ops):
            names, layout, taken = [], {}, set()
            for t in terminals:
                if t.new is None:
                    bus = t.bus
                elif not any(t is o for o in owned):
                    bus = t.new.name                          # created by an edit queued before this one
                    if bus is None or bus.lower() not in s.layout:
                        raise PlanError(self.tr("the bus it starts from was not created"))
                else:
                    bus = wanted.pop(0) if wanted else ops.unique_bus(taken)
                    taken.add(bus)
                    t.new.name = bus
                    layout[bus] = (float(t.x), float(-t.y))
                names.append(bus)
            phases, specs, extra = connection.for_new(ops.s.schema.cls(cls), letters, names)
            c, created = ops.create_element(cls, specs, name=name, phases=phases, extra=extra)
            if spot is not None:
                layout[f"{cls}.{created}"] = (float(spot[0]), float(-spot[1]))
            return [c], layout, (cls, created)

        entry = _Pending(self._shape(terminals, spot), owned)
        self.pending.append(entry)

        def end():
            if entry in self.pending:                  # (not after another circuit was opened)
                self.pending.remove(entry)
                self.model_changed()

        if w.ctl.edit(f"New {cls}", build, on_done=lambda info: self.created.emit(*info), on_end=end) is None:
            end()
