"""M8: the incremental path (engine Edit instead of a rebuild).

Done-criterion: equivalence is kept (after every incremental edit the Model
engine equals a fresh replay of the document) and edits on the 8500-node
feeder take <= 50 ms (median)."""

from __future__ import annotations

import json
import random
import statistics
import time
from importlib import resources

import pytest

from dssdraw.engine.pool import EnginePool
from dssdraw.project.planner import SetProperty
from dssdraw.project.session import ProjectSession, load_fastpath
from dssdraw.schema.registry import load_schema

pytestmark = pytest.mark.compat
DENY = {"wdg", "windings", "like", "phases", "linecode", "geometry", "spacing", "units", "bus1", "bus2", "buses"}


@pytest.fixture(scope="module")
def pool():
    p = EnginePool(spares=2, statement_timeout=20.0, long_timeout=240.0)
    yield p
    p.close()


@pytest.fixture(scope="module")
def schema():
    return load_schema()


def test_fastpath_table_matches_engine(schema):
    data = json.loads(resources.files("dssdraw.schema").joinpath("fastpath.json").read_text(encoding="utf-8"))
    entry = data[schema.dll_sha256]
    assert entry["qualified"], "no qualified pairs for this engine binary"
    for cls, prop in entry["qualified"]:
        ci = schema.cls(cls)
        assert ci is not None and ci.resolve(prop) is not None and ci.resolve(prop).name == prop
        assert prop.lower() not in DENY
    assert ["Load", "kW"] in entry["rejected"] or ["Load", "kW"] not in entry["qualified"]   # kW+kvar loads


def _candidates(s: ProjectSession, rng: random.Random):
    fast = s.fastpath
    out = []
    for cls, names in s.objects.items():
        ci = s.schema.cls(cls)
        if ci is None:
            continue
        for p in ci.properties:
            if (ci.name.lower(), p.name.lower()) in fast:
                for n in names[:5]:
                    out.append((ci.name, n, p.name))
    rng.shuffle(out)
    return out


@pytest.mark.parametrize("key", ["ieee13", "ieee123"])
def test_incremental_edits_keep_equivalence(pool, schema, case_copy, key):
    master = case_copy(key)
    s = ProjectSession(master, schema, pool)
    s.open()
    try:
        orig_buffers, orig_state = dict(s.buffers), s.state_dump()
        rng = random.Random(f"m8-{key}")
        done = incremental = 0
        for cls, name, prop in _candidates(s, rng)[:25]:
            cur = s.property_value(cls, name, prop) or "0"
            try:
                value = f"{float(cur) * rng.uniform(0.7, 1.3) or 0.5:.6g}"
            except ValueError:
                continue
            r = s.apply(SetProperty(cls, name, prop, value, force=True))
            if not r.ok:
                continue
            done += 1
            incremental += r.incremental
            assert s.check_consistency() == [], f"{cls}.{name}.{prop}={value} broke equivalence"
        assert done >= 5 and incremental >= done // 2
        while s.undo():
            pass
        assert s.buffers == orig_buffers
        assert s.state_dump().diff(orig_state) == []
        while s.redo():
            pass
        assert s.check_consistency() == []
    finally:
        s.close()


@pytest.mark.perf
def test_8500_incremental_latency(pool, schema, case_copy):
    master = case_copy("ieee8500")
    s = ProjectSession(master, schema, pool)
    s.open()
    try:
        rng = random.Random("m8-8500")
        cands = [c for c in _candidates(s, rng) if c[0] == "Line"][:20] or _candidates(s, rng)[:20]
        times, inc = [], 0
        for cls, name, prop in cands:
            cur = s.property_value(cls, name, prop) or "1"
            try:
                value = f"{float(cur) * 1.05 or 0.5:.6g}"
            except ValueError:
                continue
            t = time.perf_counter()
            r = s.apply(SetProperty(cls, name, prop, value, force=True))
            times.append(time.perf_counter() - t)
            inc += r.incremental
        assert inc >= len(times) * 0.8
        med = statistics.median(times)
        print(f"\n8500 incremental edit: median {med * 1000:.1f} ms over {len(times)} edits")
        assert med <= 0.050, f"median {med * 1000:.1f} ms"
        assert s.check_consistency() == []
    finally:
        s.close()


def test_objects_copied_at_assignment_always_rebuild(pool, schema, case_copy):
    """Lines copy their LineCode when it is assigned: an Edit at the end would
    not reach them, so LineCode edits must rebuild (found by the random test)."""
    s = ProjectSession(case_copy("ieee13"), schema, pool)
    s.open()
    try:
        r = s.apply(SetProperty("LineCode", "mtx606", "C0", "0.61483", force=True))
        assert r.ok and not r.incremental
        assert s.check_consistency() == []
    finally:
        s.close()
