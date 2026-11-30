import os
import time

import pytest

from dssdraw.engine import EngineCrashed, RemoteError
from dssdraw.engine import registry


def test_worker_starts_with_official_engine(engines):
    e = engines()
    assert e.call("ping") == "pong"
    assert "Version 11." in e.info["version"] or "Version" in e.info["version"]
    assert len(e.info["dll_sha256"]) == 64
    assert e.pid != os.getpid()


def test_gui_process_cwd_is_isolated(engines, tmp_path):
    before = os.getcwd()
    e = engines()
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "m.dss").write_text("clear\nnew circuit.t\n")
    assert e.call("compile_native", str(sub / "m.dss"))[0] == 0
    assert os.path.samefile(e.call("getcwd"), sub)      # Compile changed the *worker* cwd
    assert os.getcwd() == before                          # ...not ours


def test_errors_are_reported_not_raised(engines):
    e = engines()
    r = e.call("command", "foo bar")
    assert r.error_code == 301          # no circuit yet: "You must create a new circuit..."
    e.call("command", "new circuit.t")
    r = e.call("command", "foo bar")
    assert r.error_code == 302 and "Unknown Command" in r.error_text
    assert e.call("command", "clear").error_code == 0


def test_unknown_rpc_is_rejected(engines):
    e = engines()
    with pytest.raises(RemoteError):
        e.call("__init__")


def test_kill_fails_pending_calls_and_restores_registry(engines, tmp_path):
    snap = registry.snapshot()
    e = engines()
    # Make the engine write its registry state (LastFile/DataPath) on a compile.
    (tmp_path / "m.dss").write_text("clear\nnew circuit.t\n")
    e.call("compile_native", str(tmp_path / "m.dss"))
    e.kill()
    assert not e.alive
    with pytest.raises(EngineCrashed):
        e.call("ping", timeout=5)
    assert registry.snapshot() == snap


def test_clean_close_restores_registry(engines, tmp_path):
    snap = registry.snapshot()
    e = engines()
    (tmp_path / "m.dss").write_text("clear\nnew circuit.t\n")
    e.call("compile_native", str(tmp_path / "m.dss"))
    e.close()
    deadline = time.time() + 5
    while registry.snapshot() != snap and time.time() < deadline:
        time.sleep(0.05)
    assert registry.snapshot() == snap


def test_workers_never_write_the_registry(engines, tmp_path, monkeypatch):
    """Even with the guard disabled, workers must not leak engine settings
    (they exit without DLL finalization, which is where the engine writes)."""
    from dssdraw.engine.registry import RegistryGuard

    monkeypatch.setattr(RegistryGuard, "restore", classmethod(lambda cls: None))
    snap = registry.snapshot()
    (tmp_path / "m.dss").write_text("clear\nnew circuit.t\n")
    a, b = engines(), engines()
    a.call("compile_native", str(tmp_path / "m.dss"))
    b.call("replay", str(tmp_path / "m.dss"))
    a.close()
    b.kill()
    assert registry.snapshot() == snap


def test_hang_watchdog_reports_and_kills():
    from dssdraw.engine import EngineProcess

    e = EngineProcess(role="hang", statement_timeout=0.5)
    try:
        with pytest.raises(EngineCrashed, match="hang"):
            e.call("debug_block", 30.0, timeout=60)     # simulates a DLL call that never returns
        assert not e.alive and "debug_block" in e.last_hang
    finally:
        e.close()


def test_native_tokenizer(engines):
    e = engines()
    toks = e.call("tokenize", ['bus1=a.1.2 b.3 phases=2 rmatrix=[1 | 2 3] length=(1 3600 /) units="km" !c'])
    assert toks == [[("bus1", "a.1.2"), ("", "b.3"), ("phases", "2"), ("rmatrix", "1 | 2 3"),
                     ("length", "1 3600 /"), ("units", "km")]]
