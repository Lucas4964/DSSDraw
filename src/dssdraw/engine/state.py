"""Collect a complete, comparable snapshot of the engine state (runs in a worker).

Everything is read from the engine as the engine formats it: property values
exactly as ``DSSProperties`` returns them, bus coordinates, kV bases, terminal
bus names and node order, and every executive option value.

Some reads dereference structures the engine has not allocated yet (e.g.
NodeOrder before the bus list exists, or of a disabled element).  ctypes turns
the resulting access violation into ``OSError``; such reads are recorded as
:data:`FAULT` (and listed in ``StateDump.read_faults``) instead of aborting.
"""

from __future__ import annotations

from .ddll import DirectDLL
from .protocol import StateDump
from .queries import long_lists

FAULT = "<read-fault>"

# Hidden internal class, not user-editable.
_SKIP_CLASSES = {"solution"}

# Options whose value reflects the process environment or timing rather than
# the model.  Kept out of equivalence checks.
VOLATILE_OPTIONS = {"datapath", "editor", "processtime", "totaltime", "steptime",
                    # read-outs of the active PC element's terminal/injection
                    # currents; uninitialized memory when the circuit has not
                    # been solved (values follow the engine's heap history)
                    "iterminal", "injcurrent"}


def iter_class_objects(dll: DirectDLL, cls: str):
    """Yield object names of ``cls``; each yield leaves it as the active object."""
    dll.S("Circuit", 5, cls)                  # SetActiveClass
    i = dll.I("ActiveClass", 0)               # First
    while i:
        yield dll.S("ActiveClass", 0)         # Name of active element of active class
        i = dll.I("ActiveClass", 1)           # Next


def read_active_properties(dll: DirectDLL, faults: list[str] | None = None, where: str = "",
                           long: dict[int, str] | None = None) -> list[str]:
    """``long``: values that must not be read as text (see :func:`~.queries.long_lists`)."""
    n = dll.I("DSSElement", 0)
    out = []
    for k in range(1, n + 1):
        try:
            out.append(long[k] if long and k in long else dll.prop(2, str(k)))
        except OSError:
            out.append(FAULT)
            if faults is not None:
                faults.append(f"{where}#{k}")
    return out


def _safe(fn, faults: list[str], where: str, default=FAULT):
    try:
        return fn()
    except OSError:
        faults.append(where)
        return default


def collect_state(dll: DirectDLL, *, include_options: bool = True) -> StateDump:
    faults: list[str] = []
    classes: dict[str, dict[str, list[str]]] = {}
    prop_names: dict[str, list[str]] = {}
    has_circuit = dll.I("DSS", 0) > 0          # NumCircuits
    if has_circuit:
        for cls in dll.classes():
            if cls.lower() in _SKIP_CLASSES:
                continue
            objs: dict[str, list[str]] = {}
            for name in iter_class_objects(dll, cls):
                if cls not in prop_names:
                    prop_names[cls] = dll.V("DSSElement", 0)
                objs[name.lower()] = read_active_properties(dll, faults, f"{cls}.{name}",
                                                           long_lists(dll, cls, name, prop_names[cls]))
            classes[cls] = objs

    elements: dict[str, tuple] = {}
    buses: dict[str, tuple] = {}
    if has_circuit:
        bus_names = dll.V("Circuit", 7)        # AllBusNames
        bus_set = {b.lower() for b in bus_names}
        for full in dll.V("Circuit", 6):        # AllElementNames
            dll.S("Circuit", 3, full)            # SetActiveElement
            enabled = dll.I("CktElement", 12)
            terminals = tuple(dll.V("CktElement", 0))
            # NodeOrder is only valid when the engine has built NodeRef for the
            # element: enabled and all its buses in the current bus list.
            if enabled and terminals and all(t.split(".")[0].lower() in bus_set for t in terminals):
                nodes = _safe(lambda: tuple(int(x) for x in dll.V("CktElement", 17)), faults,
                              f"{full}:NodeOrder")
            else:
                nodes = ()
            elements[full.lower()] = (terminals, nodes, enabled)
        for bus in bus_names:
            dll.S("Circuit", 4, bus)             # SetActiveBus
            buses[bus.lower()] = _safe(lambda: (
                dll.F("Bus", 1), dll.F("Bus", 3), dll.I("Bus", 2), dll.F("Bus", 0),
                tuple(int(x) for x in dll.V("Bus", 2)),
            ), faults, f"bus {bus}")

    options: dict[str, str] = {}
    if include_options and has_circuit:
        n = dll.I("DSSExecutive", 1)
        for k in range(1, n + 1):
            name = dll.S("DSSExecutive", 1, str(k))
            if name.lower() in VOLATILE_OPTIONS:
                continue
            options[name] = _safe(lambda: dll.S("DSSExecutive", 4, str(k)), faults, f"option {name}")

    return StateDump(dll.version, classes, prop_names, elements, buses, options, faults)
