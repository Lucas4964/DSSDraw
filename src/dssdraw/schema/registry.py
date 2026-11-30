"""Build the schema from the running engine, with a cache keyed by DLL hash.

The *raw* probe (names, order, help, defaults, commands, options) depends only
on the engine binary and is cached on disk; the derived layers are recomputed
on every load, so changing hints/curated data never needs a re-probe.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .infer import apply_layers
from .model import (CONTEXT, NAME_DERIVED, STATIC, UNKNOWN, ClassInfo, NamedHelp, PropertyInfo, Schema,
                    category_of)
from .probe import PROBE_NAMES

RAW_FORMAT = 1


def cache_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "dssdraw" / "schema"


def _normalize(value: str, name: str) -> str:
    return re.sub(re.escape(name), "{name}", value, flags=re.I)


def probe_raw(engine_factory=None) -> dict:
    """Probe every class in two contexts.  Restarts the worker after crashes."""
    from ..engine import EngineCrashed, EngineProcess, RemoteError

    factory = engine_factory or (lambda: EngineProcess(role="schema-probe", statement_timeout=20.0))
    e = factory()
    try:
        info = e.info
        cat = e.call("executive_catalog")
        classes: dict[str, dict] = {}
        for cls in cat["classes"]:
            if cls.lower() == "solution":
                continue
            per_ctx = {}
            for ctx in ("a", "b"):
                try:
                    r = e.call("probe_class", cls, ctx, timeout=120)
                except (EngineCrashed, RemoteError) as ex:
                    r = {"error": f"engine failure while probing: {ex}", "fatal": True, "names": []}
                if r.get("fatal"):
                    e.close()
                    e = factory()
                per_ctx[ctx] = r
            classes[cls] = per_ctx
        return {"format": RAW_FORMAT, "engine_version": info["version"], "dll_sha256": info["dll_sha256"],
                "catalog": cat, "classes": classes}
    finally:
        e.close()


def build_from_raw(raw: dict) -> Schema:
    classes: dict[str, ClassInfo] = {}
    for cls, ctxs in raw["classes"].items():
        a, b = ctxs.get("a") or {}, ctxs.get("b") or {}
        base = a if a.get("names") else b
        parent = a.get("parent") or b.get("parent") or ""
        errors = [r.get("error", "") for r in (a, b) if r.get("error")]
        props = []
        for i, name in enumerate(base.get("names", [])):
            va = a["values"][i] if a.get("names") == base.get("names") and i < len(a.get("values", [])) else None
            vb = b["values"][i] if b.get("names") == base.get("names") and i < len(b.get("values", [])) else None
            fault = (i + 1) in base.get("faults", [])
            na = _normalize(va, PROBE_NAMES["a"]) if va is not None else None
            nb = _normalize(vb, PROBE_NAMES["b"]) if vb is not None else None
            if fault:
                default, kind = "", UNKNOWN
            elif na is not None and nb is not None:
                default = na
                kind = (NAME_DERIVED if "{name}" in na else STATIC) if na == nb else CONTEXT
            else:
                default = na if na is not None else (nb or "")
                kind = NAME_DERIVED if "{name}" in default else UNKNOWN
            props.append(PropertyInfo(i + 1, name, base["help"][i] if i < len(base.get("help", [])) else "",
                                      default, kind, read_fault=fault))
        ci = ClassInfo(cls, parent, category_of(parent, cls), props,
                       probe_error="; ".join(dict.fromkeys(errors)) if not props or errors else "")
        classes[cls] = ci
    cat = raw["catalog"]
    schema = Schema(raw["engine_version"], raw["dll_sha256"], classes,
                    [NamedHelp(n, h) for n, h in zip(cat["commands"], cat["command_help"])],
                    [NamedHelp(n, h) for n, h in zip(cat["options"], cat["option_help"])])
    return apply_layers(schema)


def load_schema(engine_factory=None, *, refresh: bool = False, dll_sha256: str | None = None) -> Schema:
    """Load the schema of the official engine, probing it if not cached."""
    if dll_sha256 is None:
        from ..engine.locate import locate_engine

        dll_sha256 = locate_engine().sha256
    path = cache_dir() / f"raw-{dll_sha256[:16]}-v{RAW_FORMAT}.json"
    raw = None
    if path.is_file() and not refresh:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = None
    if raw is None or raw.get("dll_sha256") != dll_sha256:
        raw = probe_raw(engine_factory)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(raw), encoding="utf-8")
    return build_from_raw(raw)
