"""M6 done-criterion (headless part): a circuit built object by object with the
editing intents is the same circuit, for the engine, as the reference script."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from dssdraw.engine import Profile
from dssdraw.engine.pool import EnginePool
from dssdraw.project.operations import Operations
from dssdraw.project.planner import ConsoleStmt, Create, SetOption, SetProperty
from dssdraw.project.provenance import CIRCUIT, DEFINE
from dssdraw.project.session import ProjectSession
from dssdraw.schema.infer import array_guard
from dssdraw.schema.registry import load_schema

pytestmark = pytest.mark.compat


@pytest.fixture(scope="module")
def pool():
    p = EnginePool(spares=2, statement_timeout=20.0, long_timeout=240.0)
    yield p
    p.close()


def model_state(pool, master: Path, schema):
    e = pool.acquire("verify")
    try:
        e.call("replay", str(master), Profile.MODEL, array_guard(schema))
        return e.call("state_dump")
    finally:
        e.close()


def test_rebuild_ieee13_object_by_object(pool, case_copy, tmp_path):
    schema = load_schema()
    ref_master = case_copy("ieee13")
    ref = ProjectSession(ref_master, schema, pool)
    ref.open()
    ops_ref = Operations(ref)

    # a brand new project with the same circuit name
    new_dir = tmp_path / "rebuilt"
    new_dir.mkdir()
    shutil.copy(ref_master.parent / "IEEE13Node_BusXY.csv", new_dir)
    master = new_dir / ref_master.name
    master.write_bytes(b"Clear\r\nNew Circuit.IEEE13Nodeckt\r\n")
    s = ProjectSession(master, schema, pool)
    s.open()
    try:
        # source: its own tokens, through the property path
        for prop, value in ops_ref.explicit_tokens("Vsource", "source"):
            assert s.apply(SetProperty("Vsource", "source", prop, value, force=True)).ok
        # options set before the objects (the tail ones come last)
        for st in ref.doc.statements:
            if st.command.lower() == "set":
                for t in ref.doc.tokens(st)[1:]:
                    if t.name and t.name.lower() != "voltagebases":
                        assert s.apply(SetOption(t.name, t.value)).ok
        # every object, in definition order, with its own tokens (Like= first)
        defs = sorted((i, key) for key, i in ref.prov.definition.items()
                      if ref.prov.resolutions[i].role in (DEFINE, CIRCUIT) and key != "vsource.source")
        for _i, key in defs:
            cls, name = key.split(".", 1)
            ci = schema.cls(cls)
            real = next(n for n in ref.objects[ci.name] if n.lower() == name)
            props = [("like", src) for _s, _t, src in ref.built.writers.likes.get(key, [])]
            props += ops_ref.explicit_tokens(ci.name, real)
            r = s.apply(Create(ci.name, real, tuple(props)))
            assert r.ok, (key, r.diagnostics)
        # the tail, as typed in the console
        vb = next(t.value for st in ref.doc.statements if st.command.lower() == "set"
                  for t in ref.doc.tokens(st)[1:] if t.name.lower() == "voltagebases")
        for line in (f"Set VoltageBases={vb if vb.startswith('[') else '[' + vb + ']'}", "CalcVoltageBases",
                     "BusCoords IEEE13Node_BusXY.csv"):
            assert s.apply(ConsoleStmt(line)).ok
        s.save()
    finally:
        s.close()
        ref.close()

    a, b = model_state(pool, ref_master, schema), model_state(pool, master, schema)
    diff = a.diff(b)
    assert not diff, "rebuilt circuit differs from the reference:\n" + "\n".join(diff)
