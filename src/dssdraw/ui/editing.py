"""The commands of the Edit menu, on everything that is selected.

A group is cut, copied, duplicated, deleted, turned, enabled or disabled in one step of Undo.  A
copy has new names and new buses, and a control in it acts on the copy of its element; a control
whose element is not copied stays out.  Nothing of this moves or deletes anything while the
drawing is locked (``Actions.sync`` greys it out; the mouse and the keys ask ``locked``).
"""

from __future__ import annotations

from concurrent.futures import Future

import numpy as np
from PyQt6.QtCore import QObject
from PyQt6.QtWidgets import QMessageBox

from ..layout.turn import FLIP, RIGHT
from ..model.circuit import LINE, SHUNT
from ..project.operations import Operations, Pasted
from ..project.planner import SetProperty

APART = 3                                      # steps of the grid between a copy and the original
_SHOWN = 20                                    # names in a question


class Editing(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.w = win
        self._clip: Future | None = None       # what was copied, once the edits before it are done
        self._times = 0                        # how many steps away the next paste goes
        self._pivot: tuple | None = None       # the selection of the last turn, and what it turned around

    # ---------------------------------------------------------- what is selected
    @property
    def _model(self):
        return self.w.project.model

    def _elems(self) -> list[int]:
        return self.w.canvas.selected_elems

    def objects(self) -> list[tuple[str, str]]:
        """(class, name) of what is selected.  Data has no place in the drawing: only the tree selects it."""
        w = self.w
        if w.project is None:
            return []
        if self._elems():
            return [tuple(self._model.elem_names[e].split(".", 1)) for e in self._elems()]
        return [w.selected] if w.selected is not None else []

    def _title(self, objects: list) -> str:
        return "%s.%s" % tuple(objects[0]) if len(objects) == 1 else self.tr("%d elements") % len(objects)

    def _say(self, text: str) -> None:
        self.w.statusBar().showMessage(text, 6000)

    def _open(self) -> bool:
        """Whether the drawing can be changed now."""
        if self.w.canvas.locked:
            self._say(self.tr("The drawing is locked: View > Lock unlocks it"))
        return self.w.project is not None and not self.w.canvas.locked

    # ------------------------------------------------------------------- select
    def select_all(self) -> None:
        self.w.canvas.select_group(*self.w.scene.all_items())

    def select_none(self) -> None:
        self.w.canvas.select_group([], [])

    def select_inside(self) -> None:
        self.w.use_mode("select")
        self.w.canvas.setFocus()
        self.w.canvas.start_polygon()

    def lock(self, on: bool) -> None:
        """Nothing moves or goes away by accident; everything can still be selected, opened and given values."""
        w = self.w
        w.canvas.locked = on
        if on and w.placing is not None:
            w.use_mode("select")
        w.sync_actions()
        self._say(self.tr("The drawing is locked") if on else self.tr("The drawing is not locked"))

    # ---------------------------------------------------------------- clipboard
    @property
    def can_paste(self) -> bool:
        return self._clip is not None

    def forget(self) -> None:
        """Another circuit was opened."""
        self._clip = self._pivot = None

    def _copied(self, elems: list[int]) -> tuple[list[int], list[int]]:
        """The elements that a copy takes, and the controls and meters that stay out, because what they act
        on is not copied.  Alone, they are copied to act on the same elements."""
        target, chosen = self._model.elem_target, set(elems)
        if all(e in target for e in elems):
            return elems, []
        while lost := {e for e in chosen if e in target and target[e] not in chosen}:
            chosen -= lost
        return [e for e in elems if e in chosen], [e for e in elems if e not in chosen]

    def _places(self, elems: list[int]) -> dict:
        """Where these elements and their buses are, as in the layout."""
        m, sc, out = self._model, self.w.scene, {}
        for e in elems:
            out.update({m.bus_names[j].lower(): (float(sc.px[j]), float(-sc.py[j])) for j in m.elem_buses[e] if j >= 0})
            if sc.movable(e) and (m.elem_role[e] == SHUNT or sc.sym.stored[e]):
                out[m.elem_names[e].lower()] = sc.placed(e)
        return out

    def copy(self) -> bool:
        w, objects = self.w, self.objects()
        if not objects:
            self._say(self.tr("Select the elements to copy: their buses go along"))
            return False
        w.commit_typed()
        elems, left = self._copied(self._elems())
        if elems:
            objects = [tuple(self._model.elem_names[e].split(".", 1)) for e in elems]
        places = self._places(elems)
        self._clip = w.ctl.read(self.tr("Copying"), lambda ops: ops.clip(objects, places))
        self._times = 1
        w.sync_actions()
        text = self.tr("Copied %s") % self._title(objects)
        if left:
            names = [self._model.elem_names[e] for e in left]
            text += self.tr("; not %s: what it acts on is not copied") % ", ".join(names[:5]) + (" ..." if len(names) > 5 else "")
            w.ctl.message.emit("warning", text)
        self._say(text)
        return True

    def cut(self) -> None:
        if self._open() and self.copy():
            self._times = 0                                       # it comes back to where it was
            self.delete()

    def paste(self) -> None:
        clip = self._clip
        if clip is None or not self._open():
            return
        step, times = APART * self.w.scene.grid_step, self._times
        self._times += 1
        self.w.ctl.edit(self.tr("Paste"), lambda ops: ops.paste(clip.result(), step, times),
                        post=lambda ops, made: ops.repair(clip.result(), made), on_done=self._pasted)

    def duplicate(self) -> None:
        if self._open() and self.copy():
            self.paste()

    def _pasted(self, made: Pasted) -> None:
        """The copies are what is selected now, with their buses: ready to be dragged."""
        w, m = self.w, self._model
        elems = [m.elem_index[n.lower()] for n in made.objects.values() if n.lower() in m.elem_index]
        if elems:
            w.canvas.select_group([m.bus_index[b.lower()] for b in made.buses.values() if b.lower() in m.bus_index], elems)
        elif made.objects:
            w.show_created(*list(made.objects.values())[-1].split(".", 1))

    # ------------------------------------------------------------------- delete
    def delete(self) -> None:
        w, objects = self.w, self.objects()
        if not self._open():
            return
        if not objects:
            self._say(self.tr("Select the elements to delete: a bus goes away with its last element"))
            return
        if w.props.current is not None and w.props.current in [*objects, w.group]:
            w.props.discard()
        title = self._title(objects)

        def confirm(gone: list[str], others: list[str], stay: list[str]) -> bool:
            if stay:
                self._say(self.tr("%s stays: it comes with New Circuit") % ", ".join(stay))
            if not gone or not others:
                return bool(gone)
            listed = "\n".join(others[:_SHOWN]) + ("\n..." if len(others) > _SHOWN else "")
            return QMessageBox.question(w, self.tr("Delete"), self.tr("These name %s:\n%s\n\nDelete them too?") % (title, listed)) \
                == QMessageBox.StandardButton.Yes

        w.ctl.delete_objects(objects, self.tr("Delete %s") % title, confirm)

    # ----------------------------------------------------------- rotate and flip
    def turn(self, how: str = RIGHT) -> None:
        """A quarter turn to the right ("R") or to the left ("L"), or a flip ("F")."""
        w = self.w
        if w.tool.turns:
            w.tool.turn(how)
            return
        if not self._open():
            return
        buses, elems = w.canvas.selected_buses, w.canvas.selected_elems
        if not buses and not elems:
            self._say(self.tr("Select what to turn"))
            return
        key = tuple(sorted(buses)), tuple(sorted(elems))
        layout, done = w.scene.turn(how, buses, elems, self._pivot[1] if self._pivot is not None and self._pivot[0] == key else None)
        if not layout:
            self._say(self.tr("A line goes from bus to bus: select its buses too") if any(
                self._model.elem_role[e] == LINE for e in elems) else self.tr("There is nothing to turn here"))
            return
        self._pivot = key, done.pivot
        w.scene.show(layout)                                      # at once: the edit only stores it
        w.ctl.apply([], self.tr("Flip") if how == FLIP else self.tr("Rotate"), layout=layout)

    # -------------------------------------------------------------------- align
    def align(self, axis: str) -> None:
        w = self.w
        if not self._open():
            return
        elems = [e for e in w.canvas.selected_elems if w.scene.movable(e)]
        if len(w.canvas.selected_buses) + len(elems) < 2:
            self._say(self.tr("Select two or more buses or symbols"))
            return
        keys = {("bus", j): (w.scene.px[j], w.scene.py[j]) for j in w.canvas.selected_buses}
        keys.update({("element", e): w.scene.symbol_pos(e) for e in elems})
        new = Operations.align(keys, axis)
        w.move_items(*({k: v for (what, k), v in new.items() if what == kind} for kind in ("bus", "element")))

    # --------------------------------------------------------- enabled, split
    def is_enabled(self) -> bool:
        elems = self._elems()
        return bool(elems) and bool(np.all(self._model.elem_enabled[elems]))

    def enable(self, on: bool) -> None:
        objects = [tuple(self._model.elem_names[e].split(".", 1)) for e in self._elems()]
        if objects:
            self.w.commit_typed()
            label = (self.tr("Enable %s") if on else self.tr("Disable %s")) % self._title(objects)
            intents = [SetProperty(c, n, "enabled", "yes" if on else "no") for c, n in objects]
            self.w.ctl.edit(label, lambda _ops: (intents, None, None))

    def split(self) -> None:
        """A new bus in the middle of the selected line."""
        w = self.w
        if not self._open():
            return
        if w.selected is None or w.selected[0].lower() != "line":
            self._say(self.tr("Select a Line to split"))
            return
        name, m = w.selected[1], self._model
        ends = m.elem_ends[m.elem_index[f"line.{name}".lower()]]
        if ends[0] == ends[1]:
            return
        middle = float(w.scene.px[ends[:2]].mean()), float(-w.scene.py[ends[:2]].mean())

        def build(ops):
            bus = ops.unique_bus(set())
            return ops.split_line(name, bus), {bus: middle}, ("Line", name)

        w.ctl.edit(self.tr("Split %s") % name, build, on_done=lambda info: w.show_created(*info))
