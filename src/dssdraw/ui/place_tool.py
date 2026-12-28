"""Putting new elements on the canvas.  The tool shows what a click will do before it is done.

* A component chosen in a menu goes with the pointer as a whole, in the frame of what is selected,
  until a click puts it in its place.  A terminal that comes near a bus is connected to it; the
  others get buses of their own.  Controls and meters wait for a click on an element.
* Click after click (the letters and the button of the line): the line, or the symbol, goes from
  bus to bus - click, click, or press, drag, release - and lines go on from the last bus until
  Enter or a right click.  An element of one bus goes on a bus or on an empty place; press on
  the bus and drag to choose where the symbol goes.

A finished element is drawn as provisional until the engine confirms it, and drawing goes on in
the meantime - also from a bus that does not exist for the engine yet: its name is resolved when
the queued edit runs, on the session thread.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from PyQt6.QtCore import QObject, pyqtSignal

from ..layout.elements import free_spot, series_size, shunt_size
from ..layout.turn import turned
from ..model.circuit import ATTACHED, SERIES, SHUNT
from ..project import cables, connection, line_geometry
from ..project.operations import VARIANTS, attach_props, terminal_count
from ..project.planner import PlanError
from ..viz.canvas import MAGNET_PX
from ..viz.ghost import Shape
from ..viz.network import CAP_PX
from ..viz.symbols import kind_for_class, kind_for_new
from . import cable_file

HALF = 4                                       # steps of the grid from the middle of a component to its terminals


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
    placed = pyqtSignal()                      # the component is in its place
    prompt = pyqtSignal(str)
    incomplete = pyqtSignal(str, object)       # name of a line, and why it has no LineCode (line_geometry.Why)

    def __init__(self, window):
        super().__init__(window)
        self.w = window
        self.cls: str | None = None
        self.whole = False                     # the component goes with the pointer
        self.terminals = 0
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
        """Draw click after click."""
        self._begin(cls, cls, False)
        self.kind = None if cls.lower() == "line" else kind_for_class(cls, SERIES if self.terminals > 1 else SHUNT)
        self._say()
        self.refresh()

    def carry(self, what: str, at: tuple[float, float]) -> None:
        """The component goes with the pointer; until this moves, it is at ``at``.  ``what``: a
        class, or one of the variants that the menus offer."""
        cls, self.extra = VARIANTS.get(what, (what, ()))
        self._begin(cls, what, True)
        self.way = (0.0, 1.0) if self.terminals < 2 else (1.0, 0.0)      # to the symbol, or to the second terminal
        self.turned = False
        self._cursor = at
        self._say()
        self.refresh()

    def _begin(self, cls: str, what: str, whole: bool) -> None:
        self.cls, self.what, self.whole = cls, what, whole
        self.terminals = terminal_count(self.w.ctl.schema, cls)
        self.first = self.pressed = self._cursor = None
        self._dragging = False

    @property
    def turns(self) -> bool:
        """Whether there is a component to turn."""
        return self.cls is not None and self.whole and self.terminals > 0

    def reset(self) -> None:
        """Another circuit was opened."""
        self.pending.clear()
        self.stop()

    def stop(self) -> None:
        self.cls = self.first = self.pressed = self._cursor = None
        self.whole = False
        self.refresh()

    def end_sequence(self) -> bool:
        """Stop continuing from the last bus.  False if there was nothing to stop."""
        if self.cls is None or self.first is None:
            return False
        self.first = self.pressed = None
        self._say()
        self.refresh()
        return True

    def _say(self) -> None:
        if self.whole and not self.terminals:
            text = self.tr("%s: click the element it acts on (Shift + click goes on, Esc gives up)") % self.what
        elif self.whole:
            text = self.tr("%s: click to put it in its place (Ctrl+R turns it, Shift + click puts another one, "
                           "Esc gives up)") % self.what
        elif self.terminals < 2:
            text = self.tr("%s: click a bus, or press on a bus and drag to place the symbol; "
                           "click empty space for a new bus (Esc to stop)") % self.cls
        elif self.first is None:
            text = self.tr("%s: click the first bus or empty space, or drag from bus to bus (Esc to stop)") % self.cls
        else:
            text = self.tr("%s: click the next bus or empty space (right click or Enter ends, Esc stops)") % self.cls
        self.prompt.emit(text)

    # -------------------------------------------------------------- pointer
    def _caught(self, x: float, y: float) -> Terminal | None:
        """The bus that attracts a point, if there is one near."""
        best, found, sc = MAGNET_PX * self.w.canvas.pixel(), None, self.scene
        if (j := sc.bus_near(x, y, best)) is not None:
            found = Terminal(float(sc.px[j]), float(sc.py[j]), bus=sc.model.bus_names[j])
            best = math.hypot(found.x - x, found.y - y)
        waiting = [t for p in self.pending for t in p.buses]
        for t in waiting + ([self.first] if self.first is not None else []):
            d = math.hypot(t.x - x, t.y - y)
            if d <= best:
                best, found = d, t
        return found

    def _target(self, x: float, y: float) -> Terminal:
        """The bus that attracts the pointer, or a new one at the (snapped) point."""
        found = self._caught(x, y)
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
        if not self.whole:                                # (a component stays where it was)
            self._cursor = None
        self.refresh()

    def press(self, x: float, y: float) -> None:
        self._cursor = (x, y)
        self.pressed = None if self.whole else self._target(x, y)
        self.refresh()

    def release(self, x: float, y: float, dragged: bool) -> None:
        dragged = dragged and self._away(x, y)
        start, self.pressed, self._dragging = self.pressed, None, False
        self._cursor = (x, y)
        if self.cls is None:
            return
        if self.whole:
            self.put()
            return
        if start is None:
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

    # ------------------------------------------------- the whole component
    def put(self) -> None:
        """Leave the component where it is."""
        self._create(*self._carried())
        self.placed.emit()

    def turn(self, how: str) -> None:
        if self.terminals < 2 and not self.turned:         # from where the symbol is beside this bus
            (t,), (x, y) = self._carried()
            dx, dy = x - t.x, y - t.y
            self.way = (math.copysign(1.0, dx), 0.0) if abs(dx) > abs(dy) else (0.0, math.copysign(1.0, dy))
        self.way = turned(*self.way, how, upright=self.way[0] == 0)
        self.turned = True
        self.refresh()

    def _carried(self) -> tuple[list[Terminal], tuple[float, float] | None]:
        """The terminals of the component at the pointer, and the place of the symbol beside its bus."""
        (x, y), (ux, uy) = self._cursor, self.way
        if self.terminals < 2:                             # the terminal is at the pointer
            t = self._target(x, y)
            return [t], self._spot(t, self.way if self.turned or self._is_new(t) else None)
        half = HALF * self.scene.grid_step                 # its middle is there
        x, y = self.w.canvas.snapped(x, y)
        ends = [self._target(x - half * ux, y - half * uy), self._target(x + half * ux, y + half * uy)]
        caught = [not self._is_new(t) for t in ends]
        if ends[0].same_bus(ends[1]):                      # (from far, both are near it)
            near = [math.hypot(ends[k].x - x - s * ux * half, ends[k].y - y - s * uy * half) for k, s in ((0, -1), (1, 1))]
            caught = [near[0] <= near[1], near[0] > near[1]]
        if caught[0] != caught[1]:                         # the other one stays in line with it
            k = caught.index(True)
            t, s = ends[k], 2 * half * (1 if k == 0 else -1)
            other = self._caught(t.x + s * ux, t.y + s * uy)
            ends[1 - k] = other if other is not None and not other.same_bus(t) else \
                Terminal(t.x + s * ux, t.y + s * uy, new=NewBus())
        return ends, None

    def _phases(self) -> int:
        return max(sum(b.isChecked() for c, b in self.w.phase_buttons.items() if c != "N"), 1)

    def _whole_shape(self, terminals: list[Terminal], spot: tuple[float, float] | None) -> Shape:
        """As it will be, in the frame of what is selected."""
        shape = replace(self._shape(terminals, spot), solid=True, phases=self._phases(), frame=True)
        if self.kind is not None and self.cls.lower() != "line":           # (the line of a switch goes from bus to bus)
            shape.wires, shape.ends, shape.hangs = [], [(t.x, t.y) for t in terminals], self.terminals < 2
        shape.note = " - ".join((t.name or self.tr("bus")) if not self._is_new(t) else self.tr("new bus") for t in terminals)
        return shape

    # --------------------------------------------------- controls and meters
    def _refusal(self, element: str) -> str:
        """Why it cannot act on this element, or nothing."""
        try:
            attach_props(self.w.ctl.schema, self.cls, element)
        except PlanError as e:
            return str(e)
        return ""

    def _beside(self) -> Shape:
        """The symbol of a control beside the pointer, and what it would act on."""
        px, over = self.w.canvas.pixel(), self.w.canvas.over
        name = self.scene.model.elem_names[over[1]] if over is not None and over[0] == "element" else ""
        x, y = self._cursor
        return Shape(symbol=(self.kind, x + 2.2 * CAP_PX * px, y - 1.8 * CAP_PX * px, CAP_PX * px, 0.0), solid=True, frame=True,
                     note=self._refusal(name) or self.tr("on %s") % name if name else self.tr("click an element"))

    def attach(self, kind: str, index: int) -> None:
        """A click with a control or a meter."""
        w = self.w
        if self.cls is None or w.project is None:
            return
        if kind != "element":
            w.statusBar().showMessage(self.tr("Click an element (its symbol or its line)"), 4000)
            return
        element, cls = w.project.model.elem_names[index], self.cls
        if why := self._refusal(element):
            w.statusBar().showMessage(why, 6000)
            return
        name = w.place_name.text().strip() or None
        w.place_name.clear()

        def build(ops):
            c, created = ops.attach_control(cls, element, name)
            return [c], None, (cls, created)

        w.ctl.edit(f"New {cls} on {element}", build, on_done=lambda info: self.created.emit(*info))
        self.placed.emit()

    # ------------------------------------------------------------- previews
    def _spot(self, t: Terminal, way: tuple[float, float] | None = None) -> tuple[float, float]:
        """A free place for a symbol beside a bus, or the one in the direction ``way`` (scene coordinates)."""
        sc = self.scene
        taken = [(p.shape.symbol[1], -p.shape.symbol[2]) for p in self.pending if p.shape.symbol is not None]
        j = sc.model.bus_index.get(t.bus.lower()) if t.bus else None
        x, y = free_spot(sc.model, sc.sym, sc.px, -sc.py, sc.unit, j, (t.x, -t.y), taken, way and (way[0], -way[1]))
        return x, -y

    def _shape(self, terminals: list[Terminal], spot: tuple[float, float] | None) -> Shape:
        u = self.scene.unit
        dots = [(t.x, t.y) for t in terminals if t.new is not None]
        if self.terminals < 2:
            t = terminals[0]
            d = math.hypot(spot[0] - t.x, spot[1] - t.y)
            r = float(shunt_size(d, u))
            return Shape([(t.x, t.y, *spot)], (self.kind, *spot, r, math.atan2(spot[1] - t.y, spot[0] - t.x)), dots)
        a, b = terminals
        line = (a.x, a.y, b.x, b.y)
        if self.kind is None:
            return Shape([line], None, dots)
        length = math.hypot(b.x - a.x, b.y - a.y)
        r = float(series_size(length, u))
        return Shape([line], (self.kind, (a.x + b.x) / 2, (a.y + b.y) / 2, r, math.atan2(b.y - a.y, b.x - a.x)), dots)

    def refresh(self) -> None:
        """Redraw the preview at the pointer and the elements waiting for the engine."""
        sc = self.scene
        sc.provisional.set_shapes([p.shape for p in self.pending])
        if self.cls is None or self._cursor is None or sc.model is None:
            sc.ghost.set_shapes([])
            return
        if self.whole:
            role = SERIES if self.terminals > 1 else SHUNT if self.terminals else ATTACHED
            self.kind = None if self.what.lower() == "line" else kind_for_new(self.what, role, self._phases())
            if not self.terminals:
                sc.ghost.set_shapes([self._beside()])
                return
            terminals, spot = self._carried()
            sc.ghost.set_shapes([self._whole_shape(terminals, spot)] +
                                [Shape(ring=(t.x, t.y)) for t in terminals if not self._is_new(t)])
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
        w, cls, what = self.w, self.cls, self.what
        page, line = w.side.selection, what.lower() == "line"
        made = page.made if line else None                    # its LineCode may not be in the circuit yet
        more = (self.extra if self.whole else ()) + (page.line_props() if line and made is None else ())
        found = cable_file.remembered(w.ctl.schema.cls(cables.CLASS)) if made else []
        shape = replace(self._whole_shape(terminals, spot), frame=False, note="") if self.whole else self._shape(terminals, spot)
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
            before, of_code, why = line_geometry.for_new(ops.s, letters, made, found, w.ctl.calculator.calculate) if made else ([], (), None)
            c, created = ops.create_element(cls, specs, name=name or ops.unique_name(cls, word=what), phases=phases,
                                            extra=extra + more + of_code)
            if spot is not None:
                layout[f"{cls}.{created}"] = (float(spot[0]), float(-spot[1]))
            return [*before, c], layout, (cls, created, why)

        entry = _Pending(shape, owned)
        self.pending.append(entry)

        def end():
            if entry in self.pending:                  # (not after another circuit was opened)
                self.pending.remove(entry)
                self.model_changed()

        def done(info) -> None:
            cls, created, why = info
            self.created.emit(cls, created)
            if why is not None:                        # it is there, but without the LineCode
                self.incomplete.emit(created, why)

        if w.ctl.edit(f"New {what}", build, on_done=done, on_end=end) is None:
            end()
