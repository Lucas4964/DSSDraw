"""Another name for buses and objects: the whole script says it, and the circuit is the same."""

from __future__ import annotations

import numpy as np
import pytest

from dssdraw.engine.pool import EnginePool
from dssdraw.project.planner import Create, PlanError, SetProperty
from dssdraw.project.renaming import Rename, RenameBus
from dssdraw.project.session import ProjectSession
from dssdraw.schema import curated
from dssdraw.schema.registry import load_schema

pytestmark = pytest.mark.compat

# Every way a script has to name something (what the engine calculates with it does not matter here)
WAYS = """Clear
New Circuit.x basekv=12.47
New LineCode.lc nphases=3 r1=0.1 x1=0.2 units=km
New LoadShape.sh npts=2 interval=1 mult=(1 2)
New LoadShape.sh2 like=sh
New Spectrum.sp NumHarm=2 harmonic=(1 3) %mag=(100 10) angle=(0 0)
New WireData.w diam=1 gmrac=0.4 rac=1 runits=km gmrunits=cm radunits=cm
New LineSpacing.s nconds=1 nphases=1 units=m h=(10) x=(0)
New LineGeometry.g nconds=1 nphases=1 spacing=s conductors=[wiredata.w]
New Line.l1 bus1=SourceBus bus2=b.1.2.3 linecode=lc length=2 units=km
New Line.l2 b c.1.2.3 lc 1
New Line.l3 phases=1 bus1=c.1 bus2=e.1 geometry=g length=1 units=km
New object=Load.d bus1=b.1 phases=1 kV=7.2 kW=100 daily=sh spectrum=sp   ! Load.d on b
~ kvar=20
Load.d.kW=150
Edit d pf=0.9
Load.d.bus1=c.1
New Load.e bus1=c kV=12.47 kW=10
New Capacitor.k bus1=c kvar=100 kV=12.47
New CapControl.kc capacitor=k element=line.L1 type=kvar ONsetting=1 OFFsetting=2
New Transformer.t windings=2 buses=(c.1.2.3, "f.1.2.3.0") kVs=(12.47 0.48) kVAs=(100 100) conns=(delta wye)
New RegControl.r transformer=T winding=2 vreg=120 band=2 ptratio=2.3 bus=f.1
New Monitor.m element=Line.l1 terminal=1 mode=0
New EnergyMeter.em element="Line.l1"
BatchEdit Load..* yearly=sh
Disable Load.e
Enable e
Open Line.l2 1
Close Line.l2 1
Select Line.l1
Set KeepList=(b c)
Set DefaultDaily=sh
Set element=l1
Set VoltageBases=(12.47 0.48)
CalcVoltageBases
SetkVBase b 12.47
SetkVBase Bus=c kVLL=12.47
SetBusXY Bus=b X=1 Y=2
Show BusFlow b
Export Monitors m
? Load.d.kW
""".replace("\n", "\r\n").encode()


@pytest.fixture(scope="module")
def pool():
    p = EnginePool(spares=2, statement_timeout=20.0, long_timeout=240.0)
    yield p
    p.close()


@pytest.fixture
def opened(pool, tmp_path):
    made = []

    def _open(master) -> ProjectSession:
        if isinstance(master, bytes):
            (tmp_path / "m.dss").write_bytes(master)
            master = tmp_path / "m.dss"
        s = ProjectSession(master, load_schema(), pool)
        s.open()
        made.append(s)
        return s

    yield _open
    for s in made:
        s.close()


def _text(s) -> str:
    return s.doc.files[0].to_bytes().decode()


def _changed(s, before: str) -> dict[str, str]:
    """old line -> new line"""
    now = _text(s)
    assert now.count("\n") == before.count("\n")
    return {a: b for a, b in zip(before.split("\r\n"), now.split("\r\n")) if a != b}


@pytest.mark.parametrize("case", ["ieee13", "ieee34_mod1", "ieee123", "ieee4_oyod_unbal", "ieee37"])
def test_every_name_of_a_circuit(opened, case_copy, engines, case):
    """All the buses and objects of a circuit at once: not one voltage or power changes."""
    s = opened(case_copy(case))
    schema = load_schema()

    def solution() -> dict:
        s.save()
        e = engines()
        assert e.call("compile_native", str(s.master))[0] == 0
        e.call("command", "Solve")
        return e.call("solution_results", ("Line.", "Transformer."))

    was = solution()
    files = {k: bytes(v) for k, v in s.buffers.items()}
    own = {c: [n for n in names if s.prov.statements_of(c, n) and n != "source"] for c, names in s.objects.items()}
    objects = [Rename(c, n, f"x-{n}") for c, names in own.items() for n in names]
    buses = [RenameBus(b, f"n-{b}") for b in s.engine.call("bus_names")]
    assert len(objects) > 5 and len(buses) > 3
    r = s.apply(objects + buses, "all")
    assert r.ok, r.diagnostics
    now = solution()
    assert [f"n-{n}".lower() for n in was["node_names"]] == [n.lower() for n in now["node_names"]]
    np.testing.assert_array_equal(was["node_vpu"], now["node_vpu"])
    np.testing.assert_array_equal(was["pd_p1"], now["pd_p1"])
    assert s.objects["Line"] == [f"x-{n}" for n in own["Line"]] and schema.cls("Line")
    assert s.undo() and s.buffers == files and not s.check_consistency()
    assert s.redo() and s.buffers != files


@pytest.mark.parametrize("what, new, lines", [
    (Rename("Line", "l1", "main"), "main", ["New Line.main bus1", "element=line.main type", "element=Line.main terminal", 'element="Line.main"',
                                            "Select Line.main", "Set element=main"]),
    (Rename("Line", "l2", "side"), "side", ["New Line.side b c.1.2.3 lc 1", "Open Line.side 1", "Close Line.side 1"]),
    (Rename("Load", "d", "big"), "big", ["object=Load.big bus1=b.1", "Load.big.kW=150", "Edit big pf", "Load.big.bus1=c.1"]),
    (Rename("Load", "e", "x2"), "x2", ["New Load.x2 bus1", "Disable Load.x2", "Enable x2"]),
    (Rename("LineCode", "lc", "336mcm"), "336mcm", ["LineCode.336mcm nphases", "linecode=336mcm length", "b c.1.2.3 336mcm 1"]),
    (Rename("LoadShape", "sh", "Day"), "Day", ["LoadShape.Day npts", "like=Day", "daily=Day spectrum", "yearly=Day", "DefaultDaily=Day"]),
    (Rename("Spectrum", "sp", "h3"), "h3", ["Spectrum.h3 NumHarm", "spectrum=h3   !"]),
    (Rename("WireData", "w", "acsr"), "acsr", ["WireData.acsr diam", "conductors=[wiredata.acsr]"]),
    (Rename("LineSpacing", "s", "pole"), "pole", ["LineSpacing.pole nconds", "spacing=pole conductors"]),
    (Rename("Capacitor", "k", "bank"), "bank", ["Capacitor.bank bus1", "capacitor=bank element"]),
    (Rename("Transformer", "t", "tr1"), "tr1", ["Transformer.tr1 windings", "transformer=tr1 winding"]),
    (Rename("Monitor", "m", "at_source"), "at_source", ["Monitor.at_source element"]),
    (RenameBus("b", "Mid"), "Mid", ["bus2=Mid.1.2.3 linecode", "Line.l2 Mid c.1.2.3", "bus1=Mid.1 phases", "KeepList=(Mid c)", "SetkVBase Mid 12.47",
                                    "SetBusXY Bus=Mid X"]),
    (RenameBus("C", "far"), "far", ["b far.1.2.3 lc", "bus1=far.1 bus2", "Load.d.bus1=far.1", "bus1=far kV", "bus1=far kvar", 'buses=(far.1.2.3, "f',
                                    "KeepList=(b far)", "Bus=far kVLL"]),
    (RenameBus("f", "low"), "low", ['"low.1.2.3.0")', "bus=low.1"]),
    (RenameBus("SOURCEBUS", "main"), "main", ["New Circuit.x basekv=12.47 bus1=main", "Line.l1 bus1=main bus2"]),
    (RenameBus("sourcebus", "SOURCEBUS"), "SOURCEBUS", ["New Circuit.x basekv=12.47 bus1=SOURCEBUS", "Line.l1 bus1=SOURCEBUS bus2"]),
], ids=lambda x: str(x) if isinstance(x, str) else "")
def test_every_way_to_name_something(opened, what, new, lines):
    s = opened(WAYS)
    before = _text(s)
    r = s.apply(what, "x")
    assert r.ok, r.diagnostics
    changed = list(_changed(s, before).values())
    assert len(changed) == len(lines) and all(part in line for part, line in zip(lines, changed)), changed
    assert not s.check_consistency()
    assert s.undo() and _text(s) == before


def test_what_is_left_is_listed(opened):
    """Reports do not make the circuit: they stay, and the user is told where."""
    s = opened(WAYS)
    assert s.apply(RenameBus("b", "mid"), "x").diagnostics == ["m.dss:39 still has the old name: Show BusFlow b"]
    assert s.apply(Rename("Monitor", "m", "m9"), "x").diagnostics == ["m.dss:40 still has the old name: Export Monitors m"]
    assert s.apply(Rename("Load", "d", "dd"), "x").diagnostics == ["m.dss:41 still has the old name: ? Load.d.kW"]
    assert s.apply(Rename("Capacitor", "k", "b"), "x").diagnostics == []


def test_names_that_cannot_be_given(opened, tmp_path):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "codes.dss").write_text("New LineCode.far nphases=3\n")
    (tmp_path / "in").mkdir()
    master = tmp_path / "in" / "m.dss"
    master.write_bytes(WAYS + b"Redirect ../out/codes.dss\r\nNew Line.off bus1=b bus2=gone enabled=no\r\n")
    s = opened(master)
    before = {k: bytes(v) for k, v in s.buffers.items()}
    for what, why in (([Create("Load", "new", (("bus1", "b"),)), Rename("Load", "d", "NEW")], "already exists"),
                      ([Create("Load", "new", (("bus1", "x"),)), RenameBus("b", "x")], "would be one"),
                      (Rename("Load", "d", ""), "missing"), (Rename("Load", "d", "E"), "already exists"), (RenameBus("b", "C"), "would be one"), (RenameBus("b", "gone"), "disabled"),
                      (Rename("Load", "zz", "a"), "does not exist"), (RenameBus("zz", "a"), "does not exist"),
                      (Rename("Vsource", "source", "a"), "New Circuit"), (Rename("LoadShape", "default", "a"), "comes with OpenDSS"),
                      (Rename("LineCode", "far", "near"), "outside the project"),
                      *((Rename("Load", "d", bad), "cannot be a name") for bad in ("a b", "a.b", "a,b", "a=b", "(a)", "'a", "a//b", "a!", "@a", "*", "a|b"))):
        with pytest.raises(PlanError, match=why):
            s.apply(what, "x")
        assert s.buffers == before and not s.undo_stack
    assert s.apply(Rename("Load", "d", "ção-1/2"), "x").ok and "ção-1/2" in s.objects["Load"]


def test_a_name_that_changes_the_circuit_is_undone(opened):
    """A BatchEdit that chooses elements by name, or a name in a variable: nothing changes, and it says where."""
    text = WAYS + b"BatchEdit Load.d$ kvar=33\r\nBatchEdit Load..* Vminpu=0.8\r\nvar @far=c\r\nNew Load.v bus1=@far kV=12.47\r\n"
    s = opened(text)
    r = s.apply(Rename("Load", "d", "big"), "x")
    assert not r.ok and r.rolled_back and _text(s).encode() == text and not s.undo_stack
    assert any("Load.big.kvar would be" in d for d in r.diagnostics)
    assert r.diagnostics[-1].startswith("undone, because") and r.diagnostics[-1].endswith(
        "m.dss:42 chooses elements by their name: BatchEdit Load.d$")
    r = s.apply(RenameBus("c", "far"), "x")
    assert not r.ok and _text(s).encode() == text and r.diagnostics[-1].endswith("m.dss:44 still has the old name: var @far=c")
    assert s.apply(Rename("Load", "d", "2d"), "x").ok                                     # the pattern finds this one too


def test_values_and_a_name_are_one_step(opened):
    s = opened(WAYS)
    before, rev = _text(s), s.model_revision
    r = s.apply([SetProperty("Load", "d", "kW", "42"), Rename("Load", "d", "big"), SetProperty("Load", "d", "daily", "sh2")], "x")
    assert r.ok and len(s.undo_stack) == 1 and s.property_value("Load", "big", "kW") == "42" and s.property_value("Load", "big", "daily") == "sh2"
    assert s.undo() and _text(s) == before and s.redo() and "Load.big.kW=42" in _text(s) and s.undo()
    # all or nothing: a value or a name that is refused leaves the other out
    rev = s.model_revision
    r = s.apply([SetProperty("Load", "d", "daily", "nothing"), Rename("Load", "d", "big")], "x")
    assert not r.ok and _text(s) == before
    with pytest.raises(PlanError):
        s.apply([SetProperty("Load", "d", "kW", "42"), Rename("Load", "d", "e")], "x")
    assert _text(s) == before and s.model_revision == rev and not s.undo_stack
    s = opened(WAYS + b"BatchEdit Load.d$ kvar=33\r\n")
    before, rev = _text(s), s.model_revision
    assert not s.apply([SetProperty("Load", "d", "kW", "42"), Rename("Load", "d", "big")], "x").ok
    assert _text(s) == before and s.model_revision == rev and not s.undo_stack and not s.redo_stack
    assert s.property_value("Load", "d", "kW") == "150"


def test_terminals_the_script_leaves_to_opendss(opened):
    """A bus with the name of its element does not go with it to the new one."""
    s = opened(b"Clear\r\nNew Circuit.x\r\nNew Line.a bus1=sourcebus length=1\r\nNew Transformer.t windings=2 wdg=1 bus=a_2\r\n")
    r = s.apply(Rename("Line", "a", "z"), "x")
    assert r.ok and "New Line.z bus1=sourcebus length=1 bus2=a_2" in _text(s), r.diagnostics
    r = s.apply(RenameBus("t_2", "low"), "x")
    assert r.ok and "wdg=1 bus=a_2 wdg=2 bus=low" in _text(s), r.diagnostics
    assert {b.lower() for b in s.engine.call("bus_names")} == {"sourcebus", "a_2", "low"}


def test_a_gic_source_goes_with_its_line(opened):
    s = opened(b"Clear\r\nNew Circuit.x bus1=a\r\nNew Line.l bus1=a bus2=b length=1\r\nNew GICsource.l Volts=100\r\n")
    with pytest.raises(PlanError, match="rename that one"):
        s.apply(Rename("GICsource", "l", "z"), "x")
    s.apply([], layout={"gic_l": (1, 2), "a": (3, 4)})
    r = s.apply(Rename("Line", "L", "Z"), "x")
    assert r.ok and "New GICsource.Z Volts" in _text(s), r.diagnostics
    assert r.renamed == {"line.l": "line.z", "gicsource.l": "gicsource.z", "gic_l": "gic_z"}
    assert s.layout == {"gic_z": (1, 2), "a": (3, 4)} and s.undo() and s.layout == {"gic_l": (1, 2), "a": (3, 4)}


def test_a_position_left_by_another_bus_is_not_taken(opened):
    s = opened(WAYS)
    s.apply([], layout={"gone": (9, 9), "c": (1, 1)})
    assert s.apply(RenameBus("b", "Gone"), "x").ok and s.layout == {"c": (1, 1)}         # b had no place of its own
    assert s.undo() and s.layout == {"gone": (9, 9), "c": (1, 1)}
    assert s.apply(RenameBus("c", "gone"), "x").ok and s.layout == {"gone": (1, 1)}


def test_the_values_of_the_source_are_changed_where_they_are(opened):
    s = opened(b"Clear\r\nNew Circuit.x basekv=115 bus1=Main pu=1.02 // the grid\r\nNew Line.l bus1=main bus2=b length=1\r\n")
    assert s.apply([SetProperty("Vsource", "source", "basekv", "69"), SetProperty("Vsource", "source", "angle", "30")], "x").ok
    assert "New Circuit.x basekv=69 bus1=Main pu=1.02 angle=30 // the grid\r\n" in _text(s)
    assert s.apply(RenameBus("main", "grid"), "x").ok and "bus1=grid pu=1.02" in _text(s) and "bus1=grid bus2=b" in _text(s)
    assert s.apply(Create("Load", "z", (("bus1", "grid"),)), "x").ok


def test_the_table_of_commands_that_name_something(engines):
    cat = engines().call("executive_catalog")
    options, commands = {o.lower() for o in cat["options"]}, {c.lower() for c in cat["commands"]}
    schema = load_schema()
    for cmd, (order, named) in curated.command_names().items():
        assert cmd in commands and set(named) <= (options if cmd == "set" else set(order)), cmd
        assert all(schema.cls(c).name == c for kind in named.values() if kind for c in kind)
