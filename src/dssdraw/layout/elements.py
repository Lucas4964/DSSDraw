"""Computed positions for element symbols (y up, like OpenDSS coordinates).

* ``SERIES`` (transformer, series reactor...): midway between its buses; parallel
  ones side by side.
* ``SHUNT`` (load, source, generator...): next to its bus, in a free gap between
  the branches, below the bus when there is room; several fan out.
* ``ATTACHED`` (controls, meters): beside the element they act on.  Protective
  devices on a line sit on the line itself.
* Lines have no position.  A switch line shows its symbol at its midpoint
  (``fixed``: it follows the line and cannot be moved on its own).

``overrides`` (sidecar positions, by ``class.name``) replace computed positions; a third number
is the direction of a transformer that was turned, which no longer depends on its buses.
Distances and sizes are in steps of the grid (:func:`grid_step`), so every circuit has the
same proportions; where two buses are near each other the symbols get smaller.
Everything is vectorized except ``ATTACHED`` and parallel elements, which are few.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..model.circuit import ATTACHED, LINE, SERIES, SHUNT, CircuitModel

INLINE_CLASSES = {"fuse", "relay", "recloser"}     # drawn on the line they protect
METERS = {"monitor", "energymeter", "sensor"}
DOWN = 1.5 * np.pi
MARGIN, PITCH = np.radians(35.0), np.radians(55.0)  # fan of shunts: to the branches, between symbols
HANG, SYMBOL = 3.0, 1.3    # in grid steps: from a bus to its symbols, radius of a symbol with room
_FRACTIONS = (0.5, 0.3, 0.7, 0.15, 0.85, 0.4, 0.6, 0.2, 0.8)


@dataclass
class Placement:
    x: np.ndarray            # symbol centre per element (NaN: no symbol)
    y: np.ndarray
    size: np.ndarray         # symbol radius (layout units)
    angle: np.ndarray        # direction of the symbol's axis: first bus -> second / bus -> shunt
    fixed: np.ndarray        # follows a line: not movable on its own
    stored: np.ndarray       # position comes from the overrides
    turned: np.ndarray       # ... and so does the angle


def typical_unit(m: CircuitModel, x: np.ndarray, y: np.ndarray) -> float:
    """Length scale of the drawing: the median distance between connected buses."""
    if len(m.branch_b1):
        d = np.hypot(x[m.branch_b1] - x[m.branch_b2], y[m.branch_b1] - y[m.branch_b2])
        d = d[d > 0]
        if len(d):
            return float(np.median(d))
    return 2.5                                      # a new circuit is shown 10 units wide


def grid_step(unit: float) -> float:
    """Spacing of the grid: a round number, about eight of them in a typical line.  It takes
    ten pixels at a zoom of 100 %."""
    k = unit / 8.0
    power = 10.0 ** math.floor(math.log10(k))
    return min((s * power for s in (1.0, 2.0, 2.5, 5.0, 10.0)), key=lambda s: abs(math.log(s / k)))


def series_size(length, unit: float):
    """Symbol radius of an element between two buses at this distance."""
    s = SYMBOL * grid_step(unit)
    return np.clip(0.22 * length, 0.25 * s, s)


def shunt_size(dist, unit: float):
    """... and of one at this distance from its bus."""
    s = SYMBOL * grid_step(unit)
    return np.clip(0.435 * dist, 0.25 * s, s)


def place(m: CircuitModel, bx: np.ndarray, by: np.ndarray, unit: float,
          overrides: dict[str, tuple[float, ...]] | None = None) -> Placement:
    n = len(m.elem_names)
    p = Placement(np.full(n, np.nan), np.full(n, np.nan), np.zeros(n), np.zeros(n), np.zeros(n, bool),
                  np.zeros(n, bool), np.zeros(n, bool))
    if not n:
        return p
    moved = {}
    for key, pos in (overrides or {}).items():
        if "." in key and (i := m.elem_index.get(key)) is not None:
            moved[i] = pos
    role, ends = m.elem_role, m.elem_ends

    _place_series(m, p, bx, by, unit)
    movable = {i: v for i, v in moved.items() if role[i] in (SERIES, SHUNT, ATTACHED) and not p.fixed[i]}
    _override(p, {i: v for i, v in movable.items() if role[i] == SERIES})
    _place_shunts(m, p, bx, by, unit)
    _override(p, {i: v for i, v in movable.items() if role[i] == SHUNT})
    sh = np.flatnonzero((role == SHUNT) & (ends[:, 0] >= 0))
    dx, dy = p.x[sh] - bx[ends[sh, 0]], p.y[sh] - by[ends[sh, 0]]
    p.angle[sh] = np.arctan2(dy, dx)
    own = p.stored[sh]
    p.size[sh[own]] = shunt_size(np.hypot(dx, dy)[own], unit)
    place_attached(m, p, bx, by, unit, {i: v for i, v in movable.items() if role[i] == ATTACHED})
    return p


def _override(p: Placement, values: dict[int, tuple[float, ...]]) -> None:
    for i, (x, y, *degrees) in values.items():
        p.x[i], p.y[i], p.stored[i] = x, y, True
        if degrees:
            p.angle[i], p.turned[i] = math.radians(degrees[0]), True


def series_axis(m: CircuitModel, s: np.ndarray, bx: np.ndarray, by: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Direction and length from the first bus of each element ``s`` to the second one (or to
    the middle of the other two)."""
    a, b, c = m.elem_ends[s].T
    dx, dy = (bx[b] + bx[c]) / 2 - bx[a], (by[b] + by[c]) / 2 - by[a]
    return np.arctan2(dy, dx), np.hypot(dx, dy)


def _place_series(m: CircuitModel, p: Placement, bx, by, unit) -> None:
    s = np.flatnonzero((m.elem_role == SERIES) | ((m.elem_role == LINE) & m.elem_switch))
    if not len(s):
        return
    p.fixed[s] = m.elem_role[s] == LINE
    a, b, c = m.elem_ends[s].T
    p.angle[s], length = series_axis(m, s, bx, by)
    p.x[s], p.y[s] = (bx[a] + (bx[b] + bx[c]) / 2) / 2, (by[a] + (by[b] + by[c]) / 2) / 2
    p.size[s] = series_size(length, unit)

    # parallel elements (same pair of buses): side by side; a line between them keeps the middle
    br = np.sort(np.stack([m.branch_b1, m.branch_b2], axis=1), axis=1)
    _, first, inverse, count = np.unique(br[:, 0] * m.n_buses + br[:, 1], return_index=True, return_inverse=True,
                                         return_counts=True)
    dup = np.flatnonzero(count[inverse] > 1)
    groups: dict[int, list[int]] = {}
    for k in dup.tolist():
        e = int(m.branch_elem[k])
        if e not in groups.setdefault(int(inverse[k]), []):
            groups[int(inverse[k])].append(e)
    done: set[int] = set()
    controlled = set(m.elem_target.values())
    for es in groups.values():
        sym = [e for e in es if m.elem_role[e] == SERIES and e not in done]
        lines = any(m.elem_role[e] == LINE for e in es)
        if len(sym) + lines < 2:
            continue
        done.update(sym)
        pitch = 5.8 if controlled.intersection(sym) else 2.8          # room for a control between them
        for k, e in enumerate(sym):
            off = (k // 2 + 1) * (1 if k % 2 == 0 else -1) if lines else k - (len(sym) - 1) / 2
            ref = p.angle[e] if int(m.elem_ends[e, 0]) <= int(m.elem_ends[e, 1]) else p.angle[e] + np.pi
            d = off * pitch * p.size[e]
            p.x[e] -= d * np.sin(ref)
            p.y[e] += d * np.cos(ref)


def _place_shunts(m: CircuitModel, p: Placement, bx, by, unit) -> None:
    sh = np.flatnonzero(m.elem_role == SHUNT)
    if not len(sh):
        return
    nb = m.n_buses
    bus = m.elem_ends[sh, 0]
    wanted = np.zeros(nb, bool)
    wanted[bus] = True

    # directions of the branches at each bus: to the other bus, or to the branch's symbol
    be, b1, b2 = m.branch_elem, m.branch_b1, m.branch_b2
    ser = m.elem_role[be] == SERIES
    tx1, ty1 = np.where(ser, p.x[be], bx[b2]), np.where(ser, p.y[be], by[b2])
    tx2, ty2 = np.where(ser, p.x[be], bx[b1]), np.where(ser, p.y[be], by[b1])
    B = np.concatenate([b1, b2])
    dx = np.concatenate([tx1 - bx[b1], tx2 - bx[b2]])
    dy = np.concatenate([ty1 - by[b1], ty2 - by[b2]])
    blen = np.concatenate([np.hypot(bx[b1] - bx[b2], by[b1] - by[b2])] * 2)
    ok = wanted[B] & ((dx != 0) | (dy != 0))
    B, A, blen = B[ok], np.arctan2(dy[ok], dx[ok]) % (2 * np.pi), blen[ok]

    start, width = np.full(nb, 0.5 * np.pi), np.full(nb, 2 * np.pi)     # an isolated bus: all round
    reach = np.full(nb, np.inf)
    if len(B):
        np.minimum.at(reach, B, np.where(blen > 0, blen, np.inf))
        o = np.lexsort((A, B))
        B, A = B[o], A[o]
        last = np.r_[B[1:] != B[:-1], True]
        head = np.flatnonzero(np.r_[True, last[:-1]])                   # first entry of each bus
        nxt = np.r_[A[1:], 0.0]
        nxt[last] = A[head] + 2 * np.pi
        gap = nxt - A
        down = (DOWN - A) % (2 * np.pi)
        room = (down >= MARGIN) & (gap - down >= MARGIN)
        score = np.minimum(gap, np.pi) + np.where(room, 0.5, 0.0)       # below the bus when there is room
        o = np.lexsort((score, B))
        best = o[np.flatnonzero(np.r_[B[o][1:] != B[o][:-1], True])]
        start[B[best]], width[B[best]] = A[best], gap[best]

    # slot of every shunt within its bus, in rings of as many as fit in the gap
    o = np.argsort(bus, kind="stable")
    sb = bus[o]
    head = np.flatnonzero(np.r_[True, sb[1:] != sb[:-1]])
    count = np.diff(np.r_[head, len(sb)])
    slot = np.empty(len(sb), np.int64)
    slot[o] = np.arange(len(sb)) - np.repeat(head, count)
    total = np.empty(len(sb), np.int64)
    total[o] = np.repeat(count, count)
    w, s0 = width[bus], start[bus]
    per = np.clip(np.floor((w - 2 * MARGIN) / PITCH + 1e-9) + 1, 1, 7).astype(np.int64)
    ring = slot // per
    in_ring = np.minimum(per, total - ring * per)
    half = (in_ring - 1) / 2 * PITCH
    lo, hi = MARGIN + half, w - MARGIN - half
    down = (DOWN - s0) % (2 * np.pi)
    below = (down >= MARGIN) & (w - down >= MARGIN) & (hi > lo)
    centre = np.where(below, np.clip(down, lo, np.maximum(lo, hi)), w / 2)
    ang = s0 + centre + (slot % per - (in_ring - 1) / 2) * PITCH
    dist = _hang(reach[bus], unit)
    r = dist * (1 + 0.8 * ring)
    p.x[sh], p.y[sh] = bx[bus] + r * np.cos(ang), by[bus] + r * np.sin(ang)
    p.size[sh] = shunt_size(dist, unit)


def _hang(reach, unit: float):
    """Distance from a bus to its symbols; ``reach``: to the nearest bus connected to it."""
    g = grid_step(unit)
    return np.clip(0.5 * reach, 0.8 * g, HANG * g)


def place_attached(m: CircuitModel, p: Placement, bx, by, unit,
                   moved: dict[int, tuple[float, ...]], only: set[int] | None = None) -> None:
    """Controls and meters, beside their target (``only``: just those of these targets)."""
    full = SYMBOL * grid_step(unit)
    on_line: dict[int, list[int]] = {}
    beside: dict[int, int] = {}
    for i, t in m.elem_target.items():
        if only is not None and t not in only:
            continue
        a, b = int(m.elem_ends[t, 0]), int(m.elem_ends[t, 1])
        line = m.elem_role[t] == LINE
        if not line and np.isnan(p.x[t]) or line and a < 0:
            continue
        low = m.elem_class[i].lower()
        inline = line and low in INLINE_CLASSES
        most, p.angle[i], p.fixed[i] = (0.75 if inline else 0.8 if low in METERS else 1.0) * full, 0.0, False
        if line:
            dx, dy = bx[b] - bx[a], by[b] - by[a]
            length = float(np.hypot(dx, dy))
            axis = float(np.arctan2(dy, dx))
            p.size[i] = min(most, max(0.2 * length, 0.25 * full))
        else:
            axis = float(p.angle[t])
            p.size[i] = min(most, float(p.size[t])) or most
        if inline:
            seen = on_line.setdefault(t, [])
            taken = 1 if m.elem_switch[t] else 0
            f = _FRACTIONS[(len(seen) + taken) % len(_FRACTIONS)]
            seen.append(i)
            p.x[i], p.y[i], p.angle[i] = bx[a] + f * dx, by[a] + f * dy, axis
        else:
            k = beside.get(t, 0)
            beside[t] = k + 1
            side, step = (1 if k % 2 == 0 else -1), k // 2
            if line:                                      # near the first terminal, off the line
                ox, oy, d = bx[a] + 0.25 * dx, by[a] + 0.25 * dy, 1.9 * p.size[i]
            else:
                ox, oy, d = p.x[t], p.y[t], 1.1 * p.size[t] + 1.8 * p.size[i]
            d += step * 2.6 * p.size[i]
            nx, ny = -np.sin(axis), np.cos(axis)
            if ny < -1e-9 or abs(ny) <= 1e-9 and nx < 0:  # the first one above (or to the right)
                nx, ny = -nx, -ny
            p.x[i], p.y[i] = ox + side * d * nx, oy + side * d * ny
        if i in moved:
            p.x[i], p.y[i], p.stored[i] = *moved[i][:2], True
            if inline:
                p.angle[i] = 0.0


def free_spot(m: CircuitModel, p: Placement, bx, by, unit: float, bus: int | None, at: tuple[float, float],
              taken: list[tuple[float, float]] = (), way: tuple[float, float] | None = None) -> tuple[float, float]:
    """A place for one more symbol beside a bus (``None``: a new bus at ``at``): below it
    if possible, away from its branches and from the symbols already there; or in the
    direction ``way``, whatever is there."""
    x0, y0 = at
    dirs, reach = np.empty(0), math.inf
    if bus is not None:
        far, near = [], []
        for a, b in ((m.branch_b1, m.branch_b2), (m.branch_b2, m.branch_b1)):
            k = np.flatnonzero(a == bus)
            e = m.branch_elem[k]
            series = m.elem_role[e] == SERIES
            tx, ty = np.where(series, p.x[e], bx[b[k]]), np.where(series, p.y[e], by[b[k]])
            far.append(np.arctan2(ty - y0, tx - x0))
            near.append(np.hypot(bx[b[k]] - x0, by[b[k]] - y0))
        dirs, near = np.concatenate(far), np.concatenate(near)
        near = near[near > 0]
        reach = float(near.min()) if len(near) else math.inf
    dist = float(_hang(reach, unit))
    if way is not None:
        return float(x0 + dist * way[0]), float(y0 + dist * way[1])
    ok = ~np.isnan(p.x) & (np.hypot(p.x - x0, p.y - y0) < 6 * dist)
    sx, sy = np.r_[p.x[ok], [t[0] for t in taken]], np.r_[p.y[ok], [t[1] for t in taken]]
    for ring in (1.0, 1.8, 2.6):
        for k in range(15):
            ang = DOWN + np.radians(25.0) * ((k + 1) // 2) * (1 if k % 2 else -1)
            x, y = x0 + ring * dist * np.cos(ang), y0 + ring * dist * np.sin(ang)
            if len(dirs) and np.abs((dirs - ang + np.pi) % (2 * np.pi) - np.pi).min() < np.radians(30.0):
                continue
            if len(sx) and np.hypot(sx - x, sy - y).min() < 0.75 * dist:
                continue
            return float(x), float(y)
    return float(x0), float(y0 - dist)
