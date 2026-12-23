"""Display positions for buses.

* Buses with engine coordinates (BusCoords/LatLongCoords/GISCoords) keep them
  (``COORD``).
* Buses without coordinates but connected to positioned buses get a *derived*
  position next to their neighbour (``DERIVED``): fanned out by BFS.
* If no bus has coordinates, a schematic tree layout is computed from the
  source bus (``AUTO``).

Derived/auto positions are presentation only: they are never written to the
.dss files (the schematic layout lives in the project sidecar).

Both depend on the whole circuit, so adding one line would move other buses.
:func:`pinned_positions` gives the positions to store when an edit changes the
topology: what was on the screen stays where it was.
"""

from __future__ import annotations

from collections import deque

import numpy as np

from ..model.circuit import ATTACHED, CircuitModel

COORD, DERIVED, AUTO, STORED = 0, 1, 2, 3     # STORED: from the project sidecar


def _adjacency(m: CircuitModel) -> list[list[int]]:
    adj: list[list[int]] = [[] for _ in range(m.n_buses)]
    for a, b in zip(m.branch_b1.tolist(), m.branch_b2.tolist()):
        if a != b:
            adj[a].append(b)
            adj[b].append(a)
    return adj


def tree_layout(m: CircuitModel, adj: list[list[int]] | None = None,
                spacing: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    """Layered tidy layout (x = depth from source, y = leaf order), O(n)."""
    n = m.n_buses
    adj = adj or _adjacency(m)
    x, y = np.zeros(n), np.zeros(n)
    seen = np.zeros(n, dtype=bool)
    roots = [r for r in m.source_buses() if r >= 0] + list(range(n))
    next_leaf = 0.0
    for root in roots:
        if seen[root]:
            continue
        order, parent = [], {root: -1}
        seen[root] = True
        dq = deque([root])
        depth = {root: 0}
        while dq:
            u = dq.popleft()
            order.append(u)
            for v in adj[u]:
                if not seen[v]:
                    seen[v] = True
                    parent[v] = u
                    depth[v] = depth[u] + 1
                    dq.append(v)
        children: dict[int, list[int]] = {u: [] for u in order}
        for u in order[1:]:
            children[parent[u]].append(u)
        for u in reversed(order):              # post-order: leaves first
            ch = children[u]
            if ch:
                y[u] = float(np.mean([y[c] for c in ch]))
            else:
                y[u] = next_leaf
                next_leaf += spacing
            x[u] = depth[u] * spacing * 2.0
        next_leaf += spacing * 2.0              # gap between components
    return x, -y


def _fan_out(adj: list[list[int]], x: np.ndarray, y: np.ndarray, placed: np.ndarray, step: float) -> list[int]:
    """Place the neighbours of positioned buses around them (BFS); returns the buses placed."""
    done = []
    dq = deque(np.flatnonzero(placed).tolist())
    while dq:
        u = dq.popleft()
        free = [v for v in dict.fromkeys(adj[u]) if not placed[v]]
        for k, v in enumerate(free):
            ang = 2.0 * np.pi * (k + 0.5) / max(len(free), 1) + 0.3
            x[v], y[v] = x[u] + step * np.cos(ang), y[u] + step * np.sin(ang)
            placed[v] = True
            done.append(v)
            dq.append(v)
    return done


def _islands(x: np.ndarray, y: np.ndarray, placed: np.ndarray, step: float) -> np.ndarray:
    """Put the remaining buses in a grid beside the positioned ones; returns them."""
    rest = np.flatnonzero(~placed)
    if len(rest):
        x0, y0 = (x[placed].max() + 10 * step, y[placed].max()) if placed.any() else (0.0, 0.0)
        cols = max(int(np.sqrt(len(rest))), 1)
        for k, v in enumerate(rest):
            x[v], y[v] = x0 + (k % cols) * step, y0 - (k // cols) * step
    return rest


def _typical_step(m: CircuitModel, x: np.ndarray, y: np.ndarray, known: np.ndarray) -> float:
    """Half the typical edge length among positioned buses."""
    a, b = m.branch_b1, m.branch_b2
    ok = known[a] & known[b] & (a != b) if len(a) else np.zeros(0, bool)
    if not ok.any():
        return 1.0
    return float(np.median(np.hypot(x[a[ok]] - x[b[ok]], y[a[ok]] - y[b[ok]]))) * 0.5 or 1.0


def same_topology(a: CircuitModel, b: CircuitModel) -> bool:
    return a is b or (a.bus_names == b.bus_names and a.elem_buses == b.elem_buses)


def displayed(m: CircuitModel, layout: dict[str, tuple[float, float]]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Bus positions as drawn: the stored ones over the computed ones."""
    x, y, kind = display_positions(m)
    for key, pos in layout.items():
        j = m.bus_index.get(key)
        if j is not None:
            x[j], y[j], kind[j] = pos[0], pos[1], STORED
    return x, y, kind


def pinned_positions(before: CircuitModel, after: CircuitModel, layout: dict[str, tuple[float, float]],
                     layout_before: dict[str, tuple[float, float]], unit: float,
                     renamed: dict[str, str] | None = None) -> dict[str, tuple[float, float]]:
    """Positions to add to ``layout`` so that a topology change moves nothing.

    A bus or element that exists in both revisions and would move keeps the
    position it was displayed at; new buses are placed next to their neighbours.
    Buses with engine coordinates are left to the engine, and elements that were
    reconnected are left to the automatic placement.  ``renamed``: bus or "class.name"
    -> its new one, in small letters; it stays where it was, although a file of
    coordinates knows it by the old name."""
    from .elements import place

    renamed = renamed or {}
    was = {new: old for old, new in renamed.items()}
    bx, by, _ = displayed(before, layout_before)
    ax, ay, kind = displayed(after, layout)
    eps = 1e-9 * max(unit, 1e-9)
    pins: dict[str, tuple[float, float]] = {}
    known = np.ones(after.n_buses, dtype=bool)
    for j, b in enumerate(after.bus_names):
        b = b.lower()
        if kind[j] == STORED or kind[j] == COORD and b not in was:
            continue
        old = before.bus_index.get(was.get(b, b))
        if old is None:
            known[j] = False
        elif abs(ax[j] - bx[old]) > eps or abs(ay[j] - by[old]) > eps:
            ax[j], ay[j] = bx[old], by[old]
            pins[b] = (float(ax[j]), float(ay[j]))
    new = np.flatnonzero(~known)
    if len(new):
        step = _typical_step(after, ax, ay, known)
        _fan_out(_adjacency(after), ax, ay, known, step)
        _islands(ax, ay, known, step)
        for j in new.tolist():
            pins[after.bus_names[j].lower()] = (float(ax[j]), float(ay[j]))

    p, q = place(before, bx, by, unit, layout_before), place(after, ax, ay, unit, layout)
    for i in np.flatnonzero(~np.isnan(q.x) & ~q.stored & ~q.fixed & (after.elem_role != ATTACHED)).tolist():
        key = after.elem_names[i].lower()
        old = before.elem_index.get(was.get(key, key))
        if old is None or np.isnan(p.x[old]) or abs(p.x[old] - q.x[i]) <= eps and abs(p.y[old] - q.y[i]) <= eps:
            continue
        ends = [before.bus_names[j].lower() for j in before.elem_ends[old]]
        if [renamed.get(b, b) for b in ends] == [after.bus_names[j].lower() for j in after.elem_ends[i]]:
            pins[key] = (float(p.x[old]), float(p.y[old]))
    return pins


def display_positions(m: CircuitModel) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    n = m.n_buses
    kind = np.full(n, AUTO, dtype=np.int8)
    if n == 0:
        return np.zeros(0), np.zeros(0), kind
    defined = m.bus_defined.astype(bool)
    adj = _adjacency(m)
    if not defined.any():
        x, y = tree_layout(m, adj)
        return x, y, kind
    x, y = m.bus_x.astype(float).copy(), m.bus_y.astype(float).copy()
    kind[defined] = COORD
    step = _typical_step(m, x, y, defined)
    placed = defined.copy()
    kind[_fan_out(adj, x, y, placed, step)] = DERIVED
    _islands(x, y, placed, step)               # buses with no coordinates in reach keep AUTO
    return x, y, kind
