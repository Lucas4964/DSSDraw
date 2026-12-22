"""A new circuit, the settings of an open one, voltage bases and the starting kV of new elements."""

from __future__ import annotations

import math
import time

import numpy as np
import pytest

from dssdraw.engine import Profile
from dssdraw.engine.pool import EnginePool
from dssdraw.model.circuit import CircuitModel
from dssdraw.project import circuit
from dssdraw.project.circuit import CircuitSettings, bases_from_text, missing_bases
from dssdraw.project.operations import Operations
from dssdraw.project.session import ProjectSession
from dssdraw.results import mapping
from dssdraw.schema.infer import array_guard
from dssdraw.schema.registry import load_schema

pytestmark = pytest.mark.compat


@pytest.fixture(scope="module")
def schema():
    return load_schema()


@pytest.fixture(scope="module")
def pool():
    p = EnginePool(spares=1, statement_timeout=20.0, long_timeout=240.0)
    yield p
    p.close()


@pytest.fixture
def open_text(pool, schema, tmp_path):
    made = []

    def start(text: bytes, name="m.dss") -> ProjectSession:
        (tmp_path / name).write_bytes(text)
        s = ProjectSession(tmp_path / name, schema, pool)
        s.open()
        made.append(s)
        return s

    yield start
    for s in made:
        s.close()


def _solve(pool, s, native=False):
    """(bus voltages in pu as the diagram shows them, buses without base, levels without base)."""
    e = pool.acquire("study")
    try:
        if native:                                        # the plain OpenDSS, without dssdraw
            s.save()
            assert e.call("compile_native", str(s.master))[0] == 0
        else:
            assert not e.call("replay", str(s.master), Profile.FAITHFUL, array_guard(s.schema), s.overlay()).errors
            e.call("command", "solve")
        r = e.call("solution_results", ("Line.", "Transformer."))
        m = CircuitModel.from_topology(e.call("topology"))
        vmin, _vmax = mapping.bus_vpu(m, r["node_names"], r["node_vpu"], r["no_base"])
        bases = bases_from_text(e.call("command", "get voltagebases").result)
        return (dict(zip(m.bus_names, vmin.tolist())), r["no_base"],
                missing_bases(e.call("voltage_levels"), [float(b) for b in bases]))
    finally:
        e.close()


@pytest.mark.parametrize("text, bases", [
    ("13,8 0,38", ["13.8", "0.38"]), ("0.38, 13.8", ["13.8", "0.38"]), ("[13.8,0.38]", ["13.8", "0.38"]),
    ("13,8; 0,38", ["13.8", "0.38"]), ("115, 12", ["115", "12"]), ("(13.8, 0.38, )", ["13.8", "0.38"]),
    ("13.8 13.80", ["13.8"]), ("", []), ("13.8 x", None), ("13.8 -1", None), ("0", None)])
def test_bases_from_text(text, bases):
    assert bases_from_text(text) == bases


def test_new_circuit_runs_in_plain_opendss(open_text, pool):
    s = open_text(circuit.new_circuit_text("feeder", CircuitSettings(basekv="13.8", frequency="50", mvasc3="250",
                                                                     mvasc1="180", bases=["13.8", "0.38"])))
    assert not s.doc.report.errors
    got = circuit.read(s)
    assert got.settings == CircuitSettings("13.8", "1", "0", "3", "50", "250", "180", ["13.8", "0.38"])
    assert got.given and got.calculated and got.missing == []
    ops = Operations(s)
    for cls, buses in (("Line", ["sourcebus", "a"]), ("Transformer", ["a", "b"]), ("Load", ["a"])):
        assert s.apply([ops.create_element(cls, buses)[0]]).ok
    # the elements are defined before the bases are worked out and the circuit is solved
    lines = [ln.split()[0].lower() for ln in s.doc.master.data.decode().splitlines()]
    assert lines == ["clear", "set", "new", "new", "new", "new", "set", "calcvoltagebases", "solve"]
    assert s.property_value("Line", "line1", "basefreq") == "50"
    v, no_base, _missing = _solve(pool, s, native=True)
    assert no_base == [] and 0.95 < v["a"] <= 1.0


# -------------------------------------------------------- unknown and wrong
def test_volts_are_not_shown_as_pu(open_text, pool):
    """Without a base OpenDSS gives volts where pu is asked for: that is unknown, not an overvoltage."""
    s = open_text(b"clear\nnew circuit.x basekv=13.8\nnew line.l bus1=sourcebus bus2=b\nset voltagebases=[13.8]\n"
                  b"calcvoltagebases\nnew line.late bus1=b bus2=c\nsolve\n")
    v, no_base, _missing = _solve(pool, s)
    assert no_base == ["c"] and math.isnan(v["c"]) and v["b"] == pytest.approx(1.0, abs=1e-3)
    band = mapping.voltage_band(np.array([v["b"], v["c"]]), np.array([v["b"], v["c"]]),
                                {"norm_min": 0.95, "norm_max": 1.05, "emerg_min": 0.9, "emerg_max": 1.08})
    assert band.tolist() == [mapping.NORMAL, mapping.UNKNOWN]


def test_levels_without_a_base_are_reported(open_text, pool):
    s = open_text(b"clear\nnew circuit.x basekv=13.8\n"
                  b"new transformer.t phases=3 windings=2 buses=[sourcebus c] kvs=[13.8 0.38] kvas=[500 500]\n"
                  b"new transformer.s phases=1 windings=2 buses=[sourcebus.1 d.1] kvs=[7.97 0.127] kvas=[50 50]\n"
                  b"new transformer.od phases=1 windings=2 buses=[sourcebus.1.2 e.1.2] kvs=[13.8 0.48] kvas=[50 50]\n"
                  b"set voltagebases=[13.8]\ncalcvoltagebases\nsolve\n")
    info = circuit.read(s)
    # phase-to-ground windings count line to line; 7.97 kV is the 13.8 of the source
    assert info.levels == [("Vsource.source", 13.8), ("Transformer.od", 0.48), ("Transformer.t", 0.38),
                           ("Transformer.s", 0.22)]
    assert [who for who, _kv in info.missing] == ["Transformer.od", "Transformer.t", "Transformer.s"]
    v, no_base, missing = _solve(pool, s)
    assert v["c"] < 0.1 and no_base == [] and missing == info.missing             # what the warning is for
    new = CircuitSettings(**{**info.settings.__dict__, "bases": ["13.8", "0.48", "0.38", "0.22"]})
    intents = circuit.changes(info, new)
    assert len(intents) == 1 and s.apply(intents).ok
    v, no_base, missing = _solve(pool, s)
    assert missing == [] and v["c"] == pytest.approx(1.0, abs=0.01) and v["d"] == pytest.approx(1.0, abs=0.01)


@pytest.mark.parametrize("case", ["ieee13", "ieee34_mod1", "ieee37", "ieee123", "ieee4_yy", "lv_test"])
def test_published_circuits_have_their_bases(pool, schema, case_copy, case):
    """The warning does not appear where the bases are right."""
    s = ProjectSession(case_copy(case), schema, pool)
    s.open()
    try:
        info = circuit.read(s)
        assert info.levels and info.missing == [], info
    finally:
        s.close()


def test_levels_of_a_large_feeder_are_quick(pool, schema, case_copy):
    s = ProjectSession(case_copy("ieee8500"), schema, pool)
    s.open()
    try:
        s.engine.call("ping")
        t = time.perf_counter()
        levels = s.engine.call("voltage_levels")
        assert time.perf_counter() - t < 0.5 and [round(kv, 2) for _who, kv in levels][:2] == [115.0, 12.47]
    finally:
        s.close()


# --------------------------------------------------------------- settings
def test_settings_of_an_open_circuit(open_text, pool):
    """A script with a Solve and nothing else: everything lands where it has an effect."""
    text = b"Clear\nNew Circuit.x\nNew Line.l bus1=sourcebus bus2=b\nNew Load.a bus1=b kV=13.8 kW=900\nSolve"
    s = open_text(text)
    info = circuit.read(s)
    assert not info.given and not info.calculated and info.settings.bases == [] and info.settings.frequency == "60"
    new = CircuitSettings("13.8", "1.02", "30", "3", "50", "300", info.settings.mvasc1, ["13.8"])
    r = s.apply(circuit.changes(info, new), "Circuit settings")
    assert r.ok and len(s.undo_stack) == 1
    assert circuit.read(s).settings == new
    lines = [ln.split()[0].lower() for ln in s.doc.master.data.decode().splitlines()]
    assert lines == ["clear", "set", "new", "set", "new", "new", "calcvoltagebases", "solve"]
    assert s.property_value("Line", "l", "basefreq") == "50"
    assert circuit.changes(circuit.read(s), new) == []                            # nothing left to do
    v, no_base, missing = _solve(pool, s, native=True)
    assert no_base == [] and missing == [] and 0.95 < v["b"] < 1.02               # with load: solved after the bases
    s.undo()
    assert s.doc.master.data == text and s.check_consistency() == []


# ------------------------------------------------------------ starting kV
def test_new_elements_take_the_voltage_of_their_bus(open_text):
    s = open_text(circuit.new_circuit_text("x", CircuitSettings(bases=["13.8", "0.38"])))
    ops = Operations(s)

    def make(cls, buses, phases=None):
        c, name = ops.create_element(cls, buses, phases=phases)
        assert s.apply([c]).ok
        return dict(c.props), name

    assert make("Load", ["sourcebus"])[0]["kV"] == "13.8"
    assert make("Generator", ["sourcebus"])[0]["kv"] == "13.8"
    assert make("Capacitor", ["sourcebus.1"], 1)[0]["kv"] == "7.96743"            # phase to ground
    assert make("Load", ["sourcebus.1.2"], 1)[0]["kV"] == "13.8"                  # between two phases
    assert make("Load", ["sourcebus.1.2"], 2)[0]["kV"] == "13.8"
    _props, t = make("Transformer", ["sourcebus", "lv"])                           # a new bus has no base yet
    per = s.engine.call("object_properties", "Transformer", t, ("kv", "bus"))["windings"]
    assert per["kv"] == ["13.8", "12.47"]
    assert s.property_value("Load", "load1", "kV") == "13.8" and s.check_consistency() == []


def test_without_bases_the_defaults_of_opendss_stay(open_text):
    s = open_text(b"clear\nnew circuit.x basekv=13.8\n")
    c, _name = Operations(s).create_element("Load", ["sourcebus"])
    assert c.props == (("bus1", "sourcebus"),)
