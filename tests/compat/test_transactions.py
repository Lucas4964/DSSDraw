"""M4: transactions, rollback, undo/redo and round-trip fidelity.

Done-criterion of the milestone: after random edits the Model engine equals a
fresh engine replaying the *saved* files, the saved files run identically in
a native ``Compile``, and undoing everything restores bytes and state.
"""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from dssdraw.engine import Profile
from dssdraw.engine.pool import EnginePool
from dssdraw.project.planner import Create, Delete, NeedsConfirmation, PlanError, RawText, SetOption, SetProperty
from dssdraw.project.session import ProjectSession
from dssdraw.schema import model as sm
from dssdraw.schema.infer import array_guard
from dssdraw.schema.registry import load_schema

pytestmark = pytest.mark.compat


@pytest.fixture(scope="module")
def pool():
    p = EnginePool(spares=2, statement_timeout=20.0, long_timeout=240.0)
    yield p
    p.close()


@pytest.fixture(scope="module")
def schema():
    return load_schema()


@pytest.fixture
def open_session(pool, schema):
    sessions = []

    def _open(master) -> ProjectSession:
        s = ProjectSession(master, schema, pool)
        s.open()
        sessions.append(s)
        return s

    yield _open
    for s in sessions:
        s.close()


def _fresh_state_from_disk(pool, s: ProjectSession, profile=Profile.MODEL):
    e = pool.acquire("verify")
    try:
        e.call("replay", str(s.master), profile, array_guard(s.schema))
        return e.call("state_dump")
    finally:
        e.close()


def _write(root: Path, files: dict[str, bytes]) -> Path:
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return root / next(iter(files))


# ---------------------------------------------------------------- targeted
def test_targeted_edits_ieee13(open_session, pool, case_copy):
    master = case_copy("ieee13")
    original = master.read_bytes()
    s = open_session(master)

    r = s.apply(SetProperty("Line", "650632", "length", "2500"))
    assert r.ok and s.property_value("Line", "650632", "length") == "2500"
    assert s.buffers[next(iter(s.buffers))].count(b"Length=2500") == 1          # only that token changed
    assert len(s.buffers[next(iter(s.buffers))]) == len(original)

    assert s.apply(SetProperty("Load", "671", "vminpu", "0.9")).ok               # appended (not in script)
    assert s.apply(SetProperty("Transformer", "XFM1", "%R", "0.7", winding=2)).ok  # per winding, in place
    assert s.property_value("Transformer", "XFM1", "%Rs").replace(" ", "").startswith("[0.55,0.7")
    bad = s.apply(SetProperty("Line", "650632", "phases", "x"))                 # engine error -> rollback
    assert bad.rolled_back and s.property_value("Line", "650632", "phases") == "3"
    assert s.apply(Create("Load", "tx1", (("bus1", "671.1"), ("phases", "1"), ("kV", "2.4"), ("kW", "50")))).ok
    assert "tx1" in [n.lower() for n in s.objects["Load"]]
    assert s.apply(SetOption("maxiterations", "77")).ok
    with pytest.raises(PlanError, match="referenced by"):
        s.apply(Delete("linecode", "mtx601"))
    assert s.apply(Delete("Load", "tx1")).ok
    assert s.check_consistency() == []

    # several windings at once: each value is checked against its own winding, or not at all
    r = s.apply([SetProperty("Transformer", "XFM1", "conn", "delta", winding=1), SetProperty("Transformer", "XFM1", "kVA", "750", winding=1),
                 SetProperty("Transformer", "XFM1", "kVA", "750", winding=2)])
    assert r.ok and r.diagnostics == [] and len(r.notes) == len(set(r.notes))
    assert s.property_value("Transformer", "XFM1", "conns").replace(" ", "").lower().startswith("[delta,wye")

    # saved files: a fresh engine reading them from disk holds the same state
    s.save()
    assert _fresh_state_from_disk(pool, s).diff(s.state_dump()) == []

    # undo everything -> identical bytes and state; redo -> same as before
    after = s.state_dump()
    while s.undo():
        pass
    assert not s.is_dirty or s.overlay() == {str(master): original}
    assert s.buffers[next(iter(s.buffers))] == original
    while s.redo():
        pass
    assert s.state_dump().diff(after) == []


def test_override_after_batchedit(open_session, tmp_path):
    master = _write(tmp_path, {"m.dss": b"clear\nnew circuit.c\nnew load.a bus1=x kw=1\nnew load.b bus1=x kw=2\n"
                                         b"batchedit load..* vminpu=0.8\n"})
    s = open_session(master)
    r = s.apply(SetProperty("Load", "a", "vminpu", "0.9"))
    assert r.ok and "override inserted after m.dss:5" in r.notes[0]
    assert s.property_value("Load", "a", "vminpu") == "0.9" and s.property_value("Load", "b", "vminpu") == "0.8"
    assert s.apply(SetProperty("Load", "a", "kW", "3")).ok                       # in place on the New line
    assert s.buffers[next(iter(s.buffers))].splitlines()[2] == b"new load.a bus1=x kw=3"


def test_a_property_without_a_value(open_session, tmp_path):
    """OpenDSS stops reading a statement at an empty value: what comes after it would be lost, without a message."""
    master = tmp_path / "m.dss"
    master.write_text("Clear\nNew Circuit.x basekv=13.8\nNew LoadShape.day npts=2 interval=1 mult=[1 0.5]\n"
                      "New Load.d bus1=sourcebus daily=day kv=13.8 kw=100 kvar=20 conn=delta\n~ model=1 vminpu=0.8\n"
                      "New Transformer.t phases=3 windings=2 wdg=1 bus=sourcebus kv=13.8 kva=500 wdg=2 bus=b conn=wye kv=0.38 kva=500 xhl=4\nSolve\n")
    s = open_session(master)

    def of(name: str, *props: str) -> list[str]:
        return [s.property_value(*name.split("."), p).lower() for p in props]

    r = s.apply(SetProperty("Load", "d", "daily", ""))
    assert r.ok and not r.diagnostics and of("Load.d", "daily", "kv", "kw", "kvar", "conn", "vminpu") == ["", "13.8", "100", "20", "delta", "0.8"]
    assert "bus1=sourcebus kv=13.8" in s.buffers[next(iter(s.buffers))].decode()
    r = s.apply([SetProperty("Load", "d", "kvar", " "), SetProperty("Load", "d", "kw", "50"), SetProperty("Load", "d", "yearly", "")])
    assert r.ok and not r.diagnostics and of("Load.d", "kw", "pf", "conn", "vminpu") == ["50", "0.88", "delta", "0.8"]
    r = s.apply(SetProperty("Transformer", "t", "kVA", "", winding=2))
    text = s.buffers[next(iter(s.buffers))].decode()
    assert r.ok and "kv=0.38 xhl=4" in text and "kv=13.8 kva=500 wdg=2" in text
    for _ in range(3):
        assert s.undo()
    assert s.buffers[next(iter(s.buffers))] == master.read_bytes()
    master.write_text("Clear\nvar @p=100\nNew Circuit.x pu=1.02 basekv=13.8\nNew Load.d bus1=sourcebus kv=13.8 kw=@p kvar=(10 2 *) conn=delta\n")
    s = open_session(master)
    for prop in ("kw", "kvar"):                      # what gives the value would be lost
        with pytest.raises(NeedsConfirmation):
            s.apply(SetProperty("Load", "d", prop, ""))
        assert s.apply(SetProperty("Load", "d", prop, "", force=True)).ok
    assert s.buffers[next(iter(s.buffers))].rstrip().endswith(b"bus1=sourcebus kv=13.8 conn=delta")
    assert s.apply(SetProperty("Vsource", "source", "pu", "")).ok and b"New Circuit.x basekv=13.8" in s.buffers[next(iter(s.buffers))]
    assert [s.property_value("Vsource", "source", p) for p in ("pu", "basekv")] == ["1", "13.8"]


def test_insertions_respect_continuation_lines(open_session, tmp_path):
    master = _write(tmp_path, {"m.dss": b"clear\nnew circuit.c\n~ basekv=12.47\n~ pu=1.02\n"
                                         b"new load.a bus1=x kw=1\n~ kvar=1\nkv=12.47\n"})
    s = open_session(master)
    assert s.apply(SetOption("maxiterations", "50")).ok
    assert s.apply(Create("Load", "b", (("bus1", "x"), ("kW", "2")))).ok
    lines = s.buffers[next(iter(s.buffers))].splitlines()
    assert lines.index(b"Set maxiterations=50") == 4                           # after both "~" lines
    assert lines[-1] == b"new Load.b bus1=x kW=2".replace(b"new", b"New")      # after "~" and "kv=" lines
    assert s.property_value("Vsource", "source", "pu") == "1.02"
    assert s.property_value("Load", "a", "kv") == "12.47"


@pytest.mark.parametrize("text, prop, line", [
    ("New Line.l {b} length=500 units=ft\nEdit Line.l enabled=yes", "r1", "New Line.l {b} r1=0.5 length=500 units=ft"),
    ("New Line.l {b} length=500 units=ft\n~ normamps=77\nEdit Line.l emergamps=99", "linecode", "New Line.l {b} linecode=c length=500 units=ft"),
    ("New Line.l {b}\nEdit Line.l normamps=77\nLine.l.emergamps=99", "linecode", "Edit Line.l linecode=c normamps=77"),
    ("New Line.l {b}\nLine.l.normamps=77", "linecode", "New Line.l {b} linecode=c"),
    ("New Line.l {b}\nBatchEdit Line..* normamps=77\nEdit Line.l enabled=yes", "linecode", "New Line.l {b} linecode=c"),
    ("New Line.l {b} length=500 units=ft\nEdit Line.l r1=0.3\nLine.l.enabled=yes", "x1", "Line.l.enabled=yes x1=0.5"),
    ("New Line.k {b} normamps=33 r1=0.4\nNew Line.l like=k {b} length=500 normamps=77 units=ft", "linecode",
     "New Line.l like=k {b} linecode=c length=500 normamps=77 units=ft")])
def test_an_impedance_goes_before_what_it_would_undo(open_session, tmp_path, text, prop, line):
    """OpenDSS forgets the unit of a line with an impedance of its own, and takes the current of a LineCode."""
    buses, master = "bus1=sourcebus bus2=b", tmp_path / "m.dss"
    master.write_text("Clear\nNew Circuit.x basekv=13.8\nNew LineCode.c nphases=3 r1=0.5 units=km normamps=400\n"
                      + text.replace("{b}", buses) + "\nSolve\n")
    s = open_session(master)
    kept = [p for p in ("length", "units", "normamps", "emergamps") if p in text.split("Line.l", 1)[1]]
    before = [s.property_value("Line", "l", p) for p in kept]
    assert s.apply(SetProperty("Line", "l", prop, "c" if prop == "linecode" else "0.5")).ok
    assert line.replace("{b}", buses) in next(iter(s.buffers.values())).decode().splitlines()
    if prop != "x1":                                       # (an impedance after the unit had undone it already)
        assert [s.property_value("Line", "l", p) for p in kept] == before


def test_outside_project_folder_is_read_only(open_session, tmp_path):
    _write(tmp_path, {"lib/codes.dss": b"new linecode.lc nphases=3 r1=0.1\n"})
    master = _write(tmp_path / "proj", {"m.dss": b"clear\nnew circuit.c\nredirect ..\\lib\\codes.dss\n"})
    s = open_session(master)
    with pytest.raises(PlanError, match="outside the project folder"):
        s.apply(SetProperty("linecode", "lc", "r1", "0.2"))


def test_expressions_need_force(open_session, tmp_path):
    master = _write(tmp_path, {"m.dss": b"clear\nnew circuit.c\nnew load.a bus1=x kw=(10 5 +)\n"})
    s = open_session(master)
    assert s.property_value("Load", "a", "kW") == "15"
    with pytest.raises(PlanError, match="expression"):
        s.apply(SetProperty("Load", "a", "kW", "20"))
    assert s.apply(SetProperty("Load", "a", "kW", "20", force=True)).ok
    assert s.property_value("Load", "a", "kW") == "20"


def test_raw_text_keeps_errors(open_session, tmp_path):
    master = _write(tmp_path, {"m.dss": b"clear\nnew circuit.c\nnew load.a bus1=x kw=1\n"})
    s = open_session(master)
    data = s.buffers[next(iter(s.buffers))]
    pos = data.index(b"kw=1") + 3
    r = s.apply(RawText(str(master), pos, pos + 1, b"x"))                     # typing in the script editor
    assert r.ok and not r.rolled_back
    assert s.doc.report.aborted                                                 # error kept as a diagnostic
    assert s.undo() and not s.doc.report.aborted


# ------------------------------------------------------------- random edits
_CLASSES = ["Line", "Load", "Capacitor", "Transformer", "Generator", "PVSystem", "Reactor", "LineCode",
            "RegControl", "CapControl", "EnergyMeter"]
_SKIP_PROPS = {"basefreq", "like", "phases", "windings", "wdg", "nphases", "conductors", "npts"}


def _random_intent(rng: random.Random, s: ProjectSession, created: list[str]):
    roll = rng.random()
    if roll < 0.12:
        loads = s.objects.get("Load") or []
        bus = None
        if loads:
            spec = s.property_value("Load", rng.choice(loads), "bus1")
            bus = spec
        name = f"tx{len(created)}_{rng.randrange(10 ** 6)}"
        created.append(name)
        return Create("Load", name, (("bus1", bus or "x"), ("kW", f"{rng.uniform(1, 50):.3f}")))
    if roll < 0.18 and created:
        name = created.pop(rng.randrange(len(created)))
        if name.lower() in [n.lower() for n in s.objects.get("Load", [])]:
            return Delete("Load", name)
    classes = [c for c in _CLASSES if s.objects.get(c)]
    cls = rng.choice(classes)
    ci = s.schema.cls(cls)
    obj = rng.choice(s.objects[cls])
    props = [p for p in ci.properties if p.kind == sm.K_FLOAT and p.default_kind == sm.STATIC
             and p.name.lower() not in _SKIP_PROPS and not p.read_fault]
    written = [p for p in props if s.built.writers.writers(f"{cls}.{obj}", p.name, 0)]
    pool_ = written if written and rng.random() < 0.6 else props
    p = rng.choice(pool_)
    winding = rng.choice([1, 2]) if cls == "Transformer" else None
    current = s.property_value(cls, obj, p.name) or "0"
    try:
        x = float(current)
    except ValueError:
        x = 1.0
    value = f"{(x if x else 1.0) * rng.uniform(0.5, 1.5):.6g}"
    return SetProperty(cls, obj, p.name, value, winding=winding, force=True)


@pytest.mark.parametrize("key,n", [("ieee13", 14), ("ieee123", 12), ("epri_ckt5", 8)])
def test_random_transactions_roundtrip(open_session, pool, case_copy, key, n):
    master = case_copy(key)
    originals = {p: p.read_bytes() for p in master.parent.rglob("*") if p.is_file()}
    s = open_session(master)
    orig_buffers = dict(s.buffers)
    orig_state = s.state_dump()
    rng = random.Random(f"m4-{key}")
    committed, created = 0, []
    for _ in range(n):
        intent = _random_intent(rng, s, created)
        try:
            r = s.apply(intent)
        except PlanError:
            continue
        if not r.ok:
            continue
        committed += 1
        s.save()
        diff = _fresh_state_from_disk(pool, s).diff(s.state_dump())
        assert not diff, f"after {intent}: Model engine differs from the saved files:\n" + "\n".join(diff)
    assert committed >= n // 2

    # the saved project runs identically in a native Compile (plain OpenDSS)
    native = pool.acquire("native")
    try:
        native.call("compile_native", str(master))
        ref = _fresh_state_from_disk(pool, s, Profile.FAITHFUL)
        assert native.call("state_dump").diff(ref) == []
    finally:
        native.close()

    # undo everything: identical bytes, identical engine state, identical files
    while s.undo():
        pass
    assert s.buffers == orig_buffers
    assert s.state_dump().diff(orig_state) == []
    s.save()
    assert {p: p.read_bytes() for p in originals} == originals
