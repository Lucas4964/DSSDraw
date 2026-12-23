"""The Elements tab: its numbers are those OpenDSS writes in its own reports."""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pytest

from dssdraw.results.quantities import BUS, NEUTRAL, QUANTITIES, TOTAL, Values
from dssdraw.schema.model import PC, PD, SOURCE
from dssdraw.schema.registry import load_schema

pytestmark = pytest.mark.compat

# what the IEEE circuits do not have: an autotransformer, transformers fed from the right or with a centre tap,
# lines of four and two wires, phases in another order, two conductors at one node, elements in series, a neutral
# with a resistance, a delta, a capacitor with steps, generation, an element that is off and an open phase
MIXED = """clear
new circuit.t basekv=69 phases=3 bus1=src pu=1.02
new autotrans.a3 phases=3 windings=3 buses=[src mid ter] conns=[series wye delta] kvs=[69 34.5 13.8] kvas=[30000 30000 10000] xhx=5 xht=8 xxt=4 wdg=2 tap=1.0125 maxtap=1.15 mintap=0.85 numtaps=24
new load.m bus1=mid phases=3 kv=34.5 kw=9000 pf=0.95
new load.t bus1=ter phases=3 conn=delta kv=13.8 kw=2000 pf=0.95
new load.t1 bus1=ter.1.2 phases=1 kv=13.8 kw=700 pf=0.95
new line.twice bus1=mid.2.3 bus2=far.2.3 phases=3 length=1 units=km
new load.f bus1=far.3 phases=1 kv=19.9 kw=500
new transformer.reversed phases=1 windings=2 buses=[mid.1.0 sv.0.1] kvs=[19.9 0.24] kvas=[100 100]
new load.sv bus1=sv.1 phases=1 kv=0.24 kw=50
new transformer.centre phases=1 windings=3 buses=[mid.2 ct.1.0 ct.0.2] kvs=[19.9 0.12 0.12] kvas=[50 50 50] xhl=2 xht=2 xlt=1.5
new load.house bus1=ct.1.2 phases=1 kv=0.24 kw=20
new load.lamp bus1=ct.1 phases=1 kv=0.12 kw=3
new transformer.sub phases=3 windings=2 buses=[mid lv.1.2.3.4] conns=[delta wye] kvs=[34.5 4.16] kvas=[5000 5000] wdg=2 tap=1.025 maxtap=1.15 mintap=0.85 numtaps=16
new reactor.ground bus1=lv.4 bus2=lv.0 phases=1 r=2 x=0
new line.four bus1=lv.1.2.3.4 bus2=b4.1.2.3.4 phases=4 length=1 units=km rmatrix=[0.3|0.1 0.3|0.1 0.1 0.3|0.1 0.1 0.1 0.6] xmatrix=[0.6|0.2 0.6|0.2 0.2 0.6|0.2 0.2 0.2 0.8] cmatrix=[1|0 1|0 0 1|0 0 0 1]
new line.two bus1=lv.1.4 bus2=b2.1.4 phases=2 length=1 units=km
new load.n bus1=b4.1.2.3.4 phases=3 conn=wye kv=4.16 kw=900 pf=0.9
new load.a bus1=b4.1.4 phases=1 kv=2.4 kw=150 pf=0.9
new load.a2 bus1=b2.1.4 phases=1 kv=2.4 kw=40 pf=0.9
new line.swapped bus1=lv.1.3.2 bus2=b3.1.3.2 phases=3 length=1 units=km
new line.rotated bus1=lv.2.3.1 bus2=b5.2.3.1 phases=3 length=1 units=km
new reactor.series bus1=b5 bus2=b6 phases=3 r=0.01 x=0.1
new capacitor.series bus1=b6 bus2=b7 phases=3 kv=4.16 kvar=90000
new capacitor.steps bus1=b7 phases=3 kv=4.16 kvar=[100 200 100] numsteps=3 states=[1 0 1]
new capacitor.delta bus1=b7 phases=3 conn=delta kv=4.16 kvar=60
new reactor.shunt bus1=b7 phases=3 kv=4.16 kvar=50
new load.end bus1=b7.2 phases=1 kv=2.4 kw=80
new load.delta bus1=b7 phases=3 conn=delta kv=4.16 kw=100
new generator.g bus1=b7 phases=3 kv=4.16 kw=350 pf=0.95 model=1
new generator.g1 bus1=b3.3 phases=1 kv=2.4 kw=30 pf=1 model=1
new pvsystem.p bus1=b3 phases=3 kv=4.16 kva=400 pmpp=400 irradiance=0.8
new storage.s bus1=b3 phases=3 kv=4.16 kwrated=20 kwhrated=50 state=discharging
new indmach012.m bus1=b3 phases=3 kv=4.16 kva=100 kw=50 conn=delta
new isource.i bus1=b7.1 phases=1 amps=2
new line.off bus1=b7 bus2=b8 phases=3 length=1 units=km enabled=no
new line.switch bus1=b7 bus2=b9 phases=3 switch=yes
new line.last bus1=b9 bus2=b10 phases=3 length=2 units=km
set voltagebases=[69 34.5 13.8 4.16 0.24 0.4157]
calcv
open line.switch 1 2
"""
LETTERS = {1: "A", 2: "B", 3: "C", NEUTRAL: "N"}
Q = {q.title: q for q in QUANTITIES}


def _values(e) -> Values:
    classes = load_schema().classes.values()
    pd, others = (tuple(f"{c.name}." for c in classes if c.category in which) for which in ((PD,), (PC, SOURCE)))
    return Values(e.call("study_results", ("values",), pd, others)["values"])


def _report(e, what: str) -> list[list[str]]:
    """Of ``Export``, without the titles."""
    with open(Path(e.call("command", f"export {what}").result), newline="") as f:
        return [[x.strip().strip('"') for x in row] for row in csv.reader(f)][1:]


def _pairs(cells: list[str], polar: bool) -> np.ndarray:
    x = np.array([float(c) for c in cells if c]).reshape(-1, 2)
    return x[:, 0] * np.exp(1j * np.radians(x[:, 1])) if polar else x[:, 0] + 1j * x[:, 1]


def _row(v: Values, title: str, row: int, t: int = 0) -> dict[str, float]:
    s = v.sheet(Q[title], [row], t)
    return dict(zip(s.titles, s.data[0].tolist()))


def _complex(got: dict[str, float], name: str) -> complex:
    size, angle = got[name], got[name + " (°)"]
    return size if np.isnan(angle) else size * np.exp(1j * np.radians(angle))       # (next to nothing has no angle)


def _by_node(v: Values, row: int, conductors: np.ndarray):
    """(terminal, node -> what its conductors have together) of a report with a value for each conductor."""
    nt, nc, _phases = v.shape[row].tolist()
    nodes = v.nodes[v.start[row]:v.start[row + 1]].reshape(nt, nc)
    for t in v.ends[row]:
        found: dict[int, complex] = {}
        for node, x in zip(nodes[t].tolist(), conductors.reshape(-1, nc)[t]):
            if node > 0:
                found[node] = found.get(node, 0) + x
        yield t, {LETTERS[n]: x for n, x in found.items()}


@pytest.fixture
def solved(request, engines, tmp_path):
    e = engines()
    if request.param == "mixed":
        master = tmp_path / "mixed.dss"
        master.write_text(MIXED)
    else:
        master = request.getfixturevalue("case_copy")(request.param)
    assert e.call("compile_native", str(master)) == (0, "")
    assert e.call("command", "solve").error_code == 0
    return e, _values(e)


@pytest.mark.parametrize("solved", ["mixed", "ieee13", "ieee34_mod1", "ieee123"], indirect=True)
def test_the_same_numbers_as_the_reports_of_opendss(solved):
    e, v = solved
    checked = dict.fromkeys(("voltage", "current", "residual", "power", "losses", "phase losses", "sequence", "buses"), 0)
    row_of = {n: k for n, k in v.index.items() if not v.bus[k]}

    for name, _nt, _nc, *cells in _report(e, "elemvoltages"):
        row = row_of[name.lower()]
        nt, nc, _phases = v.shape[row].tolist()
        nodes = v.nodes[v.start[row]:v.start[row + 1]].reshape(nt, nc)
        volts = _pairs(cells, polar=True).reshape(nt, nc)
        for t in v.ends[row]:
            kv, line = _row(v, "Phase Voltage (kV)", row, t), _row(v, "Line Voltage (kV)", row, t)
            at = {LETTERS[n]: x for n, x in zip(nodes[t].tolist(), volts[t]) if n > 0}
            for phase, x in at.items():
                assert 1000 * _complex(kv, "V" + phase) == pytest.approx(x, abs=2e-4 * abs(x) + 1e-9)
            for a, b in ("AB", "BC", "CA"):
                assert (f"V{a}{b}" in line) == (a in at and b in at)
                if a in at and b in at:
                    assert 1000 * _complex(line, f"V{a}{b}") == pytest.approx(at[a] - at[b], abs=4e-4 * abs(at[a]))
            checked["voltage"] += 1

    amps = {}
    for name, *cells in _report(e, "currents"):
        row = row_of.get(name.lower())
        if row is None:
            continue
        nt, nc, _phases = v.shape[row].tolist()
        wide = _pairs(cells, polar=True)                       # as many conductors as the widest element, and the residual
        amps[row] = wide.reshape(-1, max(v.shape[~v.bus][:, 1]) + 1)[:nt]
        for t, at in _by_node(v, row, amps[row][:, :nc]):
            got, largest = _row(v, "Current (A)", row, t), np.abs(amps[row]).max()
            for phase, x in at.items():
                if phase != "N":                               # (IN has also what goes to the ground)
                    assert _complex(got, "I" + phase) == pytest.approx(x, abs=3e-4 * largest + 1e-6)
            if "I residual" in got:
                assert got["I residual"] == pytest.approx(abs(amps[row][t, -1]), abs=1e-5 * largest + 1e-6)
                checked["residual"] += 1
            checked["current"] += 1

    for name, nt, nc, _phases, *cells in _report(e, "p_byphase"):
        row = row_of[name.lower()]
        kva = _pairs(cells, polar=False)
        for t, at in _by_node(v, row, kva):
            p, q, s, f = (_row(v, title, row, t) for title in (
                "Active Power (kW)", "Reactive Power (kvar)", "Apparent Power (kVA)", "Power Factor"))
            for phase, x in at.items():
                assert complex(p["P" + phase], q["Q" + phase]) == pytest.approx(x, abs=0.003)
                assert _complex(s, "S" + phase) == pytest.approx(x, abs=0.003)
            if len(at) > 1:
                whole = sum(at.values())
                assert complex(p["P total"], q["Q total"]) == pytest.approx(whole, abs=0.01)
                assert _complex(s, "S total") == pytest.approx(whole, abs=0.01)
                if abs(whole) > 10:
                    assert abs(f["PF total"]) == pytest.approx(abs(whole.real) / abs(whole), abs=1e-3)
            checked["power"] += 1

    for name, watts, var, *_parts in _report(e, "losses"):
        row = row_of[name.lower()]
        if len(v.ends[row]) < 2:                               # nothing goes through it
            assert Q["Active Losses (kW)"] not in v.quantities([row])
            continue
        p, q = _row(v, "Active Losses (kW)", row), _row(v, "Reactive Losses (kvar)", row)
        scale = 1e-6 * max(abs(float(watts)), abs(float(var)), 1e-2)
        assert (p["Total"], q["Total"]) == pytest.approx((float(watts) / 1000, float(var) / 1000), abs=scale)
        if len(p) > 1:
            assert sum(p.values()) == pytest.approx(2 * p["Total"], abs=1e-6)        # those of the phases make the total
            checked["phase losses"] += 1
        else:
            assert v.wound[row] or len(set(v.nodes[v.start[row]:v.start[row + 1]].tolist()) - {0}) == 1
        checked["losses"] += 1

    summary = v.sheet(Q["Summary"], v.rows(""), many=True)
    at = {r: k for k, r in enumerate(v.rows(""))}
    for name, most, loading, _emergency, kw, kvar, *_more in _report(e, "capacity"):
        got = dict(zip(summary.titles, summary.data[at[row_of[name.lower()]]].tolist()))
        assert got["|I| max (A)"] == pytest.approx(float(most), rel=1e-5, abs=1e-5)
        assert got["Loading (%)"] == pytest.approx(float(loading), abs=0.006)
        assert (got["P (kW)"], got["Q (kvar)"]) == pytest.approx((float(kw), float(kvar)), rel=1e-4, abs=1e-3)

    for name, t, *cells in _report(e, "seqcurrents"):
        row, t = row_of[name.lower()], int(t) - 1
        nc, phases = v.shape[row][1:].tolist()
        if phases != 3 or v.nodes[v.start[row] + t * nc:][:3].tolist() != [1, 2, 3]:
            continue                                           # there OpenDSS takes the conductors as they come, not A, B and C
        one, _normal, _emergency, two, two_one, zero, zero_one, *_rest = map(float, cells)
        got, unbalance = _row(v, "Sequence Current (A)", row, t), _row(v, "Current Unbalance (%)", row, t)
        assert (got["I1"], got["I2"], got["I0"]) == pytest.approx((one, two, zero), abs=1e-5 * one + 1e-6)
        if one > 0.01:
            assert (unbalance["I2/I1"], unbalance["I0/I1"]) == pytest.approx((two_one, zero_one), rel=1e-3, abs=1e-3)
        checked["sequence"] += 1

    sequence = {row[0].lower(): [float(x) for x in row[1:]] for row in _report(e, "seqvoltages")}
    for name, _base, *cells in _report(e, "voltages"):
        row = v.index[f"{BUS}.{name}".lower()]
        kv, pu = _row(v, "Phase Voltage (kV)", row), _row(v, "Phase Voltage (pu)", row)
        for k in range(0, len(cells) - 3, 4):
            node, volts, angle, per_unit = (float(x) for x in cells[k:k + 4])
            if node:
                title = "V" + LETTERS[int(node)]
                assert 1000 * kv[title] == pytest.approx(volts, rel=1e-5) and pu[title] == pytest.approx(per_unit, rel=1e-4)
                assert (kv[title + " (°)"], pu[title + " (°)"]) == pytest.approx((angle, angle), abs=0.06)
        if {"VA", "VB", "VC"} <= set(kv):
            one, _pu, _kv, two, two_one, zero, zero_one, *_rest = sequence[name.lower()]
            got, unbalance = _row(v, "Sequence Voltage (kV)", row), _row(v, "Voltage Unbalance (%)", row)
            assert [1000 * got[x] for x in ("V1", "V2", "V0")] == pytest.approx([one, two, zero], abs=1e-5 * one)
            assert (unbalance["V2/V1"], unbalance["V0/V1"]) == pytest.approx((two_one, zero_one), abs=1e-3 * two_one + 1e-3)
        checked["buses"] += 1

    for name, _control, tap, _low, _high, _step, position, winding, *_rest in _report(e, "taps"):
        row, title = row_of[f"transformer.{name}".lower()], f"Winding {winding}"
        assert _row(v, "Tap (pu)", row)[title] == pytest.approx(float(tap), abs=1e-5)
        assert _row(v, "Tap Position", row)[title] == int(position)
    assert all(checked.values()), checked


@pytest.mark.parametrize("solved", ["mixed"], indirect=True)
def test_what_each_element_has(solved):
    _e, v = solved
    titles = lambda name: [q.title for q in v.quantities([v.index[name]])]
    columns = lambda name, title, t=0: list(_row(v, title, v.index[name], t))
    assert "line.off" not in v.index                                         # it is off: OpenDSS has nothing about it
    assert v.classes() == ["AutoTrans", "Bus", "Capacitor", "Generator", "IndMach012", "Isource", "Line", "Load", "PVSystem",
                           "Reactor", "Storage", "Transformer", "Vsource"]
    # a bus has voltages only; a load, no losses, limits or voltage drop; a bus with one phase, no pairs
    assert titles("bus.lv") == ["Phase Voltage (kV)", "Phase Voltage (pu)", "Line Voltage (kV)", "Line Voltage (pu)",
                                "Sequence Voltage (kV)", "Voltage Unbalance (%)"]
    assert titles("bus.sv") == ["Phase Voltage (kV)", "Phase Voltage (pu)"]
    assert not {"Losses (%)", "Voltage Drop (V)", "Loading (% of normal)", "Taps", "Steps"} & set(titles("load.n"))
    assert {"Losses (%)", "Voltage Drop (V)", "Loading (% of emergency)"} <= set(titles("line.four"))
    assert {"Tap (pu)", "Tap Position", "Losses (%)"} <= set(titles("transformer.sub")) and "Voltage Drop (V)" not in titles("transformer.sub")
    assert "Active Losses (kW)" not in titles("capacitor.steps") and "Active Losses (kW)" in titles("capacitor.series")
    # the angles come after all the magnitudes, in the same order
    assert columns("line.four", "Current (A)") == ["IA", "IB", "IC", "IN", "I residual"] + [
        "IA (°)", "IB (°)", "IC (°)", "IN (°)", "I residual (°)"]
    assert columns("line.twice", "Phase Voltage (kV)") == ["VB", "VC", "VB (°)", "VC (°)"]
    assert columns("bus.lv", "Phase Voltage (pu)")[:4] == ["VA", "VB", "VC", "VN"]
    # the neutral that goes to the ground; the spare conductor of a delta, and what has a single phase, have none
    assert "IN" in columns("load.m", "Current (A)") and "IN" in columns("transformer.sub", "Current (A)", 1)
    assert "IN" not in columns("transformer.sub", "Current (A)") and "IN" not in columns("load.end", "Current (A)")
    # a terminal that is only on the ground is not one to choose
    power = Q["Active Power (kW)"]
    assert v.terminals(v.index["line.four"], power) == [0, 1] and v.terminals(v.index["capacitor.steps"], power) == []
    assert v.terminals(v.index["autotrans.a3"], power) == [0, 1, 2] and v.terminals(v.index["load.n"], power) == []
    assert v.terminals(v.index["line.four"], Q["Losses (%)"]) == []
    # taps, steps and state variables, each one a quantity
    assert _row(v, "Tap (pu)", v.index["transformer.sub"]) == {"Winding 1": 1.0, "Winding 2": 1.025}
    assert _row(v, "Tap Position", v.index["transformer.sub"])["Winding 2"] == pytest.approx(0.025 / (0.3 / 16), abs=0.5)
    auto = _row(v, "Tap (pu)", v.index["autotrans.a3"])
    assert auto["Winding 2"] == pytest.approx(1.0125) and _row(v, "Tap Position", v.index["autotrans.a3"])["Winding 2"] == 1
    assert _row(v, "Steps", v.index["capacitor.steps"]) == {"Step 1": 1, "Step 2": 0, "Step 3": 1}
    variables = {q.title: q for q in v.quantities([v.index["pvsystem.p"]]) if q.group == "State variables"}
    s = v.sheet(variables["Irradiance"], [v.index["pvsystem.p"]])
    assert s.titles == ["Irradiance"] and s.data[0, 0] == pytest.approx(0.8)
    assert {"kWh", "State"} <= {q.title for q in v.quantities([v.index["storage.s"]])}
    # an open conductor has no current, and its phase falls to what the neighbours induce in it
    amps = _row(v, "Current (A)", v.index["line.switch"])
    assert amps["IB"] < 1e-6 < amps["IA"]
    drop, volts = _row(v, "Voltage Drop (V)", v.index["line.switch"]), [
        _row(v, "Phase Voltage (kV)", v.index["line.switch"], t) for t in (0, 1)]
    assert drop["B"] == pytest.approx(1000 * (volts[0]["VB"] - volts[1]["VB"])) and drop["B"] > 1000 > abs(drop["A"])


@pytest.mark.parametrize("solved", ["mixed"], indirect=True)
def test_a_table_of_many_elements(solved):
    _e, v = solved
    rows = v.rows("Line")
    assert [v.names[r] for r in rows] == ["Line.four", "Line.last", "Line.rotated", "Line.swapped", "Line.switch", "Line.twice", "Line.two"]
    for q in v.quantities(rows):
        whole = v.sheet(q, rows, many=True)
        assert whole.data.shape == (len(rows), len(whole.titles)) and set(q.columns.split()) <= set(whole.titles)
        for k, r in enumerate(rows):                                         # each row is the table of that element alone
            alone = v.sheet(q, [r])
            for title, x in zip(alone.titles, alone.data[0].tolist()):
                if title != "Max":
                    assert whole.data[k, whole.titles.index(title)] == pytest.approx(x, nan_ok=True), (q.title, title)
    # those of A, B and C are always there, and what an element does not have is empty
    s = v.sheet(Q["Phase Voltage (pu)"], v.rows("Transformer"), many=True)
    assert s.titles == ["VA", "VB", "VC", "VA (°)", "VB (°)", "VC (°)"] and s.places == [1, 2, 3] * 2 and s.angles == 3
    row = [v.names[r] for r in v.rows("Transformer")].index("Transformer.reversed")
    assert [bool(s.text(row, c)) for c in range(6)] == [True, False, False] * 2
    # of all the classes: no buses and no state variables
    everything = v.rows("")
    assert len(everything) == int((~v.bus).sum()) and not v.bus[everything].any()
    assert "State variables" not in {q.group for q in v.quantities(everything, every=True)}
    assert Q["Summary"] == v.quantities(everything, every=True)[0]
    assert TOTAL in v.sheet(Q["Active Power (kW)"], everything, many=True).places


def test_a_circuit_without_bases_or_given_by_its_positive_sequence(engines, tmp_path):
    """Without a voltage base there is nothing in pu.  By the positive sequence one phase stands for three: the total is of the three."""
    text = ("clear\nnew circuit.c basekv=12.47 phases=3\nnew line.l bus1=sourcebus bus2=b phases=3 length=1 units=km\n"
            "new load.a bus1=b phases=3 kv=12.47 kw=900 pf=0.9\n")
    (tmp_path / "a.dss").write_text(text + "solve\n")
    (tmp_path / "b.dss").write_text(text + "set voltagebases=[12.47]\ncalcv\nmakeposseq\nset cktmodel=positive\nsolve\n")
    e = engines()
    assert e.call("compile_native", str(tmp_path / "a.dss"))[0] == 0
    v = _values(e)
    s = v.sheet(Q["Phase Voltage (pu)"], [v.index["bus.b"]])
    assert [s.text(0, c) for c in range(6)] == [""] * 6 and _row(v, "Phase Voltage (kV)", v.index["bus.b"])["VA"] > 7
    assert e.call("compile_native", str(tmp_path / "b.dss"))[0] == 0
    v = _values(e)
    line = v.index["line.l"]
    of = lambda what: next(r[1:] for r in _report(e, what) if r[0].lower() == "line.l")
    _nt, _nc, _phases, kw, kvar, *_rest = of("p_byphase")
    _most, _normal, _emergency, all_kw, all_kvar, *_rest = of("capacity")
    assert _row(v, "Active Power (kW)", line) == pytest.approx({"PA": float(kw), "P total": float(all_kw)}, abs=0.002)
    assert _row(v, "Reactive Power (kvar)", line) == pytest.approx({"QA": float(kvar), "Q total": float(all_kvar)}, abs=0.002)
    assert _row(v, "Summary", line)["P (kW)"] == pytest.approx(3 * float(kw), abs=0.004) and float(all_kw) > 890
    losses = _row(v, "Active Losses (kW)", line)
    assert 1000 * losses["Total"] == pytest.approx(float(of("losses")[0]), rel=1e-5) and losses["Total"] == pytest.approx(3 * losses["A"])
    assert _row(v, "Losses (%)", line)["Total"] == pytest.approx(100 * losses["Total"] / float(all_kw), rel=1e-4)
