"""Engine-side schema probing (runs inside an engine worker).

For one class and one *context* (a small scratch circuit), create a fresh
object and read, straight from the engine: its parent class, the ordered
property names, every property's help text and the fresh object's values.
Comparing two different contexts later tells which defaults are static.
"""

from __future__ import annotations

from ..engine.ddll import DirectDLL

PROBE_NAMES = {"a": "dssdraw_probe_x", "b": "dssdraw_probe_y"}

# Two deliberately different scratch circuits.
CONTEXTS: dict[str, list[str]] = {
    "a": [
        "clear",
        "set DefaultBaseFrequency=60",
        "new circuit.dssdraw_ctx_a basekv=12.47",
    ],
    "b": [
        "clear",
        "set DefaultBaseFrequency=50",
        "new circuit.dssdraw_ctx_b basekv=11 phases=3",
        "new loadshape.dssdraw_ctx_ls npts=2 mult=[1 0.5]",
        "new line.dssdraw_ctx_line bus1=ctxbus1 bus2=ctxbus2",
        "new transformer.dssdraw_ctx_tr buses=[ctxbus2 ctxbus3] kvs=[11 0.4]",
        "new pvsystem.dssdraw_ctx_pv bus1=ctxbus3 kv=0.4 pmpp=10 kva=10",
        "new storage.dssdraw_ctx_st bus1=ctxbus3 kv=0.4",
    ],
}


def probe_class(dll: DirectDLL, cls: str, context: str) -> dict:
    out: dict = {"class": cls, "context": context, "error": "", "parent": "",
                 "names": [], "help": [], "values": [], "faults": []}
    for line in CONTEXTS[context]:
        dll.command(line)
    dll.S("Circuit", 5, cls)                     # SetActiveClass
    out["parent"] = dll.S("ActiveClass", 3)
    name = PROBE_NAMES[context]
    try:
        res = dll.command(f"new {cls}.{name}")
    except OSError:
        out["error"], out["fatal"] = "access violation while creating the probe object", True
        return out
    if res.error_code:
        out["error"] = f"{res.error_code}: {res.error_text.strip()[:300]}"
    full = f"{cls}.{name}".lower()
    if dll.S("DSSElement", 0).lower() != full:
        dll.S("Circuit", 3, f"{cls}.{name}")       # SetActiveElement
    if dll.S("DSSElement", 0).lower() != full:
        out["error"] = out["error"] or "probe object could not be activated"
        return out
    try:
        names = dll.V("DSSElement", 0)
    except OSError:
        out["error"] = out["error"] or "property names could not be read (access violation)"
        out["fatal"] = True
        return out
    out["names"] = names
    for k in range(1, len(names) + 1):
        try:
            out["help"].append(dll.prop(1, str(k)))
        except OSError:
            out["help"].append("")
            out["fatal"] = True
        try:
            out["values"].append(dll.prop(2, str(k)))
        except OSError:
            out["values"].append("")
            out["faults"].append(k)
    return out
