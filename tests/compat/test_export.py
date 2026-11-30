"""M9: export through the engine's own Save Circuit; engine record in the sidecar."""

from __future__ import annotations

import json

import pytest

from dssdraw.engine.pool import EnginePool
from dssdraw.project.planner import SetProperty
from dssdraw.project.session import ProjectSession
from dssdraw.schema.registry import load_schema

pytestmark = pytest.mark.compat


def test_save_circuit_export_and_engine_record(case_copy, tmp_path):
    pool = EnginePool(spares=1)
    schema = load_schema()
    master = case_copy("ieee13")
    s = ProjectSession(master, schema, pool)
    s.open()
    try:
        assert not s.is_dirty                                    # the engine record alone is not a change
        assert s.apply(SetProperty("Line", "650632", "length", "2100", force=True)).ok
        s.save()
        rec = json.loads(s.sidecar_file.read_text(encoding="utf-8"))["engine"]
        assert rec["dll_sha256"] == schema.dll_sha256
        out = tmp_path / "export"
        s.export_native(str(out))
        assert (out / "Master.DSS").is_file() or (out / "Master.dss").is_file()
        e = pool.acquire("check")
        try:
            code, msg = e.call("compile_native", str(next(out.glob("Master.*"))))
            assert code == 0, msg
            r = e.call("object_properties", "Line", "650632")
            assert dict(zip(r["names"], r["values"]))["length"] == "2100"
        finally:
            e.close()
    finally:
        s.close()
        pool.close()
