"""M7: studies and results.

Done-criterion: the project edited in dssdraw, solved on dssdraw's Study
engine, gives exactly what the official OpenDSScmd.exe gives on the saved
files (identical exported results)."""

from __future__ import annotations

import csv
import os
import subprocess
from pathlib import Path

import numpy as np
import pytest

from dssdraw.engine import EngineCrashed, Profile, registry
from dssdraw.engine.pool import EnginePool
from dssdraw.project.planner import SetProperty
from dssdraw.project.session import ProjectSession
from dssdraw.schema.infer import array_guard
from dssdraw.schema.registry import load_schema
from dssdraw.sim.studies import MODES, StudySpec, defaults, mode_word

from conftest import DAILY

pytestmark = pytest.mark.compat

OPENDSSCMD = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "OpenDSS" / "x64" / "OpenDSScmd.exe"


@pytest.fixture(scope="module")
def pool():
    p = EnginePool(spares=2, statement_timeout=20.0, long_timeout=240.0)
    yield p
    p.close()


def run_opendsscmd(master: Path, commands: list[str]) -> subprocess.CompletedProcess:
    """Run the official console executable (commands on stdin); its registry
    writes are undone afterwards."""
    script = f'compile "{master}"\n' + "\n".join(commands) + "\nexit\n"
    snap = registry.snapshot()
    try:
        return subprocess.run([str(OPENDSSCMD)], input=script, capture_output=True, text=True, timeout=300,
                              cwd=str(master.parent))
    finally:
        registry.restore(snap)


def read_export(path: Path) -> dict[str, float]:
    """'bus.node' -> pu from an OpenDSS 'Export Voltages' CSV (groups of node, magnitude, angle, pu)."""
    out = {}
    with open(path, newline="") as f:
        rows = list(csv.reader(f))
    for row in rows[1:]:
        if not row:
            continue
        bus = row[0].strip().strip('"').lower()
        vals = [x.strip() for x in row[2:]]
        for k in range(0, len(vals) - 3, 4):
            if vals[k] and vals[k] != "0":
                out[f"{bus}.{int(float(vals[k]))}"] = float(vals[k + 3])
    return out


@pytest.mark.skipif(not OPENDSSCMD.is_file(), reason="official OpenDSScmd.exe not installed")
@pytest.mark.parametrize("key", ["ieee13", "ieee34_mod1", "ieee123"])
def test_edited_project_matches_official_opendsscmd(pool, case_copy, key):
    master = case_copy(key)
    schema = load_schema()
    s = ProjectSession(master, schema, pool)
    s.open()
    try:
        loads = s.objects.get("Load", [])
        lines = s.objects.get("Line", [])
        edits = [SetProperty("Load", loads[0], "kW", "123.4", force=True),
                 SetProperty("Line", lines[len(lines) // 2], "length", "0.75", force=True)]
        assert s.apply(edits).ok
        # dssdraw's Study engine on the *unsaved* edited document
        ours_csv = master.parent / "dssdraw_v.csv"
        st = pool.acquire("study")
        try:
            rep = st.call("replay", str(master), Profile.FAITHFUL, array_guard(schema), s.overlay())
            assert not rep.aborted
            assert st.call("command", "solve").error_code == 0
            res = st.call("solution_results", ("Line.",))
            assert st.call("command", f'export voltages "{ours_csv}"').error_code == 0
        finally:
            st.close()
        # the saved project in the official console executable
        s.save()
        cmd_csv = master.parent / "opendsscmd_v.csv"
        p = run_opendsscmd(master, ["solve", f'export voltages "{cmd_csv}"'])
        assert cmd_csv.is_file(), p.stdout[-800:]
    finally:
        s.close()
    assert ours_csv.read_bytes() == cmd_csv.read_bytes()       # identical exported results
    # full-precision values used by the UI agree with the export (5 printed decimals)
    exp = read_export(cmd_csv)
    vpu = dict(zip((n.lower() for n in res["node_names"]), res["node_vpu"].tolist()))
    common = set(exp) & set(vpu)
    assert len(common) >= 0.9 * len(exp)
    worst = max(abs(vpu[n] - exp[n]) for n in common)
    assert worst < 6e-5, worst


def _study(engine, spec: StudySpec) -> tuple[list, dict]:
    errs = [r for r in (engine.call("command", c) for c in spec.commands()) if r.error_code]
    what = ("elements", "sequence", "meters", "monitors", "profile") + (("faults",) if spec.mode == "faultstudy" else ())
    res = engine.call("solution_results", ("Line.", "Transformer."))
    res.update(engine.call("study_results", what, ("Line.", "Transformer.")))
    return errs, res




def test_daily_monitors_meters_profile(pool, tmp_path):
    (tmp_path / "d.dss").write_bytes(DAILY)
    e = pool.acquire("study")
    try:
        assert e.call("compile_native", str(tmp_path / "d.dss"))[0] == 0
        errs, res = _study(e, StudySpec("daily", number=24, stepsize="1h"))
        assert not errs
        mon = res["monitors"]["m1"]
        assert len(mon["hours"]) == 24 and len(mon["channels"]) >= 2
        assert np.argmax(mon["channels"][0]) in (16, 17)            # the shape's peak hours
        regs = res["meters"]["register_names"]
        kwh = res["meters"]["meters"]["em"][regs.index(next(r for r in regs if r.lower().startswith("kwh")))]
        assert kwh > 0
        assert np.any(np.asarray(res["profile"][1]["dist"]) > 0)    # distances exist with a meter
        assert res["elements"]["names"] and res["sequence"]["names"]
        # the mode Time leaves what the monitors recorded in their memory: it is there too, and only once
        errs, res = _study(e, StudySpec("Time", number=5, stepsize="1h"))
        first = res["monitors"]["m1"]
        assert not errs and len(first["hours"]) == first["samples"] == 5 and np.all(np.diff(first["hours"]) == pytest.approx(1))
        again = e.call("study_results", ("monitors",))["monitors"]["m1"]
        assert np.array_equal(again["hours"], first["hours"]) and np.array_equal(again["channels"], first["channels"])
    finally:
        e.close()


def test_faultstudy_and_harmonics(pool, case_copy):
    master = case_copy("ieee13")
    e = pool.acquire("study")
    try:
        assert e.call("compile_native", str(master))[0] == 0
        errs, res = _study(e, StudySpec("faultstudy"))
        assert not errs
        isc = dict(zip((n.lower() for n in res["faults"]["names"]), res["faults"]["isc"]))
        assert max(isc["sourcebus"]) > max(isc["675"]) > 0           # fault level falls along the feeder
        errs, res = _study(e, StudySpec("harmonic"))
        assert not errs
    finally:
        e.close()


def test_the_modes_and_their_defaults_are_the_ones_of_the_engine(pool, tmp_path):
    """What the Simulation tab shows in grey is what the engine will use."""
    (tmp_path / "d.dss").write_bytes(DAILY)
    e = pool.acquire("study")
    try:
        assert e.call("compile_native", str(tmp_path / "d.dss"))[0] == 0
        for word, (number, step) in MODES.items():
            e.call("command", "set mode=snapshot number=7 stepsize=77s")       # (as a script may leave them)
            e.call("command", "solve")                                         # some modes ask for a power flow
            e.call("command", "set number=7")
            assert e.call("command", f"set mode={word}").error_code == 0
            said, n, h = (e.call("command", f"get {what}").result for what in ("mode", "number", "stepsize"))
            assert mode_word(said) == word, (word, said)
            assert number is None or int(n) == defaults(word, "7")[0], (word, n)
            assert step is None or float(h) == pytest.approx(step), (word, h)
        assert defaults("DutyCycle", "1") == (100, 1) and defaults("Daily", "7") == (24, 3600)
        # the three Monte Carlo modes are different ones, and each of them runs
        kw = {}
        for word in ("M1", "M2", "M3"):
            errs, res = _study(e, StudySpec(word, number=3))
            assert not errs and res["converged"], word
            kw[word] = e.call("command", "get mode").result.lower()
        assert len(set(kw.values())) == 3
    finally:
        e.close()


def test_cancel_kills_only_the_study(pool, case_copy):
    master = case_copy("ieee123")
    e = pool.acquire("study")
    assert e.call("compile_native", str(master))[0] == 0
    fut = e.submit("commands", [c for c in StudySpec("yearly", number=8760 * 20, stepsize="1h").commands()])
    import time

    time.sleep(1.0)
    e.kill()                                                         # what "Cancel study" does
    with pytest.raises(EngineCrashed):
        fut.result(timeout=30)
    fresh = pool.acquire("study")                                     # a new study engine just works
    try:
        assert fresh.call("compile_native", str(master))[0] == 0
        assert fresh.call("command", "solve").error_code == 0
    finally:
        fresh.close()
