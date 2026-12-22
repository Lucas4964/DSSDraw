"""Connections by phase: what OpenDSS really wires (its own node order), in place edits,
reconnecting and the values that are expressions."""

from __future__ import annotations

import csv

import pytest

from dssdraw.engine import Profile
from dssdraw.engine.pool import EnginePool
from dssdraw.model.circuit import CircuitModel
from dssdraw.project import connection
from dssdraw.project.connection import changes, for_new, read, reconnect
from dssdraw.project.operations import Operations
from dssdraw.project.planner import NeedsConfirmation, SetProperty
from dssdraw.project.session import ProjectSession
from dssdraw.schema.infer import array_guard
from dssdraw.schema.registry import load_schema
from dssdraw.viz.labels import phase_marks
from dssdraw.viz.symbols import SYMBOLS, symbol_kinds


@pytest.fixture(scope="module")
def schema():
    return load_schema()


@pytest.fixture(scope="module")
def pool():
    p = EnginePool(spares=1, statement_timeout=20.0, long_timeout=240.0)
    yield p
    p.close()


@pytest.fixture
def start(pool, schema, tmp_path):
    made = []

    def _start(source) -> ProjectSession:
        if isinstance(source, bytes):
            (tmp_path / "m.dss").write_bytes(source)
            source = tmp_path / "m.dss"
        s = ProjectSession(source, schema, pool)
        s.open()
        made.append(s)
        return s

    yield _start
    for s in made:
        s.close()


def _nodes(pool, s) -> dict[str, list[list[int]]]:
    """The nodes OpenDSS connected each terminal to."""
    e = pool.acquire("study")
    try:
        assert not e.call("replay", str(s.master), Profile.FAITHFUL, array_guard(s.schema), s.overlay()).errors
        e.call("command", "solve")
        rows = list(csv.reader(open(e.call("command", "export nodeorder").result, encoding="latin-1"), skipinitialspace=True))
        out = {}
        for name, terminals, conductors, *nodes in rows[1:]:
            t, c = int(terminals), int(conductors)
            out[name.lower()] = [[int(n) for n in nodes[k * c:(k + 1) * c]] for k in range(t)]
        return out
    finally:
        e.close()


BASE = b"""clear
new circuit.x basekv=12.47 bus1=a
new line.ab bus1=a bus2=b length=0.1
set voltagebases=[12.47]
calcvoltagebases
"""


@pytest.mark.parametrize("letters, line, load, transformer, capacitor, fault", [
    ("ABC", [[1, 2, 3], [1, 2, 3]], [[1, 2, 3, 0]], [[1, 2, 3, 0], [1, 2, 3, 0]], [[1, 2, 3], [0, 0, 0]], [[1], [0]]),
    ("B", [[2], [2]], [[2, 0]], [[2, 0], [2, 0]], [[2], [0]], [[2], [0]]),
    ("BC", [[2, 3], [2, 3]], [[2, 3]], [[2, 3], [2, 3]], [[2, 3]], [[2], [3]]),
    ("BN", [[2, 4], [2, 4]], [[2, 4]], [[2, 4], [2, 4]], [[2], [4]], [[2], [4]]),
    ("ACN", [[1, 3, 4], [1, 3, 4]], [[1, 3, 4]], [[1, 3, 4], [1, 3, 4]], [[1, 3], [4, 4]], [[1, 3], [4, 4]]),
    ("ABCN", [[1, 2, 3, 4]] * 2, [[1, 2, 3, 4]], [[1, 2, 3, 4]] * 2, [[1, 2, 3], [4, 4, 4]], [[1, 2, 3], [4, 4, 4]])])
def test_new_elements_on_the_chosen_phases(start, pool, letters, line, load, transformer, capacitor, fault):
    s = start(BASE)
    ops, intents = Operations(s), []
    for cls, buses in (("Line", ["b", "c"]), ("Load", ["b"]), ("Transformer", ["b", "d"]), ("Capacitor", ["b"]),
                       ("Fault", ["b"])):
        phases, specs, extra = for_new(s.schema.cls(cls), letters, buses)
        intents.append(ops.create_element(cls, specs, phases=phases, extra=extra)[0])
    assert s.apply(intents).ok
    got = _nodes(pool, s)
    assert got["line.line1"] == line
    assert got["load.load1"] == load
    assert got["transformer.transformer1"] == transformer
    assert got["capacitor.capacitor1"] == capacitor
    assert got["fault.fault1"] == fault
    # one phase to the ground or to the neutral takes the phase voltage; between two phases, the line one
    kv = "7.19956" if letters in ("B", "BN") else "12.47"
    assert s.property_value("Load", "load1", "kV") == kv == s.property_value("Capacitor", "capacitor1", "kV")


@pytest.mark.parametrize("case", ["ieee13", "ieee4_oyod", "ieee34_mod1", "ieee123", "gic", "lv_test"])
def test_reading_a_connection_changes_nothing(start, case_copy, case):
    s = start(case_copy(case))
    seen = {}
    for full in [e[0] for e in s.engine.call("topology")["elements"]]:
        cls, name = full.split(".", 1)
        if not connection.has_buses(s.schema.cls(cls)) or seen.setdefault(cls, 0) > 12:
            continue
        seen[cls] += 1
        c = read(s, cls, name)
        assert changes(c, c) == []
        assert all(e.bus for e in c.ends) and c.phases >= 1
        for k in range(len(c.ends)):
            if c.letters(k) and c.used(k) and not (c.kind == connection.TWO_ENDS and k):
                same = c.with_letters(k, c.letters(k))                      # the same phases: the same nodes
                assert connection.nodes_of(same.ends[k].spec, same.phases) == \
                    [n for n in connection.nodes_of(c.ends[k].spec, c.phases) if n != "0"], full
    assert sum(seen.values()) > 5


def _edit(s, c, new):
    r = s.apply(changes(c, new))
    assert r.ok, r.diagnostics
    return read(s, c.cls, c.name)


def test_change_the_connection_of_a_load(start, pool):
    text = BASE + b"New Load.z Bus1=b  kV=12.47   kW=100 pf=.9   ! mine\n"
    s = start(text)
    c = read(s, "Load", "z")
    assert (c.letters(0), c.ends[0].conn, c.ends[0].kv) == ("ABC", "wye", "12.47")
    c = _edit(s, c, c.with_letters(0, "BC"))                              # between two phases: the same kV
    assert (c.phases, c.ends[0].spec, c.ends[0].kv) == (1, "b.2.3", "12.47")
    c = _edit(s, c, c.with_letters(0, "C"))                               # to the ground: the phase voltage
    assert (c.phases, c.ends[0].spec) == (1, "b.3") and float(c.ends[0].kv) == pytest.approx(12.47 / 3 ** 0.5, rel=1e-4)
    assert _nodes(pool, s)["load.z"] == [[3, 0]]
    c = _edit(s, c, c.with_letters(0, "ABC"))
    assert (c.phases, c.ends[0].spec) == (3, "b") and float(c.ends[0].kv) == pytest.approx(12.47, rel=1e-4)
    assert b"! mine" in s.doc.master.data and s.check_consistency() == []
    for _ in range(3):
        s.undo()
    assert s.doc.master.data == text


@pytest.mark.parametrize("definition", [
    b"New Transformer.t windings=2 buses=(b, c) conns=(delta wye) kvs=(12.47 0.48) kvas=(500 500)\n",
    b"New Transformer.t windings=2 wdg=1 bus=b conn=delta kv=12.47 kva=500 wdg=2 bus=c conn=wye kv=0.48 kva=500\n"],
                         ids=["lists", "one_by_one"])
def test_change_one_winding(start, pool, definition):
    s = start(BASE + definition)
    c = read(s, "Transformer", "t")
    assert [(e.bus, e.conn.lower(), e.kv) for e in c.ends] == [("b", "delta", "12.47"), ("c", "wye", "0.48")]
    c = _edit(s, c, c.with_end(1, nodes=("1", "2", "3", "4")))            # its neutral on a conductor
    assert _nodes(pool, s)["transformer.t"] == [[1, 2, 3, 0], [1, 2, 3, 4]]
    c = _edit(s, c, c.with_end(0, conn="wye"))
    assert [e.conn.lower() for e in c.ends] == ["wye", "wye"] and c.ends[1].spec == "c.1.2.3.4"
    r = s.apply(reconnect(s, "Transformer", "t", "b", "a"))
    assert r.ok and [e.spec for e in read(s, "Transformer", "t").ends] == ["a", "c.1.2.3.4"]
    assert s.check_consistency() == []
    for _ in range(3):
        s.undo()
    assert s.doc.master.data == BASE + definition


def test_the_return_of_a_capacitor(start, pool):
    s = start(BASE + b"new capacitor.c bus1=b.1 phases=1 kv=7.2 kvar=100\nnew line.bc bus1=b bus2=c\n")
    c = read(s, "Capacitor", "c")
    assert c.ends[0].spec == "b.1" and c.letters(1) == "" and [e.given for e in c.ends] == [True, False]
    r = s.apply(reconnect(s, "Capacitor", "c", "b", "c"))                 # the ground follows by itself
    assert r.ok and b"bus1=c.1 phases" in s.doc.master.data and b"bus2=c.0" not in s.doc.master.data
    assert _nodes(pool, s)["capacitor.c"] == [[1], [0]]
    c = read(s, "Capacitor", "c")
    assert c.ends[0].spec == "c.1" and c.ends[1].bus == "c" and c.letters(1) == ""
    c = _edit(s, c, c.with_letters(1, "B"))                               # terminal 2 on phase B
    assert float(c.ends[0].kv) == pytest.approx(7.2 * 3 ** 0.5, rel=1e-4)
    assert _nodes(pool, s)["capacitor.c"] == [[1], [2]]
    c = _edit(s, c, c.with_letters(0, "ABC").with_letters(1, "N"))
    assert _nodes(pool, s)["capacitor.c"] == [[1, 2, 3], [4, 4, 4]]
    assert not c.with_end(0, conn="delta").used(1)                        # in delta it has one terminal
    c = _edit(s, c, c.with_end(0, conn="delta"))
    assert _nodes(pool, s)["capacitor.c"] == [[1, 2, 3]] and [e.prop for e in c.ends] == ["bus1"]


def test_reconnect_a_line_keeps_its_nodes(start, case_copy):
    s = start(case_copy("ieee13"))
    before = s.doc.master.data
    r = s.apply(reconnect(s, "Line", "684611", "684", "671"))
    assert r.ok and [e.spec for e in read(s, "Line", "684611").ends] == ["671.3", "611.3"]
    after = s.doc.master.data
    assert len(after) == len(before) and sum(a != b for a, b in zip(before, after)) <= 3      # only the bus name
    with pytest.raises(ValueError, match="has no terminal at"):
        reconnect(s, "Line", "684611", "684", "671")
    s.undo()
    assert s.doc.master.data == before


def test_an_expression_is_replaced_only_when_asked(start):
    s = start(BASE + b"var @bus=b @kw=100\nnew load.z bus1=@bus kv=12.47 kw=(50 2 *)\n")
    before = s.doc.master.data
    with pytest.raises(NeedsConfirmation, match="@bus"):
        s.apply(reconnect(s, "Load", "z", "b", "a"))
    with pytest.raises(NeedsConfirmation, match="50 2"):
        s.apply(SetProperty("Load", "z", "kW", "80"))
    assert s.doc.master.data == before
    assert s.apply(SetProperty("Load", "z", "kW", "80", force=True)).ok
    assert s.property_value("Load", "z", "kW") == "80"


def test_the_diagram_shows_phases_and_connections(start):
    s = start(BASE + b"""new line.two bus1=b.3.1 bus2=c.3.1 phases=2
new line.four bus1=b.1.2.3.4 bus2=c.1.2.3.4 phases=4
new load.delta bus1=b.2.3 phases=1 conn=delta kv=12.47
new load.three bus1=b.1.2.3.0
new capacitor.between bus1=b.1 bus2=b.2 phases=1
new capacitor.ground bus1=b
new capacitor.delta bus1=b conn=delta
new capacitor.neutral bus1=b bus2=b.4.4.4
new reactor.ground bus1=b.4 bus2=b.0 phases=1
new transformer.dy windings=2 buses=(b, d) conns=(delta wye) kvs=(12.47 0.48)
new transformer.yy windings=2 buses=(b.1.2.3.4, e.1.2.3.0) kvs=(12.47 0.48)
new transformer.one phases=1 windings=2 buses=(b.1.0, f.1.2) conns=(wye delta) kvs=(7.2 0.48)
new transformer.three windings=3 buses=(b, g, h) conns=(wye wye delta) kvs=(12.47 0.48 0.48)
""")
    m = CircuitModel.from_topology(s.engine.call("topology"))
    marks = dict(zip((n.lower() for n in m.elem_names), phase_marks(m)))
    kinds = {n.lower(): SYMBOLS[k].name for n, k in zip(m.elem_names, symbol_kinds(m)) if k >= 0}
    assert marks["line.ab"] == "" and marks["line.two"] == "AC" and marks["line.four"] == "ABCN"
    assert marks["load.delta"] == "BC" and marks["load.three"] == "" and marks["vsource.source"] == ""
    assert marks["capacitor.between"] == "AB" and marks["reactor.ground"] == "N"
    assert marks["transformer.one"] == "A/AB" and marks["transformer.dy"] == ""
    assert kinds["capacitor.ground"] == "cap_shunt" and kinds["reactor.ground"] == "reactor_shunt"
    assert kinds["capacitor.delta"] == "cap_open:d" and kinds["capacitor.neutral"] == "cap_open:y"
    assert kinds["capacitor.between"] == "cap_open" and kinds["transformer.one"] == "xfmr2"
    assert kinds["transformer.dy"] == "xfmr2:dg" and kinds["transformer.yy"] == "xfmr2:yg"
    assert kinds["transformer.three"] == "xfmr3:ggd"
