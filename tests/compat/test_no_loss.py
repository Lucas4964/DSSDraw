"""Nothing is lost: files changed by other programs, an engine that stops in the
middle of an edit, a save that fails, and the recovery copy."""

from __future__ import annotations

import pytest

from dssdraw.engine.client import EngineCrashed
from dssdraw.engine.pool import EnginePool
from dssdraw.project.planner import Create, SetProperty
from dssdraw.project.session import ProjectSession
from dssdraw.schema.registry import load_schema

pytestmark = pytest.mark.compat

MASTER = b"""clear
new circuit.x basekv=12.47
new line.l1 bus1=sourcebus bus2=b length=1 units=km
redirect loads.dss
"""
LOADS = b"""new load.a bus1=b kv=12.47 kw=100 pf=0.9
new load.b bus1=b kv=12.47 kw=200 pf=0.9
"""


@pytest.fixture(scope="module")
def schema():
    return load_schema()


@pytest.fixture(scope="module")
def pool():
    p = EnginePool(spares=1, statement_timeout=20.0)
    yield p
    p.close()


@pytest.fixture
def files(tmp_path):
    master, loads = tmp_path / "m.dss", tmp_path / "loads.dss"
    master.write_bytes(MASTER)
    loads.write_bytes(LOADS)
    return master, loads


@pytest.fixture
def session(files, schema, pool):
    s = ProjectSession(files[0], schema, pool)
    s.open()
    yield s
    s.close()


def _text(s, path) -> bytes:
    from dssdraw.project.edits import norm

    return s.buffers[norm(str(path))]


# ------------------------------------------------------- files changed outside
def test_edit_after_an_outside_change_goes_to_the_right_place(session, files):
    """Another program adds a line to a file that is open: the next edits must not cut its text
    in the wrong place, and the engine must hold what the window shows."""
    _master, loads = files
    outside = b"! a comment of another program, longer than the shift\r\n" + LOADS
    loads.write_bytes(outside)
    assert session.apply(SetProperty("Line", "l1", "length", "2")).ok          # rebuilds with what is on disk
    assert session.apply(SetProperty("Load", "b", "kw", "250")).ok
    assert _text(session, loads) == LOADS.replace(b"kw=200", b"kw=250")
    assert session.check_consistency() == []


def test_save_does_not_run_over_an_outside_change(session, files):
    from dssdraw.project.session import ChangedOutside

    _master, loads = files
    assert session.changed_outside() == []
    assert session.apply(SetProperty("Load", "a", "kw", "111")).ok
    outside = LOADS + b"! outside\n"
    loads.write_bytes(outside)
    assert [p.lower() for p in session.changed_outside()] == [str(loads).lower()]
    with pytest.raises(ChangedOutside):
        session.save()
    assert loads.read_bytes() == outside
    # the user keeps the version of the window
    session.keep_mine()
    assert session.changed_outside() == [] and session.is_dirty
    session.save()
    assert loads.read_bytes() == LOADS.replace(b"kw=100", b"kw=111") and not session.is_dirty

    # writing the same bytes again (a sync program, a copy) is no change
    loads.write_bytes(loads.read_bytes())
    assert session.changed_outside() == []
    # a file that is gone is one
    loads.unlink()
    assert len(session.changed_outside()) == 1
    session.keep_mine()
    session.save()
    assert loads.is_file()


# ----------------------------------------------------------- the engine stops
def _crash_at(session, monkeypatch, method, when=lambda *a: True):
    """The engine process dies while it runs ``method``."""
    engine = session.engine
    call = engine.call

    def broken(m, *args, **kw):
        if m == method and when(*args):
            engine.kill()
        return call(m, *args, **kw)

    monkeypatch.setattr(engine, "call", broken)


def _fast(session):
    """An edit of the incremental path."""
    session.fastpath = session.fastpath | {("line", "length")}
    return SetProperty("Line", "l1", "length", "7")


@pytest.mark.parametrize("path", ["incremental", "rebuild", "verify"])
def test_crash_in_an_edit(session, files, monkeypatch, path):
    master, _loads = files
    if path == "rebuild":
        edit = Create("Load", "c", (("bus1", "b"),))
        monkeypatch.setattr(session, "_build", lambda: (_ for _ in ()).throw(EngineCrashed("test")))
    else:
        edit = _fast(session)
        _crash_at(session, monkeypatch, "command" if path == "incremental" else "object_properties")
    try:
        r = session.apply(edit)
        taken = r.ok
    except EngineCrashed:
        taken = False
    monkeypatch.undo()
    # either all of it or none: the text, the history and the engine agree
    assert (_text(session, master) != MASTER) == taken == bool(session.undo_stack)
    assert session.property_value("Line", "l1", "length") == ("7" if taken and path != "rebuild" else "1")
    assert session.check_consistency() == []
    # and the work goes on
    assert session.apply(SetProperty("Line", "l1", "length", "3")).ok
    assert session.undo()
    assert session.check_consistency() == []


@pytest.mark.parametrize("forward", [False, True])
@pytest.mark.parametrize("build", [False, True])
def test_crash_in_undo_and_redo(session, files, monkeypatch, forward, build):
    master, _loads = files
    first = SetProperty("Line", "l1", "length", "5") if build else _fast(session)
    assert session.apply(first).ok
    after = _text(session, master)
    if forward:
        session.undo()
    before = _text(session, master)
    depth = len(session.undo_stack), len(session.redo_stack)
    if build:
        session.incremental_enabled = False
        session.undo_stack and setattr(session.undo_stack[-1], "incremental", None)
        session.redo_stack and setattr(session.redo_stack[-1], "incremental", None)
        monkeypatch.setattr(session, "_build", lambda: (_ for _ in ()).throw(EngineCrashed("test")))
    else:
        _crash_at(session, monkeypatch, "command")
    try:
        done = session.redo() if forward else session.undo()
    except EngineCrashed:
        done = False
    monkeypatch.undo()
    now = len(session.undo_stack), len(session.redo_stack)
    if done:
        assert _text(session, master) == (after if forward else MASTER) and now != depth
    else:
        assert _text(session, master) == before and now == depth
    assert session.check_consistency() == []


def test_dead_engine_comes_back(session, files):
    """Reading a value after the engine stopped by itself starts another with the same text."""
    assert session.apply(SetProperty("Line", "l1", "length", "4")).ok
    session.engine.kill()
    assert session.property_value("Line", "l1", "length") == "4"
    assert session.check_consistency() == []


# ------------------------------------------------------------------ saving
def test_a_failed_save_leaves_everything_to_try_again(session, files, monkeypatch):
    import os

    master, loads = files
    assert session.apply(SetProperty("Line", "l1", "length", "4")).ok
    assert session.apply(SetProperty("Load", "a", "kw", "111")).ok
    replace = os.replace

    def refuse(a, b):
        if str(b).lower().endswith("loads.dss"):
            raise PermissionError(13, "in use by another program", str(b))
        replace(a, b)

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(PermissionError):
        session.save()
    assert session.is_dirty and loads.read_bytes() == LOADS
    assert sorted(p.name for p in master.parent.iterdir()) == ["loads.dss", "m.dss"]       # no temporary file left
    monkeypatch.undo()
    session.save()
    assert not session.is_dirty and b"kw=111" in loads.read_bytes() and b"length=4" in master.read_bytes()


# ---------------------------------------------------------------- recovery
def test_recovery_copy(session, files, schema, pool):
    master, loads = files
    assert session.unsaved() is None
    assert session.apply(SetProperty("Load", "a", "kw", "111")).ok
    assert session.apply(Create("Line", "l2", (("bus1", "b"), ("bus2", "c"))), layout={"c": (3.0, 4.0)}).ok
    copy = session.unsaved()

    # the program stopped; the circuit is opened again as it was saved
    s = ProjectSession(master, schema, pool)
    s.open()
    try:
        assert "l2" not in s.objects["Line"] and s.layout == {}
        r = s.restore(copy)
        assert r.ok and "l2" in s.objects["Line"] and s.layout["c"] == (3.0, 4.0) and s.is_dirty
        assert {k: v for k, v in s.buffers.items()} == session.buffers
        assert s.check_consistency() == []
        assert s.undo() and not s.is_dirty                       # one step
        s.redo()
        s.save()
        assert s.unsaved() is None and b"kw=111" in loads.read_bytes()
    finally:
        s.close()


@pytest.mark.parametrize("gone", [False, True])
def test_recovery_of_a_file_the_saved_circuit_does_not_read(session, files, schema, pool, gone):
    """Its Redirect was not saved; and it may not be there any more."""
    from dssdraw.project.planner import RawText

    master, _loads = files
    extra = master.with_name("extra.dss")
    extra.write_bytes(b"new load.z bus1=b kv=12.47 kw=5\n")
    assert session.apply(RawText(str(master), len(MASTER), len(MASTER), b"redirect extra.dss\n")).ok
    assert session.apply(SetProperty("Load", "z", "kw", "6")).ok
    copy = session.unsaved()
    if gone:
        extra.unlink()
    s = ProjectSession(master, schema, pool)
    s.open()
    try:
        assert s.restore(copy).ok and s.property_value("Load", "z", "kw") == "6"
        assert s.check_consistency() == []
        s.save()
        assert b"kw=6" in extra.read_bytes()
    finally:
        s.close()
