"""Quarter turns and flips of what is selected.

* A group of buses turns around its middle, with what hangs on them and what is between them.
* One bus stays where it is: what hangs on it goes around.
* An element that is not carried by its buses turns by itself: a load around its bus, a
  transformer where it is, a control around its element.  A line has no position of its own.

Distances and positions are the ones of the screen (y down); an angle is the direction of a
symbol's axis in degrees, y up, as the drawing stores it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ..model.circuit import ATTACHED, LINE, SERIES, SHUNT, CircuitModel
from .elements import Placement, series_axis

RIGHT, LEFT, FLIP = "R", "L", "F"
_TINY = 1e-6                                       # in steps of the grid


@dataclass
class Turn:
    buses: dict[int, tuple[float, float]] = field(default_factory=dict)
    elems: dict[int, tuple[float, float]] = field(default_factory=dict)
    angles: dict[int, float | None] = field(default_factory=dict)       # None: again as its buses are
    pivot: tuple[float, float] | None = None


def turned(dx: float, dy: float, how: str, upright: bool = False) -> tuple[float, float]:
    """A distance after a quarter turn to the right or to the left, or flipped: left to right, or top
    to bottom if it is ``upright`` (the other way would change nothing)."""
    if how == RIGHT:
        return -dy, dx
    if how == LEFT:
        return dy, -dx
    return (dx, -dy) if upright else (-dx, dy)


def turned_angle(degrees: float, how: str, upright: bool = False) -> float:
    """The same for the axis of a symbol, which stays along the page or across it."""
    a = math.radians(round(degrees / 90.0) * 90.0)
    dx, dy = turned(round(math.cos(a)), -round(math.sin(a)), how, upright)
    return math.degrees(math.atan2(-dy, dx)) % 360.0


def turn(m: CircuitModel, px: np.ndarray, py: np.ndarray, s: Placement, how: str, buses: list[int], elems: list[int],
         step: float, pivot: tuple[float, float] | None = None) -> Turn:
    """New places of the selected ``buses`` and ``elems`` and of what goes with them.  ``pivot``: the
    one of the last turn; it is used again while the group is there, so four turns end where they began."""
    out = Turn()
    chosen = np.zeros(m.n_buses + 1, bool)               # (an end that is -1 looks at the last one)
    chosen[buses] = True
    seen = ~np.isnan(s.x)
    within = chosen[m.elem_ends].all(axis=1)             # both ends on the selected buses
    carried = np.flatnonzero(within & seen & np.isin(m.elem_role, (SHUNT, SERIES))).tolist()
    carried += [i for i, t in m.elem_target.items() if within[t] and seen[i] and s.stored[i]]
    if buses:
        _group(out, m, px, py, s, how, buses, carried, step, pivot)
    done = set(carried) | {i for i, t in m.elem_target.items() if within[t]}       # (a control beside it follows it)
    for e in elems:
        if e not in done and seen[e] and m.elem_role[e] != LINE:
            _alone(out, m, px, py, s, how, e, step)
    return out


def _group(out: Turn, m, px, py, s, how, buses, carried, step, pivot) -> None:
    hung = [e for e in carried if m.elem_role[e] == SHUNT]
    x, y = np.r_[px[buses], s.x[hung]], np.r_[py[buses], -s.y[hung]]
    if len(buses) == 1:
        cx, cy = float(x[0]), float(y[0])
    else:
        cx, cy = (float(x.min()) + float(x.max())) / 2, (float(y.min()) + float(y.max())) / 2
        if pivot is not None and max(abs(pivot[0] - cx), abs(pivot[1] - cy)) <= 1.01 * step:
            cx, cy = pivot
        else:
            cx, cy = round(cx / step) * step, round(cy / step) * step
        out.pivot = cx, cy
    upright = bool(x.max() - x.min() <= _TINY * step)

    def at(x: float, y: float) -> tuple[float, float]:
        dx, dy = turned(x - cx, y - cy, how, upright)
        return cx + dx, cy + dy

    if len(buses) > 1:
        out.buses = {int(j): at(float(px[j]), float(py[j])) for j in buses}
    for e in carried:
        if m.elem_role[e] == SHUNT or s.stored[e]:       # (between its buses it follows them)
            out.elems[e] = at(float(s.x[e]), float(-s.y[e]))
        if s.turned[e]:
            out.angles[e] = turned_angle(math.degrees(s.angle[e]), how, upright)


def _alone(out: Turn, m, px, py, s, how, e: int, step: float) -> None:
    x, y, role = float(s.x[e]), float(-s.y[e]), m.elem_role[e]
    if role == SERIES:
        own, _length = series_axis(m, np.array([e]), px, -py)
        now = math.degrees(s.angle[e])
        new = turned_angle(now, how, upright=round(now / 90.0) % 2 == 1)
        out.elems[e] = x, y
        out.angles[e] = None if new == round(math.degrees(own[0]) / 90.0) * 90.0 % 360.0 else new
        return
    if role == ATTACHED:
        t = m.elem_target[e]
        if m.elem_role[t] == LINE:                       # to the other side of the line
            a, b = m.elem_ends[t, 0], m.elem_ends[t, 1]
            dx, dy = float(px[b] - px[a]), float(py[b] - py[a])
            f = ((x - px[a]) * dx + (y - py[a]) * dy) / max(dx * dx + dy * dy, 1e-300)
            fx, fy = float(px[a]) + f * dx, float(py[a]) + f * dy
            if math.hypot(x - fx, y - fy) > _TINY * step:
                out.elems[e] = 2 * fx - x, 2 * fy - y
            return
        cx, cy = float(s.x[t]), float(-s.y[t])
    else:
        j = m.elem_ends[e, 0]
        cx, cy = float(px[j]), float(py[j])
    dx, dy = x - cx, y - cy
    if math.hypot(dx, dy) > _TINY * step:
        dx, dy = turned(dx, dy, how, abs(dx) <= _TINY * step)
        out.elems[e] = cx + dx, cy + dy
