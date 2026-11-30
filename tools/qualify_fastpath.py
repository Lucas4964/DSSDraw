"""Offline tool: qualify (class, property) pairs for the incremental path.

For every candidate pair and a sample object from the corpus, compare the
*full* engine state of

  A. the document edited in place (the token changed) and replayed from scratch;
  B. the original document replayed, then ``Edit Class.obj prop=value`` sent
     at the end (what the incremental path does).

Only pairs whose states are identical for every sample are qualified.  The
result is stored per engine binary (SHA-256), because side effects are engine
behaviour:  src/dssdraw/schema/fastpath.json

Usage:  python tools/qualify_fastpath.py [--max-per-class N]
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dssdraw.engine import Profile  # noqa: E402
from dssdraw.engine.pool import EnginePool  # noqa: E402
from dssdraw.engine.protocol import ACTIVE_POINTER_OPTIONS  # noqa: E402
from dssdraw.project.planner import PlanError, SetProperty  # noqa: E402
from dssdraw.project.session import ProjectSession  # noqa: E402
from dssdraw.schema import curated  # noqa: E402
from dssdraw.schema import model as sm  # noqa: E402
from dssdraw.schema.infer import array_guard  # noqa: E402
from dssdraw.schema.registry import load_schema  # noqa: E402

CORPUS = ["IEEETestCases/13Bus/IEEE13Nodeckt.dss", "IEEETestCases/123Bus/IEEE123Master.dss",
          "IEEETestCases/4Bus-YY-Bal/4Bus-YY-Bal.DSS", "EPRITestCircuits/ckt5/Master_ckt5.dss"]

# Never incremental (plan section 3): structural or copy-at-assignment semantics.
DENY = {"wdg", "windings", "like", "phases", "nphases", "linecode", "geometry", "spacing", "units",
        "conductors", "npts", "bus1", "bus2", "bus", "buses", "nconds", "enabled"}
KINDS = (sm.K_FLOAT, sm.K_INT, sm.K_BOOL, sm.K_ENUM)


def perturb(p: sm.PropertyInfo, current: str) -> str | None:
    v = current.strip()
    if p.kind in (sm.K_FLOAT, sm.K_INT):
        try:
            x = float(v)
        except ValueError:
            return None
        if p.kind == sm.K_INT:
            return str(int(x) + 1)
        return f"{(x * 1.1 if x else 0.5):.6g}"
    if p.kind == sm.K_BOOL:
        return "No" if v.lower() in ("yes", "true", "y", "t") else "Yes"
    if p.kind == sm.K_ENUM and p.enum:
        others = [e for e in p.enum if e.lower() != v.lower()]
        return others[0] if others else None
    return None


def state(pool, master: Path, schema, overlay=None, extra: str | None = None):
    e = pool.acquire("qualify")
    try:
        e.call("replay", str(master), Profile.MODEL, array_guard(schema), overlay or {})
        if extra:
            r = e.call("command", extra)
            if r.error_code:
                return None
            e.call("command", "MakeBusList")
        return e.call("state_dump")
    finally:
        e.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-per-class", type=int, default=2)
    args = ap.parse_args()
    schema = load_schema()
    pool = EnginePool(spares=3)
    pw = curated.per_winding()
    verdict: dict[tuple[str, str], bool] = {}
    t0 = time.perf_counter()
    tmp = Path(tempfile.mkdtemp(prefix="dssdraw-qualify-"))
    try:
        for rel in CORPUS:
            src = ROOT / "OpenDSS-master" / "Distrib" / rel
            case = tmp / src.parent.name
            if not case.exists():
                shutil.copytree(src.parent, case)
            master = case / src.name
            s = ProjectSession(master, schema, pool)
            s.open()
            for cls, names in sorted(s.objects.items()):
                ci = schema.cls(cls)
                if ci is None or not ci.properties or ci.name.lower() in curated.copied_at_assignment():
                    continue
                for name in names[: args.max_per_class]:
                    vals = s.engine.call("object_properties", ci.name, name)
                    if not vals:
                        continue
                    for p, cur in zip(ci.properties, vals["values"]):
                        key = (ci.name, p.name)
                        low = p.name.lower()
                        if (verdict.get(key) is False or p.kind not in KINDS or low in DENY or p.read_fault
                                or low in pw.get(ci.name.lower(), {"names": set()})["names"]
                                or "copy-at-assignment" in p.roles):
                            continue
                        value = perturb(p, cur)
                        if value is None:
                            continue
                        try:
                            plan = s.planner().plan(SetProperty(ci.name, name, p.name, value, force=True))
                        except PlanError:
                            continue
                        from dssdraw.project.edits import apply_edits

                        buffers = dict(s.buffers)
                        apply_edits(buffers, plan.edits)
                        overlay = {s.paths[k]: v for k, v in buffers.items() if v != s.buffers[k]}
                        a = state(pool, master, schema, overlay)
                        b = state(pool, master, schema, extra=f"Edit {ci.name}.{name} {p.name}={value}")
                        same = a is not None and b is not None and not a.diff(
                            b, limit=1, ignore_options=ACTIVE_POINTER_OPTIONS)
                        verdict[key] = verdict.get(key, True) and same
            s.close()
            print(f"{rel}: {sum(verdict.values())} qualified / {len(verdict)} tested "
                  f"({time.perf_counter() - t0:.0f} s)", flush=True)
    finally:
        pool.close()
        shutil.rmtree(tmp, ignore_errors=True)
    out = ROOT / "src" / "dssdraw" / "schema" / "fastpath.json"
    data = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else {}
    data[schema.dll_sha256] = {
        "engine_version": schema.engine_version,
        "qualified": sorted([c, p] for (c, p), ok in verdict.items() if ok),
        "rejected": sorted([c, p] for (c, p), ok in verdict.items() if not ok),
    }
    out.write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(f"{sum(verdict.values())} qualified, {sum(not v for v in verdict.values())} rejected -> {out}")


if __name__ == "__main__":
    main()
