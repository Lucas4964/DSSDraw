"""Derived schema layers on top of the engine facts.

Precedence (highest first), recorded in ``kind_source``/``unit_source``:
  1. curated  - src/dssdraw/schema/curated/properties.toml (validated by tests)
  2. capi-hint - DSS C-API declarations (tools/capi_hints.py), matched by name
  3. inferred  - heuristics on the engine's own help text and default value
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from importlib import resources

from . import curated
from .model import (K_ACTION, K_ARRAY_NUM, K_ARRAY_STR, K_BOOL, K_BUS, K_BUSES, K_ENUM, K_FILE, K_FLOAT,
                    K_INT, K_MATRIX, K_REF, K_REFS, K_STRING, ClassInfo, PropertyInfo, Schema)

_RE_INT = re.compile(r"^[+-]?\d+$")
_RE_FLOAT = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
_RE_BRACES = re.compile(r"\{([^{}]*\|[^{}]*)\}")
_RE_ONE_OF = re.compile(r"(?:Must be one of|One of)\s*:?\s*\{?([A-Za-z0-9_ ,|*+/-]+)", re.I)
_YES_NO = {"yes", "no", "true", "false", "y", "n", "t", "f"}


@lru_cache(maxsize=None)
def capi_hints() -> dict[str, dict[str, dict]]:
    raw = resources.files(__package__).joinpath("hints_capi.json").read_text(encoding="utf-8")
    data = json.loads(raw)["classes"]
    return {c.lower(): {p.lower(): v for p, v in props.items()} for c, props in data.items()}


def _clean_enum(values: list[str]) -> list[str]:
    out = []
    for v in values:
        v = v.strip().strip("*").strip()
        if v and v not in out:
            out.append(v)
    return out


def _infer_from_text(p: PropertyInfo) -> None:
    d = p.default.strip()
    h = p.help.strip()
    low = h.lower()
    m = _RE_BRACES.search(h[:400])
    if m:
        vals = _clean_enum(m.group(1).split("|"))
        if {v.lower() for v in vals} <= _YES_NO:
            p.kind = K_BOOL
        else:
            p.kind, p.enum = K_ENUM, vals
    elif (m := _RE_ONE_OF.search(h)) and "," in m.group(1):
        p.kind, p.enum = K_ENUM, _clean_enum(re.split(r"[,|]", m.group(1)))
    elif d.lower() in ("true", "false") or (d.lower() in ("yes", "no") and "yes" in low):
        p.kind = K_BOOL
    elif d.startswith(("[", "(", "{", '"')) or "array" in low[:120]:
        inner = d.strip("[](){}\"")
        if "|" in inner or "matrix" in p.name.lower() or "matrix" in low[:120]:
            p.kind = K_MATRIX
        else:
            items = [x for x in re.split(r"[\s,]+", inner) if x]
            p.kind = K_ARRAY_NUM if items and all(_RE_FLOAT.match(x) for x in items) else K_ARRAY_STR
    elif _RE_INT.match(d):
        p.kind = K_INT
    elif _RE_FLOAT.match(d):
        p.kind = K_FLOAT
    else:
        p.kind = K_STRING
    if p.kind == K_STRING and not d:
        # "LOADSHAPE object to use..." / "Name of the XfmrCode object..." -> reference
        for m2 in re.finditer(r"([A-Za-z_]\w*)\s+object", h[:300]):
            target = _class_lookup.get(m2.group(1).lower())
            if target:
                p.kind, p.ref_classes = K_REF, [target]
                break
    if re.match(r"^bus\d*$", p.name.lower()):
        p.kind = K_BUS
    elif p.name.lower() == "buses":
        p.kind = K_BUSES
    p.kind_source = "inferred"
    # Units are only inferred from the property *name* (kWrated -> kW,
    # kvarMax -> kvar): the help text mentions other quantities too (Load.pf
    # talks about kW and kvar).  Typed hints and curated data take precedence.
    if not p.unit and p.kind in (K_FLOAT, K_INT, K_ARRAY_NUM):
        low = p.name.lower()
        for unit in ("kvar", "kWh", "kVA", "MVA", "kV", "kW", "Hz"):      # longest first
            if low.startswith(unit.lower()) or low.endswith(unit.lower()):
                p.unit, p.unit_source = unit, "inferred"
                break


def _apply_hint(p: PropertyInfo, hint: dict, classes: dict[str, str]) -> None:
    kind = hint.get("kind")
    # An *implicit* DoubleProperty (no explicit declaration in the C-API
    # source) is only trusted when the engine's own default is numeric.
    if hint.get("implicit") and not _RE_FLOAT.match(p.default.strip()):
        kind = None
    if kind:
        p.kind, p.kind_source = kind, "capi-hint"
    if hint.get("is_file"):
        p.kind, p.kind_source = K_FILE, "capi-hint"
    if hint.get("enum") and p.kind in (K_ENUM, K_ARRAY_STR):
        p.enum = list(hint["enum"])
    if hint.get("capi_type") == "MappedIntEnumProperty":
        # The script value is the ordinal; the labels only document it.
        p.kind = K_INT
        p.roles.append("int-enum")
    rc = hint.get("ref_class")
    if rc and rc.lower() in classes:
        p.ref_classes = [classes[rc.lower()]]
    if hint.get("unit"):
        p.unit, p.unit_source = hint["unit"], "capi-hint"
    if hint.get("deprecated"):
        p.roles.append("deprecated")
    if hint.get("redundant"):
        p.roles.append("redundant")


_class_lookup: dict[str, str] = {}


def apply_layers(schema: Schema) -> Schema:
    hints = capi_hints()
    classes = {c.lower(): c for c in schema.classes}
    _class_lookup.clear()
    _class_lookup.update(classes)
    cur = curated.load("properties")
    for ci in schema.classes.values():
        h = hints.get(ci.name.lower(), {})
        for p in ci.properties:
            _infer_from_text(p)
            if p.name.lower() in h:
                _apply_hint(p, h[p.name.lower()], classes)
            if p.name.lower() == "like":
                p.kind, p.kind_source, p.roles = K_ACTION, "curated", p.roles + ["like"]
            if p.kind in (K_BUS, K_BUSES):
                p.roles.append("terminal")
            if p.kind == K_BOOL:
                p.enum = []
        _apply_curated(ci, cur, classes)
    return schema


def _apply_curated(ci: ClassInfo, cur: dict, classes: dict[str, str]) -> None:
    for entry in cur.get("property", []):
        if entry["class"].lower() != ci.name.lower():
            continue
        p = ci.resolve(entry["name"])
        if p is None or p.name.lower() != entry["name"].lower():
            continue
        if "kind" in entry:
            p.kind, p.kind_source = entry["kind"], "curated"
        if "ref_classes" in entry:
            p.ref_classes = [classes[c.lower()] for c in entry["ref_classes"] if c.lower() in classes]
        if "roles" in entry:
            p.roles = sorted(set(p.roles) | set(entry["roles"]))
        if "unit" in entry:
            p.unit, p.unit_source = entry["unit"], "curated"


NUMERIC_ARRAY_KINDS = (K_ARRAY_NUM, K_MATRIX)
REFERENCE_KINDS = (K_REF, K_REFS)
TEXT_KINDS = (K_STRING, K_ENUM, K_ARRAY_STR, K_FILE)
SCALAR_KINDS = (K_INT, K_FLOAT, K_BOOL)


def array_guard(schema: Schema) -> dict[str, dict]:
    """Compact per-class data for the replay's numeric-array guard (picklable).

    Only typed sources (C-API hints, curated) mark a property as a numeric
    array: a false positive would abort a valid script.
    """
    out: dict[str, dict] = {}
    for ci in schema.classes.values():
        if not ci.properties:
            continue
        numeric = [p.kind in NUMERIC_ARRAY_KINDS and p.kind_source in ("capi-hint", "curated")
                   for p in ci.properties]
        if any(numeric):
            out[ci.name.lower()] = {"props": [p.name.lower() for p in ci.properties], "numeric": numeric}
    return out
