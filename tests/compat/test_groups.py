"""Several objects at once: copy, paste, cut and delete, and controls placed on their elements."""

from __future__ import annotations

import pytest

from dssdraw.engine.pool import EnginePool
from dssdraw.project import references
from dssdraw.project.operations import Operations, attaches, terminal_count
from dssdraw.project.planner import PlanError
from dssdraw.project.session import ProjectSession
from dssdraw.schema import curated
from dssdraw.schema.registry import load_schema

pytestmark = pytest.mark.compat


@pytest.fixture(scope="module")
def pool():
    p = EnginePool(spares=2, statement_timeout=20.0, long_timeout=240.0)
    yield p
    p.close()


@pytest.fixture
def opened(pool, tmp_path):
    made = []

    def _open(master) -> Operations:
        if isinstance(master, bytes):
            path = tmp_path / "m.dss"
            path.write_bytes(master.replace(b"\n", b"\r\n"))
            master = path
        s = ProjectSession(master, load_schema(), pool)
        s.open()
        made.append(s)
        return Operations(s)

    yield _open
    for s in made:
        s.close()


def _paste(ops, clip, times=1):
    creates, layout, made = ops.paste(clip, 10.0, times)
    r = ops.s.apply(creates, "Paste", layout=layout)
    assert r.ok, r.diagnostics
    fixes = ops.repair(clip, made)
    if fixes:
        r = ops.s.apply(fixes, "Paste", merge=True)
        assert r.ok, r.diagnostics
    return made


def _value(ops, full, prop):
    return ops.s.property_value(*full.split(".", 1), prop)


def test_a_whole_circuit_twice(opened, case_copy):
    """Everything copied and pasted is a second network, with its own source and the same voltages."""
    ops = opened(case_copy("ieee13"))
    s = ops.s
    elements = [(ci.name, n) for ci in s.schema.classes.values() if ci.is_circuit_element or ci.category in ("Control", "Meter")
                for n in s.objects.get(ci.name, ())]
    clip = ops.clip(elements, {"671": (200.0, 0.0), "load.671": (210.0, -5.0), "transformer.sub": (0.0, 9.0, 90.0)})
    made = _paste(ops, clip)
    assert len(made.objects) == len(elements) and len(s.undo_stack) == 1
    assert made.objects["regcontrol.reg1"].lower() == "regcontrol.reg1_c" and made.buses["671"] == "671_c"
    assert _value(ops, "RegControl.Reg1_c", "transformer").lower() == "reg1_c"        # acts on the copy
    assert s.layout["671_c"] == (210.0, -10.0) and s.layout["load.671_c"] == (220.0, -15.0)
    assert s.check_consistency() == []

    verify = s.pool.acquire("verify")
    try:
        verify.call("replay", str(s.master), s.profile, s.guard, s.overlay())
        verify.call("command", "set maxcontroliter=50")
        assert not verify.call("command", "solve").error_code
        res = verify.call("solution_results", ("Line.", "Transformer."))
    finally:
        verify.close()
    vpu = dict(zip((n.lower() for n in res["node_names"]), res["node_vpu"]))
    pairs = [(n, f"{made.buses[n.partition('.')[0]]}.{n.partition('.')[2]}".lower()) for n in list(vpu)
             if n.partition(".")[0] in made.buses]
    assert len(pairs) == 41 and all(vpu[b] == pytest.approx(vpu[a], abs=2e-5) for a, b in pairs)
    assert s.undo() and [n.lower() for n in s.objects["RegControl"]] == ["reg1", "reg2", "reg3"] and not s.layout


def test_copies_have_free_names(opened, case_copy):
    ops = opened(case_copy("ieee13"))
    clip = ops.clip([("Load", "671")])
    assert [_paste(ops, clip, k).objects["load.671"] for k in (1, 2)] == ["Load.671_c", "Load.671_c1"]
    again = _paste(ops, ops.clip([("Load", "671_c")]))
    assert again.objects == {"load.671_c": "Load.671_c2"} and again.buses == {"671_c": "671_c2"}
    # what was cut comes back with its name, on its bus
    cut = ops.clip([("Load", "671_c")])
    assert ops.s.apply(ops.delete(["load.671_c"]), "Cut").ok and "671_c" not in ops.s.bus_names()
    assert _paste(ops, cut, 0).objects == {"load.671_c": "Load.671_c"} and "671_c" in ops.s.bus_names()


def test_copies_have_the_values_of_the_originals(opened):
    """Also the values that come from a Like, a BatchEdit or a command."""
    ops = opened(b"""clear
new circuit.t basekv=12.47 bus1=src
new loadshape.day npts=2 interval=1 mult=[0.5 1]
new line.l1 bus1=src bus2=b2 length=2 units=km
new load.a bus1=b2.1 phases=1 kv=7.2 kw=10 daily=day
new load.b like=a bus1=b2.2
batchedit load..* pf=0.9
disable load.b
""")
    clip = ops.clip([("Load", "a"), ("Load", "b"), ("Vsource", "source")])
    made = _paste(ops, clip)
    assert made.buses == {"b2": "b2_c", "src": "src_c"}
    for prop in ("kV", "kW", "pf", "daily", "enabled", "phases"):
        assert _value(ops, "Load.b_c", prop) == _value(ops, "Load.b", prop), prop
    assert _value(ops, "Load.b_c", "bus1") == "b2_c.2" and _value(ops, "Load.b_c", "enabled").lower() in ("no", "false")
    assert _value(ops, "Vsource.source_c", "bus1") == "src_c" and _value(ops, "Vsource.source_c", "basekv") == "12.47"


def test_delete_a_group(opened, case_copy):
    ops = opened(case_copy("ieee13"))
    s = ops.s
    gone, others, stay = ops.deletion([("Transformer", "Reg1"), ("Load", "671"), ("Vsource", "source"), ("Load", "634a")])
    assert gone == ["transformer.reg1", "load.671", "load.634a"] and others == ["regcontrol.reg1"] and stay == ["vsource.source"]
    with pytest.raises(PlanError, match="regcontrol.reg1"):
        s.apply(ops.delete(gone), "Delete")
    before = s.engine.call("state_dump")
    assert s.apply(ops.delete(gone + others), "Delete 4 objects").ok
    left = {f"{c}.{n}".lower() for c, ns in s.objects.items() for n in ns}
    assert not left & {*gone, *others} and "transformer.reg2" in left and s.check_consistency() == []
    assert s.undo() and s.engine.call("state_dump").diff(before) == []


BASE = b"""clear
new circuit.t basekv=12.47 phases=3
new line.l1 bus1=sourcebus bus2=b2 length=1 units=km
new transformer.t1 buses=[b2 b3] kvs=[12.47 4.16] kvas=[1000 1000]
new autotrans.a1 buses=[b2 b4] kvs=[12.47 4.16] kvas=[1000 1000]
new capacitor.c1 bus1=b2 kv=12.47 kvar=100
new pvsystem.p1 bus1=b2 kv=12.47 kva=100 pmpp=100
new storage.s1 bus1=b2 kv=12.47 kwrated=100
new generator.g1 bus1=b2 kv=12.47 kw=100
set voltagebases=[12.47 4.16]
calcv
"""


def test_controls_on_every_element_they_act_on(opened):
    """The engine takes what a click on an element writes, for every control and meter and every
    element they accept, also when the element is the last thing of the script."""
    ops = opened(BASE)
    s, schema = ops.s, ops.s.schema
    elements = ["Line.l1", "Transformer.t1", "AutoTrans.a1", "Capacitor.c1", "PVSystem.p1", "Storage.s1", "Generator.g1"]
    taken, creates, alone, element_of = {}, [], [], {}
    for ci in schema.classes.values():
        for k, element in enumerate(elements if attaches(schema, ci.name) and ci.name != "UPFCControl" else ()):
            try:
                create, name = ops.attach_control(ci.name, element, f"x{k}")
            except PlanError:
                continue
            (alone if ci.name == "StorageController" else creates).append(create)      # (a storage has one at most)
            element_of[f"{ci.name}.{name}".lower()] = element.partition(".")[2]
            taken.setdefault(ci.name, []).append(element.partition(".")[0])
    target = {}
    for group in [creates] + [[c] for c in alone]:
        r = s.apply(group, "attach")
        assert r.ok, r.diagnostics
        top = s.engine.call("topology")
        names = [e[0].lower() for e in top["elements"]]
        target.update({names[i]: t.lower().rpartition(".")[2] for i, t in top["targets"]})
        assert s.undo()
    assert {n: t for n, t in element_of.items() if not n.startswith("gicsource")} == target

    every = [e.partition(".")[0] for e in elements]
    assert taken.pop("RegControl") == ["Transformer", "AutoTrans"] and taken.pop("CapControl") == ["Capacitor"]
    assert taken.pop("InvControl") == ["PVSystem", "Storage"] and taken.pop("ExpControl") == ["PVSystem"]
    assert taken.pop("GICsource") == ["Line"] and taken.pop("EnergyMeter") == ["Line", "Transformer", "AutoTrans", "Capacitor"]
    assert set(taken) == {"Monitor", "Sensor", "FMonitor", "Fuse", "Relay", "Recloser", "SwtControl",
                          "StorageController", "GenDispatcher"} and all(v == every for v in taken.values())


def test_a_control_goes_after_its_element(opened, case_copy):
    """In IEEE 13, XFM1 is defined after the regulators' controls: one placed on it cannot join them."""
    ops = opened(case_copy("ieee13"))
    create, name = ops.attach_control("RegControl", "Transformer.XFM1")
    assert ops.s.apply([create], "attach").ok
    lines = [ops.s.doc.line_bytes(st).lower() for st in ops.s.doc.statements]
    at = {key: next(i for i, t in enumerate(lines) if t.startswith(key)) for key in (b"new transformer.xfm1", b"new regcontrol.regcontrol1")}
    assert at[b"new transformer.xfm1"] < at[b"new regcontrol.regcontrol1"]


def test_every_curated_name_exists():
    schema = load_schema()
    for cls, prop in curated.names():
        assert schema.cls(cls).resolve(prop).name.lower() == prop, (cls, prop)
    for cls, rule in curated.attach().items():
        for p, _v in rule["props"]:
            assert schema.cls(cls).resolve(p).name.lower() == p.lower(), (cls, p)
        assert all(schema.cls(c).name == c for c in rule["on"]) and terminal_count(schema, cls) == 0


def test_new_names_in_a_value():
    schema = load_schema()

    def renamed(cls, prop, value, buses={"650": "x"}, names={"line.a": "z", "generator.g1": "z", "pvsystem.p": "z"}):  # noqa: B006
        ci = schema.cls(cls)
        return references.rename(ci, ci.resolve(prop), value, buses, names)

    assert renamed("Transformer", "buses", "[650.1.2 RG60, 650]") == "[x.1.2 RG60, x]"
    assert renamed("Load", "bus1", "650") == "x" and renamed("RegControl", "bus", "650.3") == "x.3"
    assert renamed("Monitor", "element", "Line.A") == "Line.z" and renamed("Monitor", "element", "Load.A") == "Load.A"
    assert renamed("GenDispatcher", "GenList", "(g1 g2)") == "(z g2)"
    assert renamed("InvControl", "DERList", "[PVSystem.p, Storage.p]") == "[PVSystem.z, Storage.p]"
    assert renamed("Load", "kW", "650") == "650" and renamed("Load", "daily", "a") == "a"
