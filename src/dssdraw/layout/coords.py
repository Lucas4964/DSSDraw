"""Display positions for buses.

* Buses with engine coordinates (BusCoords/LatLongCoords/GISCoords) keep them
  (``COORD``).
* Buses without coordinates but connected to positioned buses get a *derived*
  position next to their neighbour (``DERIVED``): fanned out by BFS.
* If no bus has coordinates, a schematic tree layout is computed from the
  source bus (``AUTO``).

Derived/auto positions are presentation only: they are never written to the
.dss files (the schematic layout lives in the project sidecar).
"""

from __future__ import annotations

from collections import deque

import numpy as np

from ..model.circuit import CircuitModel

COORD, DERIVED, AUTO = 0, 1, 2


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
    # typical edge length among positioned buses, for offsets
    lens = [np.hypot(x[a] - x[b], y[a] - y[b]) for a, b in zip(m.branch_b1, m.branch_b2)
            if defined[a] and defined[b] and a != b]
    step = float(np.median(lens)) * 0.5 if lens else 1.0
    step = step or 1.0
    placed = defined.copy()
    dq = deque(np.flatnonzero(defined).tolist())
    while dq:
        u = dq.popleft()
        free = [v for v in adj[u] if not placed[v]]
        for k, v in enumerate(free):
            ang = 2.0 * np.pi * (k + 0.5) / max(len(free), 1) + 0.3
            x[v], y[v] = x[u] + step * np.cos(ang), y[u] + step * np.sin(ang)
            placed[v] = True
            kind[v] = DERIVED
            dq.append(v)
    if not placed.all():                       # islands without any coordinates
        rest = np.flatnonzero(~placed)
        x0, y0 = x[placed].max() + 10 * step, y[placed].max()
        cols = max(int(np.sqrt(len(rest))), 1)
        for k, v in enumerate(rest):
            x[v], y[v] = x0 + (k % cols) * step, y0 - (k // cols) * step
            kind[v] = AUTO
    return x, y, kind
