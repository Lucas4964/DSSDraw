"""Map engine results onto the diagram.

Only re-arrangement of engine outputs and comparison with the engine's own
limits (NormVminpu/NormVmaxpu/EmergVminpu/EmergVmaxpu), following the
semantics of the official circuit plot (DSSPlot: minimum pu over phases 1-3,
branch coloured by its bus-2 voltage).  No electrical calculation.
"""

from __future__ import annotations

from collections import defaultdict

import numpy as np

from ..model.circuit import CircuitModel

UNKNOWN, NORMAL, LOW, LOW_EMERG, HIGH, HIGH_EMERG = -1, 0, 1, 2, 3, 4
LOAD_OK, LOAD_WARN, LOAD_OVER = 0, 1, 2


def bus_vpu(model: CircuitModel, node_names: list[str], node_vpu: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per-bus (min, max) pu voltage over phase nodes 1..3 (NaN when unknown)."""
    per_bus: dict[int, list[float]] = defaultdict(list)
    for name, v in zip(node_names, node_vpu.tolist()):
        bus, _, node = name.rpartition(".")
        if node in ("1", "2", "3"):
            j = model.bus_index.get(bus.lower())
            if j is not None:
                per_bus[j].append(v)
    vmin = np.full(model.n_buses, np.nan)
    vmax = np.full(model.n_buses, np.nan)
    for j, vals in per_bus.items():
        vmin[j], vmax[j] = min(vals), max(vals)
    return vmin, vmax


def voltage_band(vmin: np.ndarray, vmax: np.ndarray, limits: dict[str, float]) -> np.ndarray:
    out = np.full(vmin.shape, UNKNOWN, dtype=np.int8)
    ok = ~np.isnan(vmin)
    out[ok] = NORMAL
    out[ok & (vmin < limits["norm_min"])] = LOW
    out[ok & (vmin < limits["emerg_min"])] = LOW_EMERG
    out[ok & (vmax > limits["norm_max"])] = HIGH
    out[ok & (vmax > limits["emerg_max"])] = HIGH_EMERG
    return out


def branch_from_bus2(model: CircuitModel, per_bus: np.ndarray) -> np.ndarray:
    if len(model.branch_b2) == 0:
        return np.empty(0, dtype=per_bus.dtype)
    return per_bus[model.branch_b2]


def loading_band(pct: np.ndarray) -> np.ndarray:
    out = np.full(pct.shape, UNKNOWN, dtype=np.int8)
    ok = ~np.isnan(pct)
    out[ok] = LOAD_OK
    out[ok & (pct > 80.0)] = LOAD_WARN
    out[ok & (pct > 100.0)] = LOAD_OVER
    return out


def per_branch(model: CircuitModel, names: list[str], values: np.ndarray) -> np.ndarray:
    """Spread per-element values (e.g. loading) onto branch segments."""
    by_elem = np.full(len(model.elem_names), np.nan)
    for n, v in zip(names, values.tolist()):
        i = model.elem_index.get(n.lower())
        if i is not None:
            by_elem[i] = v
    return by_elem[model.branch_elem] if len(model.branch_elem) else np.empty(0)
