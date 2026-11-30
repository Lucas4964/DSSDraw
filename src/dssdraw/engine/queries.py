"""Batched engine-side queries (run in a worker; one RPC returns a whole table).

Everything returned here is read from the engine.  The only processing is
re-arranging engine arrays (e.g. node voltages grouped by bus); nothing is
computed electrically.
"""

from __future__ import annotations

import numpy as np

from .ddll import DirectDLL


def topology(dll: DirectDLL) -> dict:
    d = dll
    if d.I("DSS", 0) == 0:
        return {"bus_names": [], "elements": []}
    buses = d.V("Circuit", 7)                          # AllBusNames
    n = len(buses)
    bx, by, kv = np.zeros(n), np.zeros(n), np.zeros(n)
    defined = np.zeros(n, dtype=np.int8)
    nodes: list[tuple[int, ...]] = []
    for i, b in enumerate(buses):
        d.S("Circuit", 4, b)                           # SetActiveBus
        bx[i], by[i], kv[i] = d.F("Bus", 1), d.F("Bus", 3), d.F("Bus", 0)
        defined[i] = d.I("Bus", 2)
        nodes.append(tuple(int(x) for x in d.V("Bus", 2)))
    elements = []
    for full in d.V("Circuit", 6):                     # AllElementNames
        d.S("Circuit", 3, full)
        nterm = d.I("CktElement", 0)
        enabled = d.I("CktElement", 12)
        open_terms = tuple(t for t in range(1, nterm + 1) if d.I("CktElement", 5, t)) if enabled else ()
        elements.append((full, tuple(d.V("CktElement", 0)), d.I("CktElement", 2), enabled, open_terms))
    return {"bus_names": buses, "bus_x": bx, "bus_y": by, "bus_defined": defined, "bus_kvbase": kv,
            "bus_nodes": nodes, "elements": elements}


def object_properties(dll: DirectDLL, cls: str, name: str) -> dict | None:
    d = dll
    d.S("Circuit", 5, cls)                             # SetActiveClass
    d.S("ActiveClass", 1, name)                        # make <name> the active object
    if d.S("DSSElement", 0).lower() != f"{cls}.{name}".lower():
        return None
    names = d.V("DSSElement", 0)
    values = []
    for k in range(1, len(names) + 1):
        try:
            values.append(d.prop(2, str(k)))
        except OSError:
            values.append("<read-fault>")
    return {"names": names, "values": values}


def solution_results(dll: DirectDLL, pd_prefixes: tuple[str, ...]) -> dict:
    """Bus node voltages (pu) and, for PD elements, terminal-1 power and loading."""
    d = dll
    out = {
        "converged": bool(d.I("Solution", 38)),
        "iterations": d.I("Solution", 7),
        "mode": d.S("Solution", 0),
        "node_names": d.V("Circuit", 10),              # AllNodeNames ("bus.node")
        "node_vpu": d.V("Circuit", 9),                 # AllBusVmagPu, same order
        "total_power": d.V("Circuit", 3),              # kW, kvar
        "losses": d.V("Circuit", 0),                   # W, var
        "limits": {"norm_min": d.F("Settings", 1), "norm_max": d.F("Settings", 3),
                   "emerg_min": d.F("Settings", 5), "emerg_max": d.F("Settings", 7)},
    }
    names, p1, q1, loading = [], [], [], []
    low = tuple(p.lower() for p in pd_prefixes)
    for full in d.V("Circuit", 6):
        if not full.lower().startswith(low):
            continue
        d.S("Circuit", 3, full)
        if not d.I("CktElement", 12):
            continue
        ncond = d.I("CktElement", 1)
        pw = d.V("CktElement", 4)                      # [P, Q] per conductor per terminal (kW, kvar)
        cm = d.V("CktElement", 18)                     # [|I|, angle] per conductor per terminal
        nphases = d.I("CktElement", 2)
        norm = d.F("CktElement", 0)
        names.append(full)
        p1.append(float(np.sum(pw[0:2 * ncond:2])) if len(pw) else 0.0)
        q1.append(float(np.sum(pw[1:2 * ncond:2])) if len(pw) else 0.0)
        imax = float(np.max(cm[0:2 * nphases:2])) if len(cm) and nphases else 0.0
        loading.append(100.0 * imax / norm if norm > 0 else np.nan)
    out.update(pd_names=names, pd_p1=np.array(p1), pd_q1=np.array(q1), pd_loading=np.array(loading))
    return out


def class_names(dll: DirectDLL) -> dict[str, list[str]]:
    """{class: [object names]} for every class with objects."""
    out = {}
    if dll.I("DSS", 0) == 0:
        return out
    for cls in dll.classes():
        if cls.lower() == "solution":
            continue
        dll.S("Circuit", 5, cls)
        if dll.I("ActiveClass", 2):                    # NumElements
            out[cls] = dll.V("ActiveClass", 0)
    return out
