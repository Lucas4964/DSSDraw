"""The arrangement of the cables of a line: its file, what is wrong with it, and what the circuit gets."""

from __future__ import annotations

from pathlib import Path

import pytest

from dssdraw.engine.pool import EnginePool
from dssdraw.project import arrangement as arr
from dssdraw.project import cables
from dssdraw.project.arrangement import Arrangement, Conductor, Problem
from dssdraw.project.planner import Create
from dssdraw.project.session import ProjectSession
from dssdraw.project.tables import decode
from dssdraw.schema.registry import load_schema

pytestmark = pytest.mark.compat

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
MILE = 1.609344                                            # km
BIG, THIN, NEUTRAL = "336_CA_NEXANS", "4/0_CA_NEXANS", "1/0_CA_NEXANS"
BIG_LINE = "New WireData.336_ca_nexans Rac=0.206 Runits=km GMRac=6.4 GMRunits=mm diam=16.9 radunits=mm normamps=510"


@pytest.fixture(scope="module")
def pool():
    p = EnginePool(spares=1, statement_timeout=20.0)
    yield p
    p.close()


@pytest.fixture(scope="module")
def side(pool):
    """The engine that calculates, which never sees the circuit."""
    e = pool.acquire("lines")
    yield e
    e.close()


@pytest.fixture(scope="module")
def found():
    """The cables of the file."""
    return cables.read(decode((EXAMPLES / "cables_distribution.csv").read_bytes()), load_schema().cls("WireData")).cables


@pytest.fixture
def open_script(pool, tmp_path):
    opened = []

    def _open(*lines: str) -> ProjectSession:
        master = tmp_path / f"Master{len(opened)}.dss"
        master.write_bytes(("\r\n".join(["Clear", "New Circuit.x basekv=13.8", *lines]) + "\r\n").encode())
        s = ProjectSession(master, load_schema(), pool)
        s.open()
        opened.append(s)
        return s

    yield _open
    for s in opened:
        s.close()


def _rows(*rows: tuple[str, str, float, float]) -> tuple[Conductor, ...]:
    return tuple(Conductor(c, p, f"{x:g}", f"{y:g}") for c, p, x, y in rows)


def _pole(name: str = "POLE", phase: str = BIG, neutral: str = NEUTRAL, reduce: bool = True) -> Arrangement:
    return Arrangement(name, _rows((phase, "A", -0.6, 9), (neutral, "N", 0, 7.2), (phase, "C", 0.6, 9), (phase, "B", 0, 9.2)), reduce)


def _matrices(side, a: Arrangement, wires: dict, frequency="60", rho="100", earth="Carson") -> arr.Matrices:
    return arr.matrices(side.call("commands", arr.commands(a, wires, frequency, rho, earth), True))


def _create(s: ProjectSession, side, found, a: Arrangement, rho="100", earth="Carson"):
    """What OK does; and one step of Undo, and of Redo."""
    known = arr.read_circuit(s)
    wires = arr.wires_with(known, found)
    assert arr.check(a, wires) is None and arr.clash(a, known) is None
    m = _matrices(side, a, wires, known.frequency, rho, earth)
    before = _script(s)
    r = s.apply(arr.intents(a, wires, m, known.frequency, rho, known), "Line code")
    assert r.ok and not r.diagnostics, r.diagnostics
    assert s.check_consistency() == []
    after = _script(s)
    assert s.undo() and _script(s) == before
    assert s.redo() and _script(s) == after
    return m


def _script(s: ProjectSession) -> list[str]:
    return next(iter(s.buffers.values())).decode("cp1252").splitlines()


def _alone(pool, tmp_path, s: ProjectSession, *lines: str) -> dict:
    """What OpenDSS alone calculates for these lines, after the script: name -> matrices, phases, currents."""
    master = tmp_path / "run.dss"
    master.write_bytes(next(iter(s.buffers.values())))
    e = pool.acquire("verify")
    try:
        assert e.call("compile_native", str(master))[0] == 0
        for text in (*lines, "Solve"):
            r = e.call("command", text)
            assert not r.error_code, r.error_text
        out = {}
        for name in e.call("class_names")["Line"]:
            got = e.call("commands", [f"? Line.{name}.{p}" for p in ("rmatrix", "xmatrix", "cmatrix")])
            values = e.call("object_properties", "Line", name)
            out[name.lower()] = arr.matrices(got), {n.lower(): v for n, v in zip(values["names"], values["values"])}
        return out
    finally:
        e.close()


# ------------------------------------------------------------------ the file
def test_the_file_comes_back_the_same():
    for a in (_pole(), _pole(reduce=False), Arrangement("X", (Conductor(), Conductor("ALUMíNIO", "A", "-0.25", "")))):
        data = arr.write(a)
        assert arr.read(decode(data)) == a
    text = arr.write(_pole()).decode("ascii")
    assert text.splitlines()[:2] == ["name;cable;phase;x;y", "POLE;336_CA_NEXANS;A;-0,6;9"]            # as Excel wants it here
    assert arr.write(_pole(reduce=False)).decode("ascii").splitlines()[1].endswith(";no")
    assert arr.write(Arrangement("X", (Conductor("ALUMíNIO"),))).startswith(b"\xef\xbb\xbf")           # so that Excel shows the accent


@pytest.mark.parametrize("text", [
    "name;cable;phase;x;y\nmy pole;336 ca nexans;a;-0,6;9\n;1/0_CA_NEXANS;n;0;7,2\n",
    "Y,X,Fase,Cabo,Nome,color\n9,-0.6,A,336_CA_NEXANS,My Pole,red\n\n7.2,0,N,1/0_CA_NEXANS,MY_POLE,\n",
    "\ufeffnome\tcabo\tfase\tx\ty\treduce\nMY_POLE\t336_CA_NEXANS\tA\t-0,6\t9\tyes\nMY_POLE\t1/0_CA_NEXANS\tN\t0\t7,2\n",
])
def test_other_ways_to_write_it(text):
    a = arr.read(decode(text.encode()))
    assert a == Arrangement("MY_POLE", _rows((BIG, "A", -0.6, 9), (NEUTRAL, "N", 0, 7.2)))


@pytest.mark.parametrize("text, wrong", [
    ("", ("columns", "cable, phase, x, y", 1)),
    ("name;cable;x\nP;C;1\n", ("columns", "phase, y", 1)),
    ("name;cable;phase;x;y\n", ("empty", "", 1)),
    ("name;cable;phase;x;y\nP;C;A;0;9\nQ;C;A;0;9\n", ("two", "P, Q", 3)),
    ("name;cable;phase;x;y\nP;C;A;0;9\nP;C;D;0;9\n", ("phase", "D", 3)),
    ("name;cable;phase;x;y\nP;C;AB;0;9\n", ("phase", "AB", 2)),
    ("name;cable;phase;x;y\nP;C;A;zero;9\n", ("number", "zero", 2)),
])
def test_a_file_that_is_not_one(text, wrong):
    with pytest.raises(ValueError) as e:
        arr.read(text)
    assert e.value.args == wrong


# ------------------------------------------------------------ what is wrong
def test_what_is_wrong_with_the_rows(found):
    wires = arr.wires_with(arr.Known("60", {}, {}, {}), found)
    good = (BIG, "A", 0, 9)

    def problem(*rows, reduce=True):
        return arr.check(Arrangement("P", tuple(r if isinstance(r, Conductor) else _rows(r)[0] for r in rows), reduce), wires)

    assert problem(good) is None and problem((BIG.lower(), "C", 0, 9)) is None
    assert problem() == Problem(-1, 1, "nothing")
    assert problem(Conductor()) == Problem(0, 0, "no cable")
    assert problem(good, ("336", "B", 1, 9)) == Problem(1, 0, "cable", "336")
    assert problem(good, Conductor(BIG)) == Problem(1, 1, "no phase")
    assert problem(good, (BIG, "B", 1, 9), (BIG, "A", 2, 9)) == Problem(2, 1, "phase twice", "1")
    assert problem(good, Conductor(BIG, "B", "", "9")) == Problem(1, 2, "no place", "X")
    assert problem(good, Conductor(BIG, "B", "1", "")) == Problem(1, 3, "no place", "Y")
    assert problem((BIG, "A", 0, 0)) == Problem(0, 3, "ground") and problem((BIG, "A", 0, -1)).what == "ground"
    assert problem(good, (BIG, "B", 1, 9), (BIG, "N", 1, 9)) == Problem(2, 2, "same place", "2")
    assert problem((NEUTRAL, "N", 0, 7)) == Problem(-1, 1, "no phases")
    two = (good, (NEUTRAL, "N", 0, 7), (NEUTRAL, "N", 0, 11))
    assert problem(*two) is None and problem(*two, reduce=False) == Problem(-1, 1, "neutrals")


def test_near_is_not_the_same_place(found, side):
    """OpenDSS compares the distance with the two radii (8.45 mm each)."""
    wires = arr.wires_with(arr.Known("60", {}, {}, {}), found)
    near = Arrangement("P", _rows((BIG, "A", 0, 9), (BIG, "B", 0.0168, 9)))
    assert arr.check(near, wires).what == "same place"
    with pytest.raises(ValueError, match="occupy the same space"):
        _matrices(side, near, wires)
    apart = Arrangement("P", _rows((BIG, "A", 0, 9), (BIG, "B", 0.017, 9)))
    assert arr.check(apart, wires) is None and len(_matrices(side, apart, wires)[0]) == 2


def test_a_cable_of_the_circuit_without_what_it_needs(open_script):
    s = open_script("New WireData.empty", "New WireData.nosize Rac=1 Runits=km", "New WireData.r Rac=1 Runits=km GMRac=5 GMRunits=mm")
    wires = arr.read_circuit(s).wires
    assert [arr.check(Arrangement("P", _rows((n, "A", 0, 9))), wires) for n in ("empty", "nosize", "r")] == \
        [Problem(0, 0, "useless", "empty"), Problem(0, 0, "useless", "nosize"), None]


def test_values_to_show(open_script, found):
    s = open_script("New WireData.us Rac=1.12 Runits=mi GMRac=0.00446 GMRunits=ft diam=0.398 radunits=in normamps=230",
                    "New WireData.dc Rdc=0.5 Runits=km radius=5 radunits=mm emergamps=300")
    wires = arr.wires_with(arr.read_circuit(s), found)
    us, dc, csv = (wires[n] for n in ("us", "dc", BIG.lower()))
    assert (us.here, csv.here) == (True, False)
    assert (us.ohm_km, 2000 * us.radius, us.amps) == (pytest.approx(1.12 / MILE), pytest.approx(0.398 * 25.4), (230, 345))
    assert (dc.ohm_km, 2000 * dc.radius, dc.amps) == (pytest.approx(0.51), pytest.approx(10), (200, 300))
    assert (csv.ohm_km, 2000 * csv.radius, csv.amps) == (pytest.approx(0.206), pytest.approx(16.9), (510, 765))


# ---------------------------------------------------------------- the values
def _case_matrix(s: ProjectSession, name: str, prop: str) -> list[list[float]]:
    return [[float(v) for v in r] for r in arr.matrix(s.property_value("LineCode", name, prop))]


@pytest.mark.parametrize("number, order", [("601", "ABC"), ("602", "ABC"), ("603", "CB"), ("604", "AC"), ("605", "C")])
def test_the_examples_are_the_lines_of_the_ieee_13(pool, side, found, number, order):
    """The LineCodes of the case, in ohms per mile, with its phases in the order it gives them."""
    a = arr.read(decode((EXAMPLES / "arrangements" / f"IEEE_{number}.csv").read_bytes()))
    assert a.name == f"IEEE_{number}" and sorted(order) == list(a.phases)
    s = ProjectSession(EXAMPLES / "ieee13" / "IEEE13Nodeckt.dss", load_schema(), pool)
    s.open()
    try:
        wires = arr.wires_with(arr.read_circuit(s), found)
        r, x, _c = _matrices(side, a, wires)
        at = [a.phases.index(p) for p in order]
        for mine, prop in ((r, "rmatrix"), (x, "xmatrix")):
            want = _case_matrix(s, f"mtx{number}", prop)
            got = [[float(mine[i][j]) * MILE for j in at] for i in at]
            assert got == [[pytest.approx(v, rel=1e-3) for v in row] for row in want], prop
    finally:
        s.close()


def test_the_neutral_the_soil_and_the_frequency(side, found):
    wires = arr.wires_with(arr.Known("60", {}, {}, {}), found)
    r, x, c = _matrices(side, _pole(), wires)
    assert len(r) == 3 and all(m[i][j] == m[j][i] for m in (r, x, c) for i in range(3) for j in range(3))
    four = _matrices(side, _pole(reduce=False), wires)
    assert [len(m) for m in four] == [4, 4, 4] and float(four[0][3][3]) > 0.6           # the neutral, with its own resistance, last
    assert arr.apart((r, x, c), four) == float("inf")
    assert float(_matrices(side, _pole(), wires, rho="1000")[0][0][0]) > float(r[0][0])
    assert float(_matrices(side, _pole(), wires, "50")[1][0][0]) < float(x[0][0])
    models = [_matrices(side, _pole(), wires, earth=e) for e in arr.EARTH]
    assert min(arr.apart(models[i], models[j]) for i, j in ((0, 1), (0, 2), (1, 2))) > 2 * arr.SAME


def test_the_current_is_that_of_the_weakest_phase(found):
    wires = arr.wires_with(arr.Known("60", {}, {}, {}), found)
    a = Arrangement("P", _rows((BIG, "A", 0, 9), (THIN, "B", 1, 9), (NEUTRAL, "N", 0, 7)))
    assert arr.amps(a, wires) == ("380", "570")                                         # not the 510 of the first, nor the 250 of N
    wires["x"] = arr.Wire("x", (("Rac", "1"), ("Runits", "km"), ("diam", "5"), ("radunits", "mm")), False)
    assert arr.amps(Arrangement("P", _rows((BIG, "A", 0, 9), ("x", "B", 1, 9))), wires) == ("0", "0")


# --------------------------------------------------------------- the circuit
def test_a_line_with_the_line_code_and_one_with_the_geometry(open_script, side, found, pool, tmp_path):
    s = open_script("Set EarthModel=Carson", "Solve")
    m = _create(s, side, found, _pole())
    assert [ln.split()[1] for ln in _script(s) if ln.startswith("New ")] == \
        ["Circuit.x", f"WireData.{BIG}", f"WireData.{NEUTRAL}", "LineGeometry.POLE", "LineCode.POLE"]
    ends = ("bus1=sourcebus bus2=%s length=2 units=km",)
    got = _alone(pool, tmp_path, s, "New Line.code linecode=POLE " + ends[0] % "a", "New Line.geometry geometry=POLE " + ends[0] % "b")
    assert arr.apart(got["code"][0], got["geometry"][0]) < 2e-6 and arr.apart(got["code"][0], m) < 2e-6
    for of in got.values():
        assert (of[1]["phases"], of[1]["normamps"], of[1]["emergamps"]) == ("3", "510", "765")


def test_nobody_said_the_current(open_script, side, found, pool, tmp_path):
    """Not the 400 A that OpenDSS gives to a LineCode without one."""
    s = open_script("New WireData.w Rac=0.2 Runits=km diam=16 radunits=mm", "Solve")
    _create(s, side, found, Arrangement("P", _rows(("w", "A", 0, 9), (BIG, "B", 1, 9))))
    got = _alone(pool, tmp_path, s, *(f"New Line.{k} phases=2 bus1=sourcebus bus2={k} {k}=P length=1 units=km" for k in ("linecode", "geometry")))
    assert [(v["normamps"], v["emergamps"], v["phases"]) for _m, v in got.values()] == [("0", "0", "2")] * 2


def test_replaced_with_another_cable(open_script, side, found, pool, tmp_path):
    """In the place where they were, with the new cable before them, and the lines follow."""
    s = open_script("New Line.old bus1=sourcebus bus2=a length=1 units=km", "Solve")
    first = _create(s, side, found, _pole())
    assert s.apply(Create("Line", "l", (("bus1", "sourcebus"), ("bus2", "b"), ("linecode", "POLE"), ("units", "km")))).ok
    second = _create(s, side, found, _pole("pole", phase=THIN), rho="250", earth="Deri")
    names = [ln.split()[1] for ln in _script(s) if ln.startswith("New ")]
    assert sorted(names) == sorted(["Circuit.x", "Line.old", f"WireData.{BIG}", f"WireData.{NEUTRAL}", f"WireData.{THIN}",
                                    "LineGeometry.pole", "LineCode.pole", "Line.l"])
    assert names.index(f"WireData.{THIN}") < names.index("LineGeometry.pole")
    line = _alone(pool, tmp_path, s)["l"]
    assert arr.apart(line[0], second) < 2e-6 and arr.apart(line[0], first) > 0.1 and line[1]["normamps"] == "380"


@pytest.mark.parametrize("rho, earth", [("100", "Carson"), ("1000", "Deri"), ("35.5", "FullCarson")])
def test_opened_again_it_is_the_same(open_script, side, found, rho, earth):
    s = open_script(BIG_LINE, "Solve")
    m = _create(s, side, found, _pole(), rho, earth)
    known = arr.read_circuit(s)
    assert known.geometries == {"pole": ("POLE", 3, True)} and known.codes == {"pole": ("POLE", 3, "km", False)}
    o = arr.open_one(s, "pole")
    assert o.arrangement == Arrangement("POLE", tuple(_pole().ordered())) and list(known.wires) == ["336_ca_nexans", "1/0_ca_nexans"]
    assert [(c.phase, c.x, c.y) for c in o.arrangement.conductors] == [("A", "-0.6", "9"), ("B", "0", "9.2"), ("C", "0.6", "9"), ("N", "0", "7.2")]
    assert (o.rho, o.frequency) == (rho, "60") and arr.apart(o.matrices, m) < 1e-6
    fits = {e: arr.apart(_matrices(side, o.arrangement, known.wires, o.frequency, o.rho, e), o.matrices) for e in arr.EARTH}
    assert min(fits, key=fits.get) == earth and [e for e, d in fits.items() if d < arr.SAME] == [earth]


def test_geometries_that_others_wrote(open_script):
    """In feet, from a LineSpacing, with the neutral kept; and those that the table cannot show."""
    s = open_script(BIG_LINE, "New WireData.n like=336_ca_nexans",
                    "New LineSpacing.sp nconds=4 nphases=3 units=ft x=[-4 0 4 0] h=[30 30 30 25]",
                    "New LineGeometry.spaced nconds=4 nphases=3 spacing=sp wires=[336_ca_nexans 336_ca_nexans 336_ca_nexans n] reduce=yes",
                    "New LineGeometry.kept nconds=3 nphases=2 cond=1 wire=n x=-1 h=9 units=m cond=2 wire=n x=100 h=900 units=cm "
                    "cond=3 wire=n x=0 h=7 units=m",
                    "New LineGeometry.four nconds=4 nphases=4 " + " ".join(f"cond={k} wire=n x={k} h=9 units=m" for k in range(1, 5)) + " reduce=yes",
                    "New LineGeometry.half nconds=3 nphases=3 cond=1 wire=n x=0 h=9 units=m",
                    "New LineGeometry.six nconds=6 nphases=6 " + " ".join(f"cond={k} wire=n x={k} h=9 units=m" for k in range(1, 7)),
                    "New CNData.c k=13 DiaStrand=0.064 GmrStrand=0.00208 Rstrand=14.8 Runits=mi radunits=in gmrunits=ft InsLayer=0.22 "
                    "DiaIns=1.06 DiaCable=1.16 Rac=0.41 GMRac=0.0171 diam=0.567",
                    "New LineGeometry.cable nconds=1 nphases=1 cond=1 cncable=c x=0 h=-1 units=m", "Solve")
    before = s.state_dump()
    known = arr.read_circuit(s)
    assert {n: g[1:] for n, g in known.geometries.items()} == {"spaced": (3, True), "kept": (3, True), "four": (4, True), "half": (3, False),
                                                              "six": (6, False), "cable": (1, False)}
    spaced, kept = arr.open_one(s, "spaced"), arr.open_one(s, "kept")
    assert [(c.phase, c.x, c.y) for c in spaced.arrangement.conductors] == \
        [("A", "-1.2192", "9.144"), ("B", "0", "9.144"), ("C", "1.2192", "9.144"), ("N", "0", "7.62")]
    assert spaced.matrices is None and spaced.arrangement.reduce
    assert [(c.cable, c.phase, c.x, c.y) for c in kept.arrangement.conductors] == [("N", "A", "-1", "9"), ("N", "B", "1", "9"), ("N", "N", "0", "7")]
    assert not kept.arrangement.reduce and kept.arrangement.phases == "ABN"
    assert arr.open_one(s, "four").arrangement.phases == "ABCN"
    assert arr.open_one(s, "nothing") is None
    assert s.state_dump().diff(before) == [] and s.check_consistency() == []                       # it only looked


def test_a_line_code_in_miles(open_script, side, found):
    """The arrangement is compared per km, whatever the unit of the LineCode."""
    s = open_script("Solve")
    m = _create(s, side, found, _pole())
    r, x, c = ("[" + " | ".join(" ".join(f"{float(v) * MILE:.9g}" for v in row) for row in part) + "]" for part in m)
    assert s.apply(Create("LineCode", "POLE", (("nphases", "3"), ("units", "mi"), ("rmatrix", r), ("xmatrix", x), ("cmatrix", c)), instead=True)).ok
    assert arr.apart(arr.open_one(s, "POLE").matrices, m) < 1e-6
    assert arr.clash(_pole(), arr.read_circuit(s)) == Problem(-1, -1, "other unit", "mi")


def test_names_that_it_cannot_have(open_script):
    s = open_script(BIG_LINE, "New LineCode.two nphases=2 units=km", "New LineCode.three units=km", "New LineCode.nounit",
                    "New LineGeometry.one nconds=1 nphases=1 cond=1 wire=336_ca_nexans x=0 h=9 units=m", "Solve")
    known = arr.read_circuit(s)
    said = {name: arr.clash(_pole(name), known) for name in ("", "a.b", "TWO", "three", "nounit", "One", "new", "4/0 X")}
    assert said == {"": Problem(-1, -1, "no name"), "a.b": Problem(-1, -1, "name", "a.b"), "TWO": Problem(-1, -1, "other phases", "2"),
                    "three": None, "nounit": Problem(-1, -1, "other unit", "none"), "One": Problem(-1, -1, "other phases", "1"),
                    "new": None, "4/0 X": Problem(-1, -1, "name", "4/0 X")}


def test_the_geometries_of_a_real_circuit(case_copy, pool, side):
    """The 51 of circuit 24, in feet: OpenDSS gives the same line with its own geometry as with what the window reads."""
    master = case_copy("epri_ckt24")
    s = ProjectSession(master, load_schema(), pool)
    s.open()
    ref = pool.acquire("verify")
    try:
        known = arr.read_circuit(s)
        assert len(known.geometries) == 51 and all(g[2] for g in known.geometries.values())
        assert {g[1] for g in known.geometries.values()} == {1, 2, 3}
        assert ref.call("compile_native", str(master))[0] == 0
        for k, (name, phases, _shown) in enumerate(known.geometries.values()):
            a = arr.open_one(s, name).arrangement
            assert arr.check(a, known.wires) is None and len(a.phases) == phases
            got = ref.call("commands", [f"new line.own{k} bus1=sourcebus bus2=own{k} geometry={name} length=1 units=km", "solve",
                                        *(f"? line.own{k}.{p}" for p in ("rmatrix", "xmatrix", "cmatrix"))], True)
            assert arr.apart(_matrices(side, a, known.wires, earth="Deri"), arr.matrices(got)) < 1e-5, name
    finally:
        ref.close()
        s.close()
