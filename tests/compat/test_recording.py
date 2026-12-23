"""The instants that the recording engine gives are those of the calculation, and it does not change it."""

from __future__ import annotations

import re

import numpy as np
import pytest

from dssdraw.results.quantities import BUS, QUANTITIES, Values
from dssdraw.schema.model import PC, PD, SOURCE
from dssdraw.schema.registry import load_schema
from test_quantities import MIXED

pytestmark = pytest.mark.compat

# the mixed circuit along a day: with sun, a battery, a regulator and a capacitor that switch
SHAPES = """new loadshape.day npts=24 interval=1 mult=[0.3 0.3 0.3 0.3 0.35 0.4 0.5 0.6 0.7 0.8 0.85 0.9 0.9 0.85 0.85 0.9 1 1 0.95 0.9 0.8 0.6 0.45 0.35]
new loadshape.sun npts=24 interval=1 mult=[0 0 0 0 0 0 0.1 0.3 0.5 0.7 0.9 1 1 0.95 0.8 0.6 0.4 0.2 0 0 0 0 0 0]
new loadshape.battery npts=24 interval=1 mult=[-1 -1 -1 -1 0 0 0 0 0 0 -0.5 -1 -1 0 0 0 1 1 1 1 0 0 0 0]
"""
CONTROLS = """new regcontrol.r transformer=sub winding=2 vreg=122 band=2 ptratio=20 ctprim=700
new capcontrol.c element=line.rotated capacitor=steps type=time onsetting=8 offsetting=20
new energymeter.m element=line.four
"""
_IN_TIME = {"load": "day", "generator": "day", "pvsystem": "sun", "storage": "battery"}
A_DAY = re.sub(r"(?m)^new (load|generator|pvsystem|storage)\..*$",
               lambda m: m[0] + "".join(f" {mode}={_IN_TIME[m[1]]}" for mode in ("daily", "yearly", "duty")) + (
                   " dispmode=follow" if m[1] == "storage" else ""), MIXED)
A_DAY = A_DAY.replace("new autotrans", SHAPES + "new autotrans", 1).replace("set voltagebases", CONTROLS + "set voltagebases", 1)
STEP_BY_STEP = 1e-6                          # the monitors have 7 figures


def _classes() -> tuple[tuple[str, ...], tuple[str, ...]]:
    of = load_schema().classes.values()
    return tuple(f"{c.name}." for c in of if c.category == PD), tuple(f"{c.name}." for c in of if c.category in (PC, SOURCE))


def _now(e) -> dict:
    return e.call("study_results", ("values",), *_classes())["values"]


def _run(e, *lines: str) -> None:
    for line in lines:
        r = e.call("command", line)
        assert not r.error_code, f"{line}: {r.error_text}"


@pytest.fixture
def built(request, engines, tmp_path):
    """Makes fresh engines with a circuit."""
    if request.param.startswith("mixed"):
        master = tmp_path / "mixed.dss"
        master.write_text(A_DAY + {"mixed": "", "mixed, solved": "solve\n", "mixed, a day": "set mode=daily number=9\nsolve\n"}[request.param])
    else:
        master = request.getfixturevalue("case_copy")(request.param)

    def build(e=None):
        e = e or engines()
        assert e.call("compile_native", str(master)) == (0, "")
        return e

    return build


@pytest.mark.parametrize("built", ["mixed", "ieee13", "ieee123"], indirect=True)
def test_each_hour_is_the_one_calculated_alone(built):
    recorder, other = built(), built()
    recorder.call("record", "start", *_classes())
    _run(recorder, "solve", "set mode=daily number=24 stepsize=1h loadmult=0.7")
    recorder.call("record", "again")                                      # what the first solution gave is forgotten
    _run(recorder, "solve")
    got = recorder.call("record", "read")
    assert got["at"].tolist() == [[h, 0.0] for h in range(1, 25)]

    _run(other, "solve", "set mode=daily number=1 stepsize=1h loadmult=0.7")
    seen, stored = {"tap": set(), "steps": set(), "kWh": set()}, None
    for k in range(24):
        _run(other, "solve")
        now, then = _now(other), recorder.call("record", "instant", k)
        assert now["names"] == got["last"]["names"] and now["node_names"] == got["last"]["node_names"]
        count = now["shape"][:, 0] * now["shape"][:, 1]
        first = np.concatenate(([0], np.cumsum(count)))[:-1]
        largest = lambda x: np.repeat(np.maximum.reduceat(np.abs(x), first), count) + 1e-3       # of each element
        for x in ("v", "i"):
            assert np.max(np.abs(then[x] - now[x]) / largest(now[x])) < STEP_BY_STEP, (k, x)
        assert np.max(np.abs(then["node_v"] - now["node_v"]) / np.abs(now["node_v"])) < STEP_BY_STEP
        shunts = [len(b) < 2 for b in now["buses"]]                       # (their losses are what they take)
        there = np.isfinite(now["losses"]) & ~np.array(shunts)
        assert np.max(np.abs(then["losses"] - now["losses"])[there] / (np.abs(now["losses"])[there] + 1)) < STEP_BY_STEP
        assert then["taps"].keys() == now["taps"].keys() and then["steps"].keys() == now["steps"].keys()
        for r, x in now["taps"].items():
            assert then["taps"][r] == pytest.approx(x[:, 0], abs=1e-6)
            if now["names"][r] == "Transformer.sub":
                seen["tap"].add(round(float(x[1, 0]), 5))
        for r, x in now["steps"].items():
            assert then["steps"][r].tolist() == x.tolist()
            if now["names"][r] == "Capacitor.steps":
                seen["steps"].add(tuple(x.tolist()))
        assert then["variables"].keys() == now["variables"].keys()
        for r, (names, x) in now["variables"].items():
            mine = dict(zip(names, then["variables"][r].tolist()))
            if now["names"][r].lower().startswith("storage."):
                # now it has what the hour left in it: the one that was recorded is what it began with
                assert stored is None or mine["kWh"] == pytest.approx(stored, abs=1e-4)
                stored = dict(zip(names, x.tolist()))["kWh"]
                seen["kWh"].add(round(stored, 3))
            else:
                assert list(mine.values()) == pytest.approx(x.tolist(), rel=1e-6, abs=1e-6)
    if "Storage.s" in now["names"]:                                       # (so it was worth looking)
        assert min(map(len, seen.values())) > 1, seen


@pytest.mark.parametrize("built", ["mixed"], indirect=True)
def test_an_element_in_time_and_all_of_them_in_an_instant(built):
    """They are the same numbers, for every quantity, element and terminal; and the last ones have all their digits."""
    e = built()
    e.call("record", "start", *_classes())
    _run(e, "set mode=daily number=24", "solve")
    v = Values(e.call("record", "read")["last"])
    hours = [0, 9, 17, 23]
    instants = {h: v.at(e.call("record", "instant", h)) for h in hours}
    assert (instants[23].v == v.v).all() and (instants[23].i == v.i).all() and not (instants[9].v == v.v).all()
    seen = set()
    for row, name in enumerate(v.names):
        raw = e.call("record", *v.place(row))
        assert (raw["v"][-1] == v.v[v.start[row]:v.start[row + 1]]).all()
        for q in v.quantities([row]):
            for t in v.terminals(row, q) or v.ends[row][:1] or [0]:
                s = v.in_time(q, row, t, raw)
                assert s.data.shape[0] == 24 and len(s.titles) == s.data.shape[1]
                for h in hours:
                    one = instants[h].sheet(q, [row], t)
                    mine = dict(zip(s.titles, s.data[h].tolist()))
                    assert set(one.titles) <= set(mine), (name, q.title)
                    for title, x in zip(one.titles, one.data[0].tolist()):
                        assert mine[title] == pytest.approx(x, rel=1e-9, abs=1e-9, nan_ok=True), (name, q.title, title, h)
            seen.add(q.title)
    assert {q.title for q in QUANTITIES} <= seen and {"Irradiance", "kWh"} <= seen
    assert v.place(v.index["bus.sv"])[0] == "nodes" and v.names[-1].startswith(BUS)


MODES = {"daily": ["set mode=daily number=24", "solve"], "twice": ["set mode=daily number=24", "solve", "solve"],
         "load": ["set mode=daily number=24", "solve", "set loadmult=0.9", "solve"], "yearly": ["set mode=yearly number=60", "solve"],
         "peakday": ["set mode=peakday", "solve"], "duty": ["set mode=dutycycle number=40 stepsize=30", "solve"],
         "time": ["set mode=time number=5 stepsize=1h", "solve"], "dynamic": ["solve", "set mode=dynamic number=30 stepsize=0.001", "solve"],
         "harmonic": ["solve", "set mode=harmonic", "solve"], "from the script": ["set mode=harmonic", "solve"],
         "duration": ["set mode=ld1 ldcurve=default", "solve"]}
COUNT = {"daily": 24, "twice": 24, "load": 24, "yearly": 60, "peakday": 24, "duty": 40, "time": 5, "dynamic": 30}


@pytest.mark.parametrize("built", ["mixed", "mixed, solved", "mixed, a day", "ieee13", "ieee123"], indirect=True)
def test_it_does_not_change_the_calculation(built):
    """Bit by bit the same results, and registers of the energy meters, in every mode; also when the script has already
    solved the circuit, with the loads as they were at another time."""
    plain, recorder = built(), built()
    for mode, lines in MODES.items():
        for e in (plain, recorder):
            built(e)
            if mode == "from the script":                                 # solved already when the monitors are made
                _run(e, "solve")
        recorder.call("record", "start", *_classes())
        for k, line in enumerate(lines):
            if k == len(lines) - 1:
                recorder.call("record", "again")
            a, b = plain.call("command", line), recorder.call("command", line)
            assert (a.error_code, a.error_text) == (b.error_code, b.error_text), (mode, line)
        one, two = (e.call("solution_results", _classes()[0]) for e in (plain, recorder))
        for what, x in one.items():
            assert x.tobytes() == two[what].tobytes() if isinstance(x, np.ndarray) else x == two[what], (mode, what)
        one, two = (e.call("study_results", ("meters",))["meters"] for e in (plain, recorder))
        assert repr(one) == repr(two), mode
        at = recorder.call("record", "read")["at"]
        assert len(at) == COUNT.get(mode, len(at)) and len(at) > 1, mode
        if "harmonic" in lines[-2]:
            assert at[0].tolist() == [60, 1] and (np.diff(at[:, 0]) > 0).all()


@pytest.mark.parametrize("built", ["mixed"], indirect=True)
def test_a_calculation_that_ends_with_an_error(built):
    """The controls do not agree in the hour 31: the instants until it are there."""
    e = built()
    e.call("record", "start", *_classes())
    _run(e, "set mode=daily number=24", "solve", "set loadmult=0.6")
    e.call("record", "again")
    assert e.call("command", "solve").error_code
    got = e.call("record", "read")
    n = len(got["at"])
    assert got["at"][:, 0].tolist() == list(range(25, 32))
    v = Values(got["last"])
    last, before = (v.at(e.call("record", "instant", k)) for k in (n - 1, n - 2))
    raw = e.call("record", *v.place(v.index["line.four"]))
    where = slice(v.start[v.index["line.four"]], v.start[v.index["line.four"] + 1])
    assert np.allclose(raw["i"][-1], last.i[where], rtol=1e-9) and np.allclose(raw["i"][-2], before.i[where], rtol=1e-9)
