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
    for i, b in enumerate(buses):
        d.S("Circuit", 4, b)                           # SetActiveBus
        bx[i], by[i], kv[i] = d.F("Bus", 1), d.F("Bus", 3), d.F("Bus", 0)
        defined[i] = d.I("Bus", 2)
    # nodes of every bus from one call (AllNodeNames: "bus.node", in bus order)
    per_bus: dict[str, list[int]] = {}
    for name in d.V("Circuit", 10):
        bus, _, node = name.rpartition(".")
        per_bus.setdefault(bus.lower(), []).append(int(node) if node.isdigit() else 0)
    nodes = [tuple(per_bus.get(b.lower(), ())) for b in buses]
    elements, switches, targets, conns = [], [], [], {}
    props: dict[str, tuple] = {}                       # class -> what to read from its objects
    for i, full in enumerate(d.V("Circuit", 6)):       # AllElementNames
        d.S("Circuit", 3, full)
        cls = full.partition(".")[0].lower()
        if cls not in props:
            props[cls] = _props_to_read(d, cls)
        switch, attached, windings = props[cls]
        if windings:
            conns[i] = tuple(_items(d.prop(2, windings)))
        if switch and d.prop(2, switch)[:1].lower() in ("y", "t"):
            switches.append(i)
        for index, ref in attached:
            target = _first_item(d.prop(2, index))
            if target:
                targets.append((i, target if "." in target or not ref else f"{ref}.{target}"))
                break
        nterm = d.I("CktElement", 0)
        enabled = d.I("CktElement", 12)
        open_terms = tuple(t for t in range(1, nterm + 1) if d.I("CktElement", 5, t)) if enabled else ()
        elements.append((full, tuple(d.V("CktElement", 0)), d.I("CktElement", 2), enabled, open_terms))
    return {"bus_names": buses, "bus_x": bx, "bus_y": by, "bus_defined": defined, "bus_kvbase": kv,
            "bus_nodes": nodes, "elements": elements, "switches": switches, "targets": targets, "conns": conns}


# Properties that name the element a control or meter acts on, best first, and
# the class an unqualified name belongs to.
_TARGET_PROPS = (("transformer", "Transformer"), ("capacitor", "Capacitor"), ("switchedobj", ""),
                 ("monitoredobj", ""), ("element", ""), ("derlist", ""), ("elementlist", ""),
                 ("pvsystemlist", "PVSystem"), ("upfclist", "UPFC"))


def _props_to_read(d: DirectDLL, cls: str) -> tuple[str, tuple, str]:
    """For the class of the active object: (index of ``switch``, ((index, class), ...) of
    the target properties, index of the wye or delta that the diagram shows).  Only classes
    without buses of their own have a target."""
    names = {p.lower(): str(k) for k, p in enumerate(d.V("DSSElement", 0), 1)}
    if "bus1" in names or "buses" in names:
        return names.get("switch", ""), (), names.get("conn" if cls in ("capacitor", "reactor") else "conns", "")
    return "", tuple((names[p], ref) for p, ref in _TARGET_PROPS if p in names), ""


def _first_item(value: str) -> str:
    items = value.strip("[](){}\"' ").replace(",", " ").split()
    return items[0].strip("\"'") if items else ""


# Reading a value whose text passes ~264,000 characters kills the engine (11.0.0.1), e.g.
# the "mult" of a year of quarter hours.  Above this many points (14 characters each) the
# lists are read as vectors, where the engine offers that, or not at all.
LONG_LIST = 18_000
TOO_LONG = "<too long for OpenDSS to show>"
_VECTORS = {                                 # class: (family, {property: mode of its V interface})
    "loadshape": ("LoadShapes", {"mult": 1, "pmult": 1, "qmult": 3, "hour": 5}),
    "xycurve": ("XYCurves", {"xarray": 0, "yarray": 2}),
}
_LISTS = {"mult", "pmult", "qmult", "hour", "price", "temp", "year", "points", "xarray", "yarray", "c_array", "t_array"}


def long_lists(dll: DirectDLL, cls: str, name: str, names: list[str]) -> dict[int, str]:
    """1-based index -> text of the lists of the active object that must not be read as text."""
    low = [n.lower() for n in names]
    if "npts" not in low:
        return {}
    try:
        n = int(float(dll.prop(2, str(low.index("npts") + 1))))
    except ValueError:
        return {}
    if n <= LONG_LIST:
        return {}
    family, modes = _VECTORS.get(cls.lower(), ("", {}))
    out = {}
    if family:
        dll.S(family, 1, name)                         # make it the active one of its interface
    for k, p in enumerate(low, 1):
        if p in modes:
            v = dll.V(family, modes[p])
            # an unset list comes back as a single zero
            out[k] = "[ " + " ".join(map("%.10g".__mod__, v.tolist())) + "]" if len(v) == n else ""
        elif p in _LISTS:
            out[k] = TOO_LONG
    dll.S("Circuit", 5, cls)
    dll.S("ActiveClass", 1, name)                      # the active object, as before
    return out


def object_properties(dll: DirectDLL, cls: str, name: str, per_winding: tuple[str, ...] = ()) -> dict | None:
    """Every property of an object.  ``per_winding`` (lower case): also the value of these for
    each winding, moving the ``wdg`` selector over them and back (Model engine only)."""
    d = dll
    d.S("Circuit", 5, cls)                             # SetActiveClass
    d.S("ActiveClass", 1, name)                        # make <name> the active object
    if d.S("DSSElement", 0).lower() != f"{cls}.{name}".lower():
        return None
    names = d.V("DSSElement", 0)
    values = []
    long = long_lists(d, cls, name, names)
    for k in range(1, len(names) + 1):
        try:
            values.append(long[k] if k in long else d.prop(2, str(k)))
        except OSError:
            values.append("<read-fault>")
    out = {"names": names, "values": values}
    low = [n.lower() for n in names]
    if per_winding and "wdg" in low and "windings" in low:
        at = {p: low.index(p) + 1 for p in per_winding if p in low}
        got: dict[str, list[str]] = {p: [] for p in at}
        try:
            count = int(float(values[low.index("windings")]))
        except ValueError:
            count = 0
        for w in [*range(1, count + 1), values[low.index("wdg")]]:
            d.command(f'Edit "{cls}.{name}" wdg={w}')
            if isinstance(w, int):
                for p, k in at.items():
                    got[p].append(d.prop(2, str(k)))
        out["windings"] = got
    return out


def to_ground(bus: str, phases: int, conn: str) -> bool:
    """The kV of a terminal is measured from phase to ground (else between phases): the
    convention of OpenDSS for one phase, unless it is in delta or on two phase nodes."""
    nodes = bus.split(".")[1:3]
    return phases == 1 and conn[:1].lower() not in ("d", "l") and not (len(nodes) == 2 and set(nodes) <= {"1", "2", "3"})


def voltage_levels(dll: DirectDLL) -> list[tuple[str, float]]:
    """The voltage levels of the sources and transformers, highest first: (element that has it,
    line-to-line kV).  A level within 1% of another is the same one."""
    d, found = dll, []
    for cls in ("vsource", "transformer", "autotrans"):
        d.S("Circuit", 5, cls)                         # SetActiveClass
        at: dict[str, str] = {}
        for name in d.V("ActiveClass", 0):
            d.S("ActiveClass", 1, name)
            if not d.S("DSSElement", 0).lower().startswith(cls + "."):
                continue                               # a class without objects says "NONE"
            at = at or {p.lower(): str(k) for k, p in enumerate(d.V("DSSElement", 0), 1)}
            phases = int(float(d.prop(2, at["phases"]) or 3))
            if cls == "vsource":
                rows = [(d.prop(2, at["bus1"]), "", d.prop(2, at["basekv"]))]
            else:
                rows = zip(*(_items(d.prop(2, at[p])) for p in ("buses", "conns", "kvs")))
            for bus, conn, kv in rows:
                one = to_ground(bus, phases, conn)
                try:
                    v = float(kv) * (3 ** 0.5 if one else 1.0)
                except ValueError:
                    continue
                if v > 0:
                    # a value that was written before one that was worked out
                    found.append((one, len(found), f"{cls.capitalize() if cls != 'autotrans' else 'AutoTrans'}.{name}",
                                  float("%.4g" % v) if one else v))
    levels: list[tuple[str, float]] = []
    for _one, _k, who, v in sorted(found):
        if not any(abs(v - w) <= 0.01 * w for _who, w in levels):
            levels.append((who, v))
    return sorted(levels, key=lambda x: -x[1])


def _items(value: str) -> list[str]:
    return value.strip("[](){}\"' ").replace(",", " ").split()


def bus_kv(dll: DirectDLL, specs: list[tuple[str, int, str]]) -> list[float]:
    """For terminals (bus.nodes, phases, connection): the kV an element there is rated for, from
    the base of the bus (0: it has none).  Only a change of convention, no calculation."""
    out = []
    for spec, phases, conn in specs:
        name = spec.split(".", 1)[0]
        dll.S("Circuit", 4, name)                      # SetActiveBus
        base = dll.F("Bus", 0) if dll.S("Bus", 0).lower() == name.lower() else 0.0
        out.append(base if to_ground(spec, phases, conn) else base * 3 ** 0.5)
    return out


def solution_results(dll: DirectDLL, pd_prefixes: tuple[str, ...]) -> dict:
    """Bus node voltages (pu) and, for PD elements, terminal-1 power and loading."""
    d = dll
    out = {
        "converged": bool(d.I("Solution", 38)),
        "iterations": d.I("Solution", 7),
        "mode": d.S("Solution", 0),
        "number": d.I("Solution", 10),
        "node_names": d.V("Circuit", 10),              # AllNodeNames ("bus.node")
        "node_vpu": d.V("Circuit", 9),                 # AllBusVmagPu, same order
        "total_power": d.V("Circuit", 3),              # kW, kvar
        "losses": d.V("Circuit", 0),                   # W, var
        "limits": {"norm_min": d.F("Settings", 1), "norm_max": d.F("Settings", 3),
                   "emerg_min": d.F("Settings", 5), "emerg_max": d.F("Settings", 7)},
    }
    # Where a bus has no base, OpenDSS gives volts in the place of pu
    out["no_base"] = [b for b in d.V("Circuit", 7) if not (d.S("Circuit", 4, b), d.F("Bus", 0))[1] > 0]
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


def powers(dll: DirectDLL, prefixes: tuple[str, ...]) -> dict[str, float]:
    """kW of the elements of some classes ("Load.", "Generator."...): what a load takes, what
    any other one gives."""
    d = dll
    low = tuple(p.lower() for p in prefixes)
    out = {}
    for full in d.V("Circuit", 6):
        if not full.lower().startswith(low):
            continue
        d.S("Circuit", 3, full)
        if not d.I("CktElement", 12):
            continue
        pw = d.V("CktElement", 4)
        if len(pw):
            kw = float(np.sum(pw[0:2 * d.I("CktElement", 1):2]))
            out[full] = kw if full[:5].lower() == "load." else -kw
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


# ------------------------------------------------------------------ M7 studies
def class_values(dll: DirectDLL, cls: str, props: tuple[str, ...], names: tuple[str, ...] | None = None) -> dict[str, list[str]]:
    """These properties of every object of a class, or only of the ones with these names: {name: [value, ...]}."""
    d, at, out = dll, [], {}
    d.S("Circuit", 5, cls)                             # SetActiveClass
    for name in d.V("ActiveClass", 0) if names is None else names:
        d.S("ActiveClass", 1, name)
        if d.S("DSSElement", 0).lower() != f"{cls}.{name}".lower():
            continue                                   # a class without objects says "NONE"
        if not at:
            own = [p.lower() for p in d.V("DSSElement", 0)]
            at = [str(own.index(p.lower()) + 1) for p in props]
        out[name] = [d.prop(2, k) for k in at]
    return out


def line_geometry(dll: DirectDLL, name: str) -> dict | None:
    """The phases of a LineGeometry, ``reduce``, and the wire, x, h and units of each conductor, moving the
    ``cond`` selector over them and back (Model engine only)."""
    d = dll
    d.S("Circuit", 5, "LineGeometry")
    d.S("ActiveClass", 1, name)
    if d.S("DSSElement", 0).lower() != f"linegeometry.{name}".lower():
        return None
    at = {p.lower(): str(k) for k, p in enumerate(d.V("DSSElement", 0), 1)}
    was, rows = d.prop(2, at["cond"]), []
    for k in range(1, int(float(d.prop(2, at["nconds"]))) + 1):
        d.command(f'Edit "LineGeometry.{name}" cond={k}')
        rows.append([d.prop(2, at[p]) for p in ("wire", "x", "h", "units")])
    d.command(f'Edit "LineGeometry.{name}" cond={was}')
    return {"nphases": d.prop(2, at["nphases"]), "reduce": d.prop(2, at["reduce"]), "conductors": rows}


def element_results(dll: DirectDLL, prefixes: tuple[str, ...]) -> dict:
    """Per PD element: terminal-1 P/Q (kW, kvar), losses (kW, kvar), max |I| (A),
    NormAmps, sequence currents |I0|,|I1|,|I2| at terminal 1 (engine values)."""
    d = dll
    low = tuple(p.lower() for p in prefixes)
    names, rows = [], []
    for full in d.V("Circuit", 6):
        if not full.lower().startswith(low):
            continue
        d.S("Circuit", 3, full)
        if not d.I("CktElement", 12):
            continue
        ncond = d.I("CktElement", 1)
        nph = d.I("CktElement", 2)
        pw = d.V("CktElement", 4)
        ls = d.V("CktElement", 5)                       # losses W, var
        cm = d.V("CktElement", 18)
        sq = d.V("CktElement", 8)                       # seq currents |I0| |I1| |I2| per terminal
        names.append(full)
        rows.append((float(np.sum(pw[0:2 * ncond:2])) if len(pw) else 0.0,
                     float(np.sum(pw[1:2 * ncond:2])) if len(pw) else 0.0,
                     float(ls[0]) / 1000.0 if len(ls) else 0.0, float(ls[1]) / 1000.0 if len(ls) > 1 else 0.0,
                     float(np.max(cm[0:2 * nph:2])) if len(cm) and nph else 0.0, d.F("CktElement", 0),
                     *(float(x) for x in (list(sq[:3]) + [np.nan] * 3)[:3])))
    arr = np.array(rows, dtype=float).reshape(-1, 9)
    return {"names": names, "p1": arr[:, 0], "q1": arr[:, 1], "loss_kw": arr[:, 2], "loss_kvar": arr[:, 3],
            "imax": arr[:, 4], "normamps": arr[:, 5], "i0": arr[:, 6], "i1": arr[:, 7], "i2": arr[:, 8]}


def element_values(dll: DirectDLL, pd_prefixes: tuple[str, ...], prefixes: tuple[str, ...]) -> dict:
    """The voltage and the current of every conductor of the elements that are on, with their limits, losses,
    taps, steps and state variables, and the voltages of the buses: ``results.quantities`` makes the tables of
    them.  ``pd_prefixes`` ("Line."...): classes with limits and losses; ``prefixes``: the others."""
    d = dll
    delivery = {p.rstrip(".").lower() for p in pd_prefixes}
    wanted = delivery | {p.rstrip(".").lower() for p in prefixes}
    names, buses, shape, nodes, v, i, amps, losses = [], [], [], [], [], [], [], []
    taps, steps, variables = {}, {}, {}
    none, lost = (0.0, 0.0), complex(np.nan, np.nan)
    at: dict[str, dict[str, str]] = {}                 # class -> property (small letters) -> its number
    for full in d.V("Circuit", 6):
        cls, _, name = full.partition(".")
        cls = cls.lower()
        if cls not in wanted:
            continue
        d.S("Circuit", 3, full)
        if not d.I("CktElement", 12):                  # it is off: reading it would break the engine
            continue
        row = len(names)
        names.append(full)
        buses.append(tuple(b.partition(".")[0] for b in d.V("CktElement", 0)))
        shape.append((d.I("CktElement", 0), d.I("CktElement", 1), d.I("CktElement", 2)))
        nodes.append(d.V("CktElement", 17))
        v.append(d.V("CktElement", 2))
        i.append(d.V("CktElement", 3))
        on = cls in delivery
        amps.append((d.F("CktElement", 0), d.F("CktElement", 2)) if on else none)       # (1 and 3 would write them)
        losses.append(complex(*d.V("CktElement", 5)) if on else lost)
        if cls in ("autotrans", "capacitor") and cls not in at:
            at[cls] = {p.lower(): str(k) for k, p in enumerate(d.V("DSSElement", 0), 1)}
        if cls == "transformer":
            taps[row] = _taps(d, name)
        elif cls == "autotrans":
            taps[row] = _autotrans_taps(d, at[cls])
        elif cls == "capacitor":
            steps[row] = np.array(_items(d.prop(2, at[cls]["states"])), float)
        elif not on and has_variables(d, cls):
            variables[row] = (tuple(d.V("CktElement", 15)), d.V("CktElement", 16))
    empty = np.empty(0)
    return {
        "names": names, "buses": buses, "shape": np.array(shape, int).reshape(-1, 3),
        "nodes": np.concatenate(nodes or [empty]).astype(int), "v": np.concatenate(v or [empty]).view(complex),
        "i": np.concatenate(i or [empty]).view(complex), "amps": np.array(amps).reshape(-1, 2), "losses": np.array(losses, complex),
        "taps": taps, "steps": steps, "variables": variables,
        "times": 3.0 if d.I("Settings", 4) == 2 else 1.0,       # by its positive sequence: OpenDSS gives the power of three
        "node_names": d.V("Circuit", 10), "node_v": d.V("Circuit", 4).view(complex),
        "bases": {b: (d.S("Circuit", 4, b), d.F("Bus", 0))[1] for b in d.V("Circuit", 7)},
    }


def has_variables(d: DirectDLL, cls: str) -> bool:
    """Has the active element, of this class (small letters), state variables?"""
    if cls == "load":                                  # (not one of them, and there are many)
        return False
    what = d.V("CktElement", 15)
    return bool(what) and what[0].lower() != "none"


def _taps(d: DirectDLL, name: str) -> np.ndarray:
    """(tap, lowest, highest, number of steps) of each winding.  The active winding stays the one it was."""
    d.S("Transformers", 3, name)
    was, out = d.I("Transformers", 2), []
    for w in range(1, d.I("Transformers", 0) + 1):
        d.I("Transformers", 3, w)
        out.append((d.F("Transformers", 2), d.F("Transformers", 4), d.F("Transformers", 6), d.I("Transformers", 4)))
    d.I("Transformers", 3, was)
    return np.array(out, float)


def _autotrans_taps(d: DirectDLL, at: dict[str, str]) -> np.ndarray:
    """The limits are those of the active winding: there is no way to read the others without editing it."""
    taps = [float(x) for x in _items(d.prop(2, at["taps"]))]
    out = np.full((len(taps), 4), np.nan)
    out[:, 0] = taps
    out[int(d.prop(2, at["wdg"])) - 1, 1:] = [float(d.prop(2, at[p])) for p in ("mintap", "maxtap", "numtaps")]
    return out


def bus_sequence(dll: DirectDLL) -> dict:
    """|V0|, |V1|, |V2| per bus (engine SeqVoltages; NaN for buses with < 3 phases)."""
    d = dll
    names = d.V("Circuit", 7)
    out = np.full((len(names), 3), np.nan)
    for i, b in enumerate(names):
        d.S("Circuit", 4, b)
        if d.I("Bus", 0) >= 3:
            sv = d.V("Bus", 1)
            if len(sv) >= 3:
                out[i] = sv[:3]
    return {"names": names, "v0": out[:, 0], "v1": out[:, 1], "v2": out[:, 2]}


def fault_currents(dll: DirectDLL) -> dict:
    """Short-circuit current magnitudes per bus node (after a faultstudy solve)."""
    d = dll
    names, isc = [], []
    for b in d.V("Circuit", 7):
        d.S("Circuit", 4, b)
        c = d.V("Bus", 4)                               # complex pairs
        mags = np.hypot(c[0::2], c[1::2]) if len(c) else np.empty(0)
        names.append(b)
        isc.append([float(x) for x in mags])
    return {"names": names, "isc": isc}


def meters(dll: DirectDLL) -> dict:
    d = dll
    out = {"register_names": [], "meters": {}}
    if not d.I("Meters", 14):                           # Count
        return out
    i = d.I("Meters", 0)                                # First
    while i:
        name = d.S("Meters", 0)
        if not out["register_names"]:
            out["register_names"] = d.V("Meters", 1)
        out["meters"][name] = d.V("Meters", 2)
        i = d.I("Meters", 1)
    return out


def monitors(dll: DirectDLL) -> dict:
    """Every monitor: header, hours and channel arrays."""
    d = dll
    out = {}
    if not d.I("Monitors", 12):                         # Count
        return out
    d.I("Monitors", 11)                                 # save all: the mode Time leaves it for whoever reads them
    i = d.I("Monitors", 0)
    while i:
        name = d.S("Monitors", 1)
        n = d.I("Monitors", 17)                         # NumChannels
        header = d.V("Monitors", 2)
        hours = d.V("Monitors", 3)
        chans = [d.V("Monitors", 5, int_args=[k]) for k in range(1, n + 1)]
        out[name] = {"header": header, "hours": hours, "channels": chans,
                     "element": d.S("Monitors", 3), "samples": d.I("Monitors", 9)}
        i = d.I("Monitors", 1)
    return out


def profile(dll: DirectDLL) -> dict:
    """Voltage profile per phase: node distances from the meter and pu voltages."""
    d = dll
    out = {}
    for ph in (1, 2, 3):
        dist = d.V("Circuit", 16, int_args=[ph])        # AllNodeDistancesByPhase
        vpu = d.V("Circuit", 15, int_args=[ph])         # AllNodeVmagPUByPhase
        names = d.V("Circuit", 17, int_args=[ph])       # AllNodeNamesByPhase
        out[ph] = {"dist": dist, "vpu": vpu, "names": names}
    return out
