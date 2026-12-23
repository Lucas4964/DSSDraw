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


def bus_vpu(model: CircuitModel, node_names: list[str], node_vpu: np.ndarray,
            no_base: list[str] = ()) -> tuple[np.ndarray, np.ndarray]:
    """Per-bus (min, max) pu voltage over phase nodes 1..3 (NaN when unknown).
    ``no_base``: buses without a voltage base, whose values are in volts."""
    per_bus: dict[int, list[float]] = defaultdict(list)
    unknown = {b.lower() for b in no_base}
    for name, v in zip(node_names, node_vpu.tolist()):
        bus, _, node = name.rpartition(".")
        if node in ("1", "2", "3") and bus.lower() not in unknown:
            j = model.bus_index.get(bus.lower())
            if j is not None:
                per_bus[j].append(v)
    vmin = np.full(model.n_buses, np.nan)
    vmax = np.full(model.n_buses, np.nan)
    for j, vals in per_bus.items():
        vmin[j], vmax[j] = min(vals), max(vals)
    return vmin, vmax


def node_voltages(model: CircuitModel, j: int, res: dict) -> dict[int, tuple[float, float]]:
    """node -> (pu, kV to the ground) of a bus; the pu is NaN if it has no voltage base."""
    bus, base = model.bus_names[j].lower(), float(model.bus_kv[j]) / 3 ** 0.5
    in_volts = base <= 0 or bus in {b.lower() for b in res["no_base"]}
    out = {}
    for name, v in zip(res["node_names"], res["node_vpu"].tolist()):
        b, _, node = name.rpartition(".")
        if b.lower() == bus:
            out[int(node)] = (float("nan"), v / 1000.0) if in_volts else (v, v * base)
    return out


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


# ----------------------------------------------------------- M7 overlays
VUF_OK, VUF_WARN, VUF_HIGH = 0, 1, 2


def unbalance_band(v1: np.ndarray, v2: np.ndarray, warn: float = 2.0, high: float = 3.0) -> tuple[np.ndarray, np.ndarray]:
    """Derived metric VUF = |V2|/|V1| (%), from the engine's sequence voltages."""
    with np.errstate(divide="ignore", invalid="ignore"):
        vuf = 100.0 * v2 / v1
    band = np.full(vuf.shape, UNKNOWN, dtype=np.int8)
    ok = np.isfinite(vuf)
    band[ok] = VUF_OK
    band[ok & (vuf > warn)] = VUF_WARN
    band[ok & (vuf > high)] = VUF_HIGH
    return vuf, band


def per_bus(model: CircuitModel, names: list[str], values: np.ndarray) -> np.ndarray:
    out = np.full(model.n_buses, np.nan)
    for n, v in zip(names, values.tolist()):
        j = model.bus_index.get(n.lower())
        if j is not None:
            out[j] = v
    return out


def flow_widths(p_branch: np.ndarray, max_px: float = 7.0, min_px: float = 0.8) -> np.ndarray:
    """Line thickness proportional to |P| (as the official circuit plot)."""
    a = np.abs(np.nan_to_num(p_branch))
    top = a.max() if len(a) and a.max() > 0 else 1.0
    return min_px + (max_px - min_px) * a / top


def relative_band(values: np.ndarray, warn: float = 0.5, high: float = 0.8) -> np.ndarray:
    """Bands relative to the maximum (e.g. losses): <warn ok, <high warn, else high."""
    a = np.abs(values)
    top = np.nanmax(a) if len(a) and np.isfinite(a).any() and np.nanmax(a) > 0 else 1.0
    r = a / top
    out = np.full(a.shape, UNKNOWN, dtype=np.int8)
    ok = np.isfinite(r)
    out[ok] = LOAD_OK
    out[ok & (r >= warn)] = LOAD_WARN
    out[ok & (r >= high)] = LOAD_OVER
    return out
