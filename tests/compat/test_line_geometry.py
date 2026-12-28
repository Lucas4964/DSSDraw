"""A line from a geometry and a cable: which places its phases take, the LineCode that it gets, and the file of geometries."""

from __future__ import annotations

from dataclasses import replace
from itertools import permutations
from pathlib import Path

import pytest

from dssdraw.engine.pool import EnginePool
from dssdraw.project import arrangement as arr
from dssdraw.project import cables, connection
from dssdraw.project import line_geometry as geo
from dssdraw.project.arrangement import Arrangement, Conductor
from dssdraw.project.line_geometry import Choice, Made, Why
from dssdraw.project.planner import ConsoleStmt, Create, PlanError, SetProperty, Unset
from dssdraw.project.session import ProjectSession
from dssdraw.project.tables import decode
from dssdraw.schema.registry import load_schema

pytestmark = pytest.mark.compat

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
MILE = 1.609344                                            # km
BIG, THIN, NEUTRAL = "336_CA_NEXANS", "4/0_CA_NEXANS", "1/0_CA_NEXANS"
POLE = "New LineSpacing.n1 nconds=4 nphases=3 units=m x=[-0.6 0 0.6 0] h=[9 9.2 9 7.2]"
PLACES = {"A": ("-0.6", "9"), "B": ("0", "9.2"), "C": ("0.6", "9"), "N": ("0", "7.2")}
CODE = "New LineCode.own nphases=3 units=mi rmatrix=[0.3 | 0.1 0.3 | 0.1 0.1 0.3] xmatrix=[1 | 0.4 1 | 0.4 0.4 1] cmatrix=[9 | -1 9 | -1 -1 9]"
ENDS = "bus1=sourcebus%s bus2=b%s"


@pytest.fixture(scope="module")
def pool():
    p = EnginePool(spares=1, statement_timeout=20.0)
    yield p
    p.close()


@pytest.fixture(scope="module")
def calculate(pool):
    """What the program gives to these functions: the engine that never sees the circuit."""
    e = pool.acquire("lines")
    yield lambda cases: [arr.matrices(e.call("commands", c, True)) for c in cases]
    e.close()


@pytest.fixture(scope="module")
def found():
    """The cables of the file."""
    return cables.read(decode((EXAMPLES / "cables_distribution.csv").read_bytes()), load_schema().cls("WireData")).cables


@pytest.fixture
def open_script(pool, tmp_path):
    opened = []

    def _open(*lines: str, circuit: str = "New Circuit.x basekv=13.8") -> ProjectSession:
        master = tmp_path / f"Master{len(opened)}.dss"
        master.write_bytes(("\r\n".join(["Clear", circuit, *lines]) + "\r\n").encode())
        s = ProjectSession(master, load_schema(), pool)
        s.open()
        opened.append(s)
        assert not s.doc.report.errors
        return s

    yield _open
    for s in opened:
        s.close()


@pytest.fixture
def ieee13(pool):
    s = ProjectSession(EXAMPLES / "ieee13" / "IEEE13Nodeckt.dss", load_schema(), pool)
    s.open()
    yield s
    s.close()


def _script(s: ProjectSession) -> list[str]:
    return next(iter(s.buffers.values())).decode("cp1252").splitlines()


def _values(s: ProjectSession, line: str, *props: str) -> list[str]:
    return [s.property_value("Line", line, p).lower() for p in props]


def _per_km(s: ProjectSession, line: str) -> arr.Matrices:
    """R, X and C of a line, whatever the unit it is in."""
    k = 1000 / arr.METRES.get(_values(s, line, "units")[0], 1000.0)
    return tuple([[str(float(v) * k) for v in row] for row in arr.matrix(s.property_value("Line", line, p))]
                 for p in ("rmatrix", "xmatrix", "cmatrix"))


def _by_hand(calculate, found, letters: str, phase: str = BIG, neutral: str = "", keep: bool = False) -> arr.Matrices:
    """What the window of the LineCodes gives, with each cable typed: the phases go in the order A, B, C."""
    rows = [Conductor(phase if p != "N" else neutral or phase, p, *PLACES[p]) for p in letters + "N"]
    wires = arr.wires_with(arr.Known("60", {}, {}, {}), found)
    return calculate([arr.commands(Arrangement("P", tuple(rows), not keep), wires, "60", "100", "Carson")])[0]


def _apply(s: ProjectSession, intents, label="Geometry and cable"):
    """One edit, without anything to say about it; and one step of Undo, and of Redo."""
    before = _script(s)
    r = s.apply(intents, label)
    assert r.ok and not r.diagnostics, r.diagnostics
    assert s.check_consistency() == []
    after = _script(s)
    assert s.undo() and _script(s) == before
    assert s.redo() and _script(s) == after


def _fill(s, lines, choice, found, calculate) -> geo.Filled:
    f = geo.fill(s, lines, choice, found, calculate)
    if f.intents:
        _apply(s, f.intents)
    return f


def _write(s, lines, values: dict[str, str], found, calculate, choice=None) -> geo.Filled:
    f = geo.edits(s, lines, list(values.items()), choice, found, calculate)
    if f.intents:
        _apply(s, f.intents)
    return f


# ----------------------------------------------------------------- the lines
def _line(letters: str, *more: str, name: str = "l", nodes: str | None = None) -> str:
    nodes = "".join("." + connection.NODES[c] for c in letters) if nodes is None else nodes
    return " ".join([f"New Line.{name} phases={len(letters)}", ENDS % (nodes, nodes), *more])


def test_the_phases_choose_the_places(open_script, found, calculate):
    lines = ["A", "B", "C", "AB", "BC", "AC", "ABC"]
    s = open_script(POLE, *(_line(p, "length=2", name=p) for p in lines), "Solve")
    f = _fill(s, lines, Choice("n1", BIG), found, calculate)
    assert f.codes == {p: f"N1-{BIG}-{p}" for p in lines} and not f.stays
    for p in lines:
        assert _values(s, p, "phases", "linecode", "units", "length", "normamps") == \
            [str(len(p)), f"N1-{BIG}-{p}".lower(), "km", "2", "510"]
        assert arr.apart(_per_km(s, p), _by_hand(calculate, found, p)) < 1e-5, p


def test_in_the_order_of_the_nodes(open_script, found, calculate):
    """The first row of the LineCode is the first node of the line, whatever phase it is."""
    lines = ["".join(p) for n in (2, 3) for p in permutations("ABC", n)] + ["BN", "CBN", "ABCN", "CABN"]
    s = open_script(POLE, *(_line(p, name=p) for p in lines), "Solve")
    f = _fill(s, lines, Choice("N1", BIG, NEUTRAL), found, calculate)
    assert f.codes == {p: f"N1-{BIG}+{NEUTRAL}-{p}" for p in lines}
    for p in lines:
        phases = "".join(sorted(p.strip("N")))
        want = _by_hand(calculate, found, phases, neutral=NEUTRAL, keep="N" in p)
        at = [(phases + "N").index(c) for c in p]
        assert arr.apart(_per_km(s, p), tuple([[m[i][j] for j in at] for i in at] for m in want)) < 1e-5, p


def test_what_goes_in_the_script(open_script, found, calculate):
    s = open_script(POLE, _line("BC", "length=2"), "Solve")
    _fill(s, ["l"], Choice("n1", BIG), found, calculate)
    assert [ln.split()[1] for ln in _script(s) if ln.startswith("New ")] == \
        ["Circuit.x", f"WireData.{BIG}", f"LineGeometry.N1-{BIG}-BC", f"LineCode.N1-{BIG}-BC", "LineSpacing.n1", "Line.l"]
    assert _script(s)[-2].endswith(f" linecode=N1-{BIG}-BC length=2 units=km")


def test_the_neutral(open_script, found, calculate):
    s = open_script(POLE, "New LineSpacing.alone nconds=3 nphases=3 units=m x=[-0.6 0 0.6] h=[9 9.2 9]",
                    *(_line("ABC", name=n) for n in ("same", "other", "written", "none")), "Solve")
    for line, choice in (("same", Choice("N1", BIG)), ("other", Choice("N1", BIG, NEUTRAL)), ("written", Choice("N1", BIG, BIG.lower())),
                         ("none", Choice("ALONE", BIG, NEUTRAL))):
        assert not _fill(s, [line], choice, found, calculate).stays
    assert [_values(s, n, "linecode")[0] for n in ("same", "other", "written", "none")] == \
        [f"n1-{BIG}-abc".lower(), f"n1-{BIG}+{NEUTRAL}-abc".lower(), f"n1-{BIG}-abc".lower(), f"alone-{BIG}-abc".lower()]
    r = {n: _per_km(s, n) for n in ("same", "other", "none")}
    assert arr.apart(r["same"], _by_hand(calculate, found, "ABC")) < 1e-5
    assert arr.apart(r["other"], _by_hand(calculate, found, "ABC", neutral=NEUTRAL)) < 1e-5
    assert min(arr.apart(r[a], r[b]) for a, b in (("same", "other"), ("same", "none"), ("other", "none"))) > 0.05


def test_a_geometry_with_fewer_phases(open_script, found, calculate):
    """For any line with as many phases, in the order A, B, C."""
    lines = ["A", "C", "AB", "BC", "CB", "ABC"]
    s = open_script("New LineSpacing.m1 nconds=2 nphases=1 units=m x=[0 0] h=[10 8]",
                    "New LineSpacing.m2 nconds=3 nphases=2 units=m x=[-1 1 0] h=[9 9.5 8]", *(_line(p, name=p) for p in lines), "Solve")
    for geometry, serves in (("M1", lines[:2]), ("M2", lines[2:5])):
        f = _fill(s, lines, Choice(geometry, BIG), found, calculate)
        assert list(f.codes) == serves
        assert f.stays == [geo.Stays(p, Why("phases", (geometry, geometry[1]))) for p in lines if p not in serves]
    wires = arr.wires_with(arr.Known("60", {}, {}, {}), found)
    for p in lines[:5]:
        rows = [Conductor(BIG, c, *at) for c, at in zip(sorted(p), (("0", "10"),) if len(p) == 1 else (("-1", "9"), ("1", "9.5")))]
        a = Arrangement("P", (*rows, Conductor(BIG, "N", "0", "8")))
        want = calculate([arr.commands(a, wires, "60", "100", "Carson")])[0]
        at = [sorted(p).index(c) for c in p]
        assert arr.apart(_per_km(s, p), tuple([[m[i][j] for j in at] for i in at] for m in want)) < 1e-5, p


def test_several_lines_share_the_line_codes(open_script, found, calculate):
    lines = {"a": "ABC", "b": "ABC", "c": "BC", "d": "CB", "e": "A"}
    s = open_script(POLE, *(_line(p, name=n) for n, p in lines.items()), "Solve")
    asked = []
    f = _fill(s, lines.keys(), Choice("N1", BIG, NEUTRAL), found, lambda cases: asked.append(len(cases)) or calculate(cases))
    assert asked == [4] and f.codes == {n: f"N1-{BIG}+{NEUTRAL}-{p}" for n, p in lines.items()}
    assert len(s.objects["LineCode"]) == len(s.objects["LineGeometry"]) == 4 and len(s.objects["WireData"]) == 2
    before = _script(s)
    assert not _fill(s, lines.keys(), Choice("n1", BIG.lower(), NEUTRAL), found, calculate).intents       # as they are
    assert not _fill(s, lines.keys(), Choice(), found, calculate).intents and _script(s) == before
    f = _fill(s, lines.keys(), Choice(cable=THIN), found, calculate)                                      # the rest, each has its own
    assert f.codes == {n: f"N1-{THIN}+{NEUTRAL}-{p}" for n, p in lines.items()}
    f = _fill(s, ["a"], Choice(neutral=""), found, calculate)
    assert f.codes == {"a": f"N1-{THIN}-ABC"}


def test_one_that_is_in_the_circuit_is_taken_as_it_is(open_script, found, calculate):
    """With what somebody changed in it, such as the soil in the other window."""
    s = open_script(POLE, _line("ABC", name="a"), _line("ABC", name="b"), "Solve")
    _fill(s, ["a"], Choice("N1", BIG), found, calculate)
    name = f"N1-{BIG}-ABC"
    assert s.apply(SetProperty("LineCode", name, "normamps", "123")).ok
    f = _fill(s, ["b"], Choice("N1", BIG), found, lambda cases: pytest.fail("calculated again"))
    assert f.codes == {"b": name} and _values(s, "b", "normamps") == ["123"]
    s = open_script(POLE, f"New LineCode.{name} nphases=2 units=km", _line("ABC"), "Solve")
    assert _fill(s, ["l"], Choice("N1", BIG), found, calculate).stays == [geo.Stays("l", Why("taken", (name, "2")))]


# ----------------------------------------------- what the line has of its own
@pytest.mark.parametrize("more", [(), ("~ r0=0.9 x0=2",), ("Edit Line.%s r1=0.9 normamps=80",), ("Line.%s.x1=0.9",), ("r1=0.7 x1=0.8",)])
def test_its_own_impedance_goes_away(open_script, found, calculate, more):
    """OpenDSS would go on with it, and the LineCode would be only a name in the line."""
    lines = {f"l{k}": own for k, own in enumerate([
        "length=0.5 units=km r1=0.3 x1=0.6 r0=0.7 x0=1.5 c1=10 c0=5", "r1=0.3, x1=0.6, length=0.5 r0=0.7,x0=1.5 units=km",
        "units=km length=0.5 rmatrix=[1 | 0 1 | 0 0 1] xmatrix=(1 | 0 1 | 0 0 1)", "r1=0.3 0.6 0.7 1.5 10 5 length=0.5 units=km",
        "linecode=own length=0.5 units=km r1=0.4", "geometry=g length=0.5 units=km", "spacing=n1 wires=[w w w w] length=0.5 units=km",
        "length=0.5 units=km B1=3 b0=2 normamps=77 emergamps=99", "length=0.5 units=km"])}
    s = open_script("New WireData.w Rac=0.2 Runits=km diam=16 radunits=mm", POLE, CODE,
                    "New LineGeometry.g nconds=4 nphases=3 spacing=n1 wires=[w w w w] reduce=yes",
                    *(t for n, own in lines.items() for t in (_line("ABC", own, name=n), *(m.replace("%s", n) for m in more))), "Solve")
    f = _fill(s, list(lines), Choice("N1", BIG), found, calculate)
    assert f.codes == dict.fromkeys(lines, f"N1-{BIG}-ABC")
    want = _by_hand(calculate, found, "ABC")
    for n, own in lines.items():
        assert arr.apart(_per_km(s, n), want) < 1e-5, own
        assert _values(s, n, "linecode", "length", "units", "normamps", "emergamps") == \
            [f"n1-{BIG}-abc".lower(), "0.5", "km", "510", "765"], own
    assert not _fill(s, list(lines), Choice("N1", BIG), found, calculate).intents


def test_nothing_after_what_goes_away(open_script, found, calculate):
    """The line ends there, and the LineCode and the unit come in its place."""
    lines = {f"l{k}": own for k, own in enumerate(["normamps=77", "r1=0.3 x1=0.6 normamps=77", "normamps=77 emergamps=99 r1=0.3",
                                                   "r1=0.3", "length=2 normamps=77", "normamps=77 length=2 r1=0.3 emergamps=99"])}
    s = open_script(POLE, *(_line("ABC", own, name=n) for n, own in lines.items()), "Solve")
    f = _fill(s, list(lines), Choice("N1", BIG), found, calculate)
    assert f.codes.keys() == lines.keys()
    want = [_line("ABC", f"linecode=N1-{BIG}-ABC {'length=2 ' * ('length' in own)}units=km", name=n) for n, own in lines.items()]
    assert [ln for ln in _script(s) if ln in want] == want
    assert all(_values(s, n, "units", "normamps", "emergamps") == ["km", "510", "765"] for n in lines)


def test_what_the_same_edit_writes(open_script, found, calculate):
    """Phases, switch, unit and current that somebody types together: they count, and they stay."""
    s = open_script(POLE, _line("ABC", "r1=0.3 normamps=77", name="l"), "Solve")
    said = {"bus1": "sourcebus.3.1", "phases": "2", "normamps": "88", "units": "ft"}
    f = geo.fill(s, ["l"], Choice("N1", BIG), found, calculate, said)
    assert f.codes == {"l": f"N1-{BIG}-CA"} and Unset("Line", "l", ("r1",), force=True) in f.intents
    assert SetProperty("Line", "l", "units", "km") not in f.intents
    _apply(s, f.intents + [SetProperty("Line", "l", p, v) for p, v in {**said, "bus2": "b.3.1"}.items()])
    assert _values(s, "l", "linecode", "phases", "normamps", "units") == [f"n1-{BIG}-ca".lower(), "2", "88", "ft"]
    f = geo.fill(s, ["l"], Choice("N1", BIG), found, calculate, {"switch": "yes"})
    assert f.stays == [geo.Stays("l", Why("switch"))]


def test_the_current_stays_if_the_cable_says_none(open_script, found, calculate):
    lines = {"before": "normamps=77 emergamps=99 length=1 units=km", "after": "length=1 units=km normamps=77 emergamps=99",
             "code": "linecode=own normamps=77 emergamps=99", "none": "length=1 units=km"}
    s = open_script("New WireData.w Rac=0.2 Runits=km diam=16 radunits=mm", POLE, CODE.replace("units=mi", "units=km normamps=55 emergamps=66"),
                    *(_line("ABC", own, name=n) for n, own in lines.items()), _line("ABC", "length=1 units=km", name="edit"),
                    "Edit Line.edit normamps=77", "Line.edit.emergamps=99", "Solve")
    f = _fill(s, [*lines, "edit"], Choice("N1", "w"), found, calculate)
    assert len(f.codes) == 5
    assert {n: _values(s, n, "normamps", "emergamps") for n in f.codes} == {n: ["77", "99"] if n != "none" else ["0", "0"] for n in f.codes}


def test_what_cannot_be_taken_out(open_script, found, calculate):
    s = open_script(POLE, _line("ABC", "length=1", name="batch"), _line("ABC", "r1=0.3 0.6 length=1", name="ok"), "BatchEdit Line.ba r1=0.5",
                    "New Line.pos sourcebus x", _line("BC", name="fine"), "Solve")
    f = _fill(s, ["batch", "ok", "fine"], Choice("N1", BIG), found, calculate)
    assert f.codes.keys() == {"ok", "fine"} and [(x.name, x.why.what) for x in f.stays] == [("batch", "own")]
    assert "Master0.dss:6" in f.stays[0].why.about[0]
    with pytest.raises(PlanError, match="does not have the name of its property"):                # bus2 would become bus1
        s.apply(Unset("Line", "pos", ("bus1",)))


def test_the_length_goes_on_being_the_same(open_script, found, calculate):
    """A line without a unit has its length in the one of its LineCode."""
    s = open_script(POLE, CODE, "New LineCode.nounit nphases=3 r1=0.2 x1=0.4", _line("ABC", "linecode=own length=0.5", name="mile"),
                    _line("ABC", "linecode=own length=500 units=ft", name="feet"), _line("ABC", "linecode=nounit length=3", name="none"),
                    _line("ABC", "length=4", name="bare"), _line("ABC", "units=mi length=2 r1=0.4 x1=0.5", name="undone"), "Solve")
    lines = ["mile", "feet", "none", "bare", "undone"]
    assert _values(s, "undone", "units") == ["none"]                       # r1 had taken it away
    f = _fill(s, lines, Choice("N1", BIG), found, calculate)
    assert f.codes.keys() == set(lines)
    assert {n: tuple(_values(s, n, "length", "units")) for n in lines} == \
        {"mile": ("0.5", "mi"), "feet": ("500", "ft"), "none": ("3", "km"), "bare": ("4", "km"), "undone": ("2", "mi")}
    want = _by_hand(calculate, found, "ABC")
    assert max(arr.apart(_per_km(s, n), want) for n in lines) < 1e-5


def test_the_lines_that_stay(open_script, found, calculate):
    s = open_script(POLE, "New LineSpacing.shield nconds=5 nphases=3 units=m x=[-0.6 0 0.6 0 0] h=[9 9.2 9 7.2 11]",
                    "New LineSpacing.alone nconds=3 nphases=3 units=m x=[-0.6 0 0.6] h=[9 9.2 9]",
                    _line("ABC", "switch=yes", name="sw"), _line("AB", name="five", nodes=".1.5"), _line("ABC", name="ground", nodes=".1.2.0"),
                    "New Line.six phases=6 bus1=sourcebus.1.2.3.4.5.6 bus2=b.1.2.3.4.5.6", _line("ABCN", name="four"),
                    _line("AB", name="first", nodes=".4.1"), _line("ABC", name="good"), "Solve")
    before = _script(s)

    def why(line, choice):
        f = _fill(s, [line], choice, found, calculate)
        assert not f.codes and not f.intents and [x.name for x in f.stays] == [line]
        return f.stays[0].why

    one = Choice("N1", BIG)
    assert why("sw", one) == Why("switch")
    assert why("five", one) == Why("nodes", ("sourcebus.1.5", "2")) and why("ground", one) == Why("nodes", ("sourcebus.1.2.0", "3"))
    assert why("six", one).what == why("first", one).what == "nodes"
    assert why("four", Choice("SHIELD", BIG)) == Why("neutrals", ("SHIELD",)) and why("four", Choice("ALONE", BIG)) == Why("no neutral", ("ALONE",))
    assert why("good", Choice()) == Why("no geometry") and why("good", Choice("N1")) == Why("no cable")
    assert why("good", Choice("N2", BIG)) == Why("geometry", ("N2",)) and why("good", Choice("N1", "336")) == Why("cable", ("336",))
    assert why("good", Choice("N1", BIG, "1/0")) == Why("cable", ("1/0",))
    assert _script(s) == before
    f = _fill(s, ["sw", "good", "five"], one, found, calculate)                       # the others get theirs
    assert f.codes.keys() == {"good"} and [x.name for x in f.stays] == ["sw", "five"]
    with pytest.raises(PlanError, match="does not exist"):
        geo.fill(s, ["nobody"], one, found, calculate)


def test_places_that_do_not_serve(open_script, found, calculate):
    s = open_script("New LineSpacing.low nconds=1 nphases=1 units=m x=[0] h=[-1]", "New LineSpacing.near nconds=2 nphases=1 units=mm x=[0 9] h=[9000 9000]",
                    "New WireData.empty", _line("A"), "Solve")
    assert _fill(s, ["l"], Choice("LOW", BIG), found, calculate).stays[0].why == Why("ground", ("LOW",))
    assert _fill(s, ["l"], Choice("NEAR", BIG), found, calculate).stays[0].why == Why("same place", ("NEAR",))
    assert _fill(s, ["l"], Choice("NEAR", "empty"), found, calculate).stays[0].why == Why("useless", ("EMPTY",))
    assert _fill(s, ["l"], Choice("NEAR", "1/0_CA_NEXANS"), found, lambda cases: ["it did not work"] * len(cases)).stays[0].why.what == "same place"


def test_opendss_does_not_calculate(open_script, found):
    s = open_script(POLE, _line("A"), _line("BC", name="m"), "Solve")
    f = geo.fill(s, ["l", "m"], Choice("N1", BIG), found, lambda cases: ["no", "neither"])
    assert not f.intents and not f.codes and [x.why for x in f.stays] == [Why("engine", ("no",)), Why("engine", ("neither",))]


def test_a_line_code_written_below_the_lines(open_script, found, calculate):
    """The new ones go before the lines: OpenDSS reads from the top."""
    s = open_script(POLE, _line("ABC", name="a"), "New WireData.w Rac=1 Runits=km diam=5 radunits=mm", "New LineCode.late nphases=3 units=km",
                    _line("ABC", "linecode=late", name="b"), "Solve")
    f = _fill(s, ["a", "b"], Choice("N1", BIG), found, calculate)
    assert f.codes.keys() == {"a", "b"}
    heads = [ln.split()[1] for ln in _script(s) if ln.startswith("New ")]
    assert heads.index(f"LineCode.N1-{BIG}-ABC") < heads.index("Line.a")


# ------------------------------------------------- the phases and the LineCode
SEQ = "New LineCode.seq nphases=3 units=km r1=0.2 x1=0.4 r0=0.5 x0=1.2 c1=10 c0=5 normamps=300"
FULL = "New LineCode.full nphases=3 units=km rmatrix=[1 | 0.1 1 | 0.1 0.1 1] xmatrix=[2 | 0.2 2 | 0.2 0.2 2]"
TWO = "New LineCode.two nphases=2 units=ft rmatrix=[1 | 0.1 1] xmatrix=[2 | 0.2 2] normamps=200"
ONE = "New LineCode.one nphases=1 units=km r1=0.3 x1=0.5"


def _reconnect(s, letters: str, line: str = "l") -> dict[str, str]:
    """What the Connection window writes for these phases."""
    c = connection.read(s, "Line", line)
    return {i.prop: i.value for i in connection.changes(c, c.with_letters(0, letters))}


def test_other_phases_of_one_that_they_made(open_script, found, calculate):
    """The same geometry and cable, on the new ones; what somebody wrote of the line stays."""
    s = open_script(POLE, _line("ABC"), "Solve")
    _fill(s, ["l"], Choice("N1", BIG, NEUTRAL), found, calculate)
    s.apply([SetProperty("Line", "l", "normamps", "77")], "x")
    for letters in ("BC", "A", "CA", "ABCN", "ABC"):
        f = _write(s, ["l"], _reconnect(s, letters), found, calculate)
        assert f.codes == {"l": f"N1-{BIG}+{NEUTRAL}-{letters}"} and not f.stays
        assert _values(s, "l", "phases", "linecode", "normamps") == [str(len(letters)), f"n1-{BIG}+{NEUTRAL}-{letters}".lower(), "77"]
        assert connection.read(s, "Line", "l").letters(0) == connection.read(s, "Line", "l").letters(1) == letters
        assert arr.apart(_per_km(s, "l"), _by_hand(calculate, found, letters.rstrip("N"), neutral=NEUTRAL, keep="N" in letters)) < 2e-5 or letters == "CA"
    f = _write(s, ["l"], {"bus1": "sourcebus.1.2.3", "length": "2"}, found, calculate)                 # they are the same
    assert not f.codes and _values(s, "l", "linecode", "length") == [f"n1-{BIG}+{NEUTRAL}-abc".lower(), "2"]


def test_other_phases_of_one_that_nobody_knows(open_script, found, calculate):
    """OpenDSS would go on with three phases, or refuse the edit without saying why: nothing is written."""
    s = open_script(POLE, FULL, _line("ABC", "linecode=full", name="full"), _line("ABC", name="made"), _line("ABC", name="none"), "Solve")
    _fill(s, ["made"], Choice("N1", BIG), found, calculate)
    before = _script(s)
    for lines in (["full"], ["made", "full"]):
        assert _write(s, lines, {"phases": "2"}, found, calculate) == geo.Filled([], {}, [geo.Stays("full", Why("conductors", ("FULL", "3", "2")))])
    f = _write(s, ["made"], _reconnect(s, "ABCN", "made") | {"bus1": "sourcebus.1.2.3.5"}, found, calculate)
    assert not f.intents and [x.why.what for x in f.stays] == ["nodes"] and _script(s) == before
    assert _write(s, ["none", "made"], {"phases": "2"}, found, calculate).codes == {"made": f"N1-{BIG}-AB"}
    assert _values(s, "none", "phases", "linecode") == ["2", ""] and _values(s, "made", "phases") == ["2"]
    f = _write(s, ["full"], {"phases": "3", "bus1": "sourcebus.3.2.1"}, found, calculate)               # it is for any three
    assert f.intents and _values(s, "full", "phases", "linecode", "bus1") == ["3", "full", "sourcebus.3.2.1"]


def test_a_line_code_of_another_number_of_phases(open_script, found, calculate):
    """It goes to the lines that can have it, in the place of the impedance of their own."""
    s = open_script(FULL, TWO, SEQ, ONE, _line("ABC", "linecode=full length=3", name="abc"), _line("BC", "r1=9 x1=9 length=3", name="bc"),
                    _line("AN", "length=3", name="an"), _line("A", name="a"), "New Line.like like=bc bus2=c.2.3", "Solve")
    f = _write(s, ["abc", "bc", "an", "like"], {"linecode": "two", "length": "4"}, found, calculate)
    assert f.codes == dict.fromkeys(["bc", "an", "like"], "two") and f.stays == [geo.Stays("abc", Why("conductors", ("TWO", "2", "3")))]
    assert [_values(s, n, "linecode", "phases", "length") for n in ("abc", "bc", "an")] == [["full", "3", "4"], ["two", "2", "4"], ["two", "2", "4"]]
    assert not any("r1=9" in ln for ln in _script(s)) and len({_values(s, n, "rmatrix")[0] for n in ("bc", "an", "like")}) == 1
    before = _script(s)
    for lines, code in ((["abc"], "two"), (["abc"], "one"), (["a"], "full"), (["a", "bc"], "full")):
        f = _write(s, lines, {"linecode": code, "length": "5"}, found, calculate)
        assert not f.intents and [x.name for x in f.stays] == lines and _script(s) == before
    f = _write(s, ["abc"], {"linecode": "two"} | _reconnect(s, "CA", "abc"), found, calculate)          # with the phases that it is for
    assert f.codes == {"abc": "two"} and _values(s, "abc", "linecode", "phases", "bus1") == ["two", "2", "sourcebus.3.1"]


@pytest.mark.parametrize("text", ["phases=3 %s linecode=seq", "%s linecode=seq", "linecode=seq phases=3 %s", "phases=3 %s\r\n~ linecode=seq"])
def test_a_line_code_for_any_number_of_phases(open_script, found, calculate, text):
    """One that r1, x1, r0 and x0 give.  The phases go after it, or OpenDSS takes the ones of the LineCode."""
    s = open_script(SEQ, SEQ.replace(".seq", ".other").replace("r1=0.2", "r1=0.25"),
                    "New Line.l " + text.replace("linecode=seq", "linecode=seq length=2 units=km") % (ENDS % ("", "")), "Solve")
    for letters, r in (("BC", "[0.3 |0.1 0.3 ]"), ("A", "[0.2 ]"), ("ABC", "[0.3 |0.1 0.3 |0.1 0.1 0.3 ]")):
        assert not _write(s, ["l"], _reconnect(s, letters), found, calculate).stays
        assert _values(s, "l", "phases", "linecode", "rmatrix", "length", "units") == [str(len(letters)), "seq", r, "2", "km"]
        assert connection.read(s, "Line", "l").letters(1) == letters
    _write(s, ["l"], _reconnect(s, "B"), found, calculate)
    assert _write(s, ["l"], {"linecode": "other"}, found, calculate).codes == {"l": "other"}
    assert _values(s, "l", "phases", "linecode", "r1") == ["1", "other", "0.25"]


def test_a_line_without_a_line_code(open_script, found, calculate):
    """The property goes out of the script: OpenDSS stops reading the line at an empty value."""
    s = open_script(FULL, _line("ABC", "linecode=full length=2 units=km"), "Solve")
    f = _write(s, ["l"], {"linecode": ""} | _reconnect(s, "BC"), found, calculate)
    assert not f.stays and _values(s, "l", "linecode", "phases", "length", "units", "r1") == ["", "2", "2", "km", "0.058"]
    assert "linecode" not in _script(s)[-2]


def test_a_line_that_is_being_drawn(open_script, found, calculate):
    s = open_script(POLE, "New LineCode.n1-4/0_CA_NEXANS-B nphases=1 units=mi", "Solve")
    made, props, why = geo.for_new(s, "BC", Choice("N1", BIG, NEUTRAL), found, calculate)
    assert props == (("linecode", f"N1-{BIG}+{NEUTRAL}-BC"), ("units", "km")) and why is None
    phases, buses, extra = connection.for_new(s.schema.cls("Line"), "BC", ["sourcebus", "b"])
    _apply(s, [*made, Create("Line", "l", (("phases", str(phases)), ("bus1", buses[0]), ("bus2", buses[1]), *extra, *props))], "New Line")
    assert _values(s, "l", "phases", "bus1", "linecode", "units") == ["2", "sourcebus.2.3", f"n1-{BIG}+{NEUTRAL}-bc".lower(), "km"]
    assert geo.for_new(s, "BC", Choice("N1", BIG, NEUTRAL), found, calculate) == ([], props, None)                   # it is there now
    assert geo.for_new(s, "B", Choice("N1", THIN), found, calculate) == ([], (("linecode", f"N1-{THIN}-B"), ("units", "mi")), None)
    assert geo.for_new(s, "ABC", Choice("N2", BIG), found, calculate) == ([], (), Why("geometry", ("N2",)))
    assert geo.for_new(s, "ABC", Choice("N1", BIG), found, lambda cases: ["no"]) == ([], (), Why("engine", ("no",)))


# ------------------------------------------------------------------ IEEE 13
CASE = {"601": ("556_ACSR_26/7_KERSTING", "4/0_ACSR_6/1_KERSTING"), "602": ("4/0_ACSR_6/1_KERSTING", ""),
        "603": ("1/0_ACSR_KERSTING", ""), "604": ("1/0_ACSR_KERSTING", ""), "605": ("1/0_ACSR_KERSTING", "")}


def test_the_lines_of_the_ieee_13(ieee13, found, calculate):
    """With its geometries and cables they have the impedances of the case, and the solution is the same one."""
    s = ieee13
    geometries = [arr.read(decode((EXAMPLES / "arrangements" / f"IEEE_{n}.csv").read_bytes())) for n in CASE]
    s.apply(geo.changes(s, [("", replace(g, conductors=tuple(replace(c, cable="") for c in g.conductors))) for g in geometries], calculate)[0])
    now = s.engine.call("class_values", "Line", ("linecode", "units", "length"))
    before = {n: _per_km(s, n) if v[1] != "none" else None for n, v in now.items()}
    for number, (phase, neutral) in CASE.items():
        lines = [n for n, v in now.items() if v[0].lower() == f"mtx{number}"]
        assert lines
        f = _fill(s, lines, Choice(f"IEEE_{number}", phase, neutral), found, calculate)
        assert f.codes.keys() == set(lines) and not f.stays
        for n in lines:
            for mine, theirs in zip(_per_km(s, n)[:2], before[n][:2]):
                assert [[pytest.approx(float(v), rel=1e-3) for v in row] for row in theirs] == [[float(v) for v in row] for row in mine], n
    after = s.engine.call("class_values", "Line", ("linecode", "units", "length"))
    assert {n: v[1:] for n, v in after.items()} == {n: v[1:] for n, v in now.items()}


# --------------------------------------------------------- the geometries
def _geometry(name: str, **places: tuple[str, str]) -> Arrangement:
    return Arrangement(name, tuple(Conductor("", p[0], *at) for p, at in places.items()))


N1 = _geometry("N1", **PLACES)


def test_read_from_the_circuit(open_script):
    s = open_script(POLE, "New LineSpacing.ID-500 nconds=4 nphases=3 units=ft x=[0 2.5 7 4] h=[29 29 29 25]",
                    "New LineSpacing.m1 nconds=1 nphases=1 units=m x=[0] h=[10]", "New LineSpacing.none nconds=1 nphases=1 x=[1] h=[10]",
                    "New LineSpacing.six nconds=6 nphases=6 units=m x=[1 2 3 4 5 6] h=[9 9 9 9 9 9]", "Solve")
    before = s.state_dump()
    got = geo.read_circuit(s)
    assert list(got) == ["n1", "id-500", "m1", "none"] and got["n1"] == N1
    assert got["id-500"] == _geometry("ID-500", A=("0", "8.8392"), B=("0.762", "8.8392"), C=("2.1336", "8.8392"), N=("1.2192", "7.62"))
    assert got["m1"].conductors == (Conductor("", "A", "0", "10"),)
    assert got["none"].conductors == (Conductor("", "A", "0.3048", "3.048"),)                    # nobody said: feet, for OpenDSS
    assert s.state_dump().diff(before) == []
    assert geo.read_circuit(open_script("Solve")) == {}


def test_put_in_the_circuit_and_read_again(open_script, calculate):
    s = open_script("Solve")
    m2 = _geometry("M2", N=("0", "8"), B=("1", "9.5"), A=("-1", "9"))
    intents, stays = geo.changes(s, [("", N1), ("", m2)], calculate)
    _apply(s, intents, "Line geometries")
    assert not stays and [ln for ln in _script(s) if "LineSpacing" in ln] == \
        ["New LineSpacing.N1 nconds=4 nphases=3 units=m x=[-0.6 0 0.6 0] h=[9 9.2 9 7.2]",
         "New LineSpacing.M2 nconds=3 nphases=2 units=m x=[-1 1 0] h=[9 9.5 8]"]
    assert geo.read_circuit(s) == {"n1": N1, "m2": Arrangement("M2", tuple(m2.ordered()))}
    assert geo.changes(s, [("N1", N1), ("M2", m2)], calculate) == ([], [])                       # as they are
    intents, _stays = geo.changes(s, [("m2", m2)], calculate)
    _apply(s, intents, "Line geometries")
    assert list(geo.read_circuit(s)) == ["m2"]


def test_one_that_changes_takes_its_lines(open_script, found, calculate):
    lines = {"a": "ABC", "b": "BC", "c": "CB", "d": "A", "e": "ABCN"}
    s = open_script(POLE, "New LineSpacing.other nconds=1 nphases=1 units=m x=[0] h=[9]", *(_line(p, name=n) for n, p in lines.items()), "Solve")
    _fill(s, list(lines), Choice("N1", BIG, NEUTRAL), found, calculate)
    code = f"N1-{BIG}+{NEUTRAL}-"
    assert s.apply([SetProperty("LineCode", f"{code}ABC", "rho", "500")]).ok
    before = {n: _per_km(s, n) for n in lines}
    text = {n: ln for ln in _script(s) for n in lines.values() if f"LineCode.{code}{n} " in ln}
    moved = _geometry("N1", **PLACES | {"A": ("-1.5", "9")})
    asked = []
    intents, stays = geo.changes(s, [("n1", moved), ("OTHER", geo.read_circuit(s)["other"])], lambda c: asked.append(c) or calculate(c))
    assert not stays and len(asked[0]) == 3 and [any("rho=500" in x for x in c) for c in asked[0]].count(True) == 1
    _apply(s, intents, "Line geometries")
    after = {n: _per_km(s, n) for n in lines}
    assert {n for n in lines if arr.apart(before[n], after[n]) > 1e-3} == {"a", "d", "e"}            # A is not in the other ones
    assert [n for n in ("BC", "CB") if text[n] in _script(s)] == ["BC", "CB"]
    assert s.property_value("LineCode", f"{code}ABC", "rho") == "500" and _values(s, "a", "linecode") == [f"{code}abc".lower()]


def test_one_with_another_name_takes_its_line_codes(open_script, found, calculate):
    s = open_script(POLE, "New LineSpacing.n1-b nconds=1 nphases=1 units=m x=[0] h=[9]", _line("ABC", name="a"), _line("B", name="b"), "Solve")
    _fill(s, ["a", "b"], Choice("N1", BIG), found, calculate)
    before, state = {n: _per_km(s, n) for n in "ab"}, geo.read_circuit(s)
    intents, stays = geo.changes(s, [("N1", replace(N1, name="CRUZETA")), ("N1-B", state["n1-b"])], calculate)
    assert not stays
    _apply(s, intents, "Line geometries")
    assert sorted(geo.read_circuit(s)) == ["cruzeta", "n1-b"]
    assert [_values(s, n, "linecode")[0] for n in "ab"] == [f"cruzeta-{BIG}-abc".lower(), f"cruzeta-{BIG}-b".lower()]
    assert sorted(s.objects["LineGeometry"]) == sorted(s.objects["LineCode"]) == [f"cruzeta-{BIG}-abc".lower(), f"cruzeta-{BIG}-b".lower()]
    assert max(arr.apart(before[n], _per_km(s, n)) for n in "ab") < 1e-9
    moved = _geometry("N7", **PLACES | {"A": ("-1.5", "9")})                                       # another name and other places at once
    intents, _stays = geo.changes(s, [("cruzeta", moved), ("N1-B", state["n1-b"])], calculate)
    _apply(s, intents, "Line geometries")
    assert _values(s, "a", "linecode") == [f"n7-{BIG}-abc".lower()] and arr.apart(before["a"], _per_km(s, "a")) > 1e-3
    assert arr.apart(before["b"], _per_km(s, "b")) < 1e-9 and geo.read_circuit(s)["n7"] == moved


def test_names_that_are_taken(open_script, found, calculate):
    """One that is deleted and made again is the same one, with other places.  A LineCode whose new name another one has
    keeps the one that it had."""
    s = open_script(POLE, _line("ABC", name="a"), _line("B", name="b"), f"New LineCode.N2-{BIG}-B nphases=1 units=km", "Solve")
    _fill(s, ["a", "b"], Choice("N1", BIG), found, calculate)
    before = {n: _per_km(s, n) for n in "ab"}
    intents, stays = geo.changes(s, [("", _geometry("N1", **PLACES | {"A": ("-1.5", "9")}))], calculate)
    assert not stays
    _apply(s, intents, "Line geometries")
    assert list(geo.read_circuit(s)) == ["n1"] and arr.apart(before["a"], _per_km(s, "a")) > 1e-3 and before["b"] == _per_km(s, "b")
    intents, stays = geo.changes(s, [("N1", replace(geo.read_circuit(s)["n1"], name="N2"))], calculate)
    assert stays == [geo.Stays(f"N1-{BIG}-B", Why("name", (f"N2-{BIG}-B",)))]
    _apply(s, intents, "Line geometries")
    assert [_values(s, n, "linecode")[0] for n in "ab"] == [f"n2-{BIG}-abc".lower(), f"n1-{BIG}-b".lower()]
    for edited in ([("N2", replace(N1, name="N3")), ("", replace(N1, name="N2"))], [("", replace(N1, name="n3")), ("N2", replace(N1, name="N3"))]):
        text = _script(s)
        with pytest.raises(PlanError, match="already exists"):
            s.apply(geo.changes(s, edited, calculate)[0])
        assert _script(s) == text


def test_one_that_does_not_serve_any_more(open_script, found, calculate):
    """The LineCodes that it cannot make again stay as they are."""
    s = open_script(POLE, _line("ABC", name="a"), _line("AN", name="b"), "Solve")
    _fill(s, ["a", "b"], Choice("N1", BIG), found, calculate)
    before = {n: _per_km(s, n) for n in "ab"}
    alone = _geometry("N1", **{p: PLACES[p] for p in "ABC"})
    intents, stays = geo.changes(s, [("N1", alone)], calculate)
    _apply(s, intents, "Line geometries")
    assert stays == [geo.Stays(f"N1-{BIG}-AN", Why("no neutral", ("N1",)))]
    assert arr.apart(before["b"], _per_km(s, "b")) < 1e-9 and arr.apart(before["a"], _per_km(s, "a")) > 1e-2
    with pytest.raises(PlanError, match="referenced by"):
        t = open_script(POLE, "New WireData.w Rac=1 Runits=km diam=5 radunits=mm", _line("ABC", "spacing=n1 wires=[w w w w]"), "Solve")
        t.apply(geo.changes(t, [], calculate)[0])


@pytest.mark.parametrize("g, wrong", [
    (N1, None), (_geometry("X", N=("0", "9")), (-1, "no phases")), (_geometry("X"), (-1, "nothing")),
    (Arrangement("X", (Conductor("", "A", "0", "9"), Conductor("", "A", "1", "9"))), (1, "phase twice")),
    (_geometry("X", A=("0", "")), (0, "no place")), (_geometry("X", A=("0", "0")), (0, "ground")),
    (_geometry("X", A=("0", "9"), B=("0", "9")), (1, "same place")), (Arrangement("X", (Conductor("", "", "0", "9"),)), (0, "no phase"))])
def test_what_is_wrong_with_the_places(g, wrong):
    p = geo.check(g)
    assert (p and (p.row, p.what)) == wrong


# ----------------------------------------------------------------- the names
def test_what_the_name_says():
    geometries = {n.lower(): _geometry(n) for n in ("N1", "N1-B", "ID-500", "X")}
    names = {n.lower(): n for n in (BIG, "B-336", "336", "1/0", "A+B", "A", "B")}

    def made(name):
        return geo.made_of(name, geometries, names)

    assert made(f"n1-{BIG.lower()}-bc") == Made("N1", BIG, "", "BC")
    assert made("N1-336+1/0-ABCN") == Made("N1", "336", "1/0", "ABCN") and made("ID-500-336-CB") == Made("ID-500", "336", "", "CB")
    assert made("N1-B-336-A") == Made("N1", "B-336", "", "A") and made("N1-B-1/0-A") == Made("N1-B", "1/0", "", "A")
    assert made("X-A+B-A") == Made("X", "A+B", "", "A") and made("X-A+B+336-A") == Made("X", "A+B", "336", "A")
    for other in ("", "mtx601", "N1", "N1-", "N1-336", "N1-336-", "N1-336-D", "N1-336-AA", "N1-337-A", "N1-336+-A", "N2-336-A", "N1-336+7-A"):
        assert made(other) is None, other
    for m in (Made("N1", BIG, "", "BC"), Made("ID-500", "A+B", "1/0", "ABCN")):
        assert made(m.code) == m


# ------------------------------------------------------------------ the file
def test_the_file_comes_back_the_same():
    all_of_them = [N1, _geometry("M1", A=("0", "10.25")), _geometry("ALUMíNIO", A=("-0.5", "9"), B=("0.5", "9"))]
    data = geo.write(all_of_them)
    assert geo.read(decode(data)) == all_of_them and data.startswith(b"\xef\xbb\xbf")
    assert geo.write([N1]).decode("ascii").splitlines()[:3] == ["name;phase;x;y", "N1;A;-0,6;9", "N1;B;0;9,2"]


@pytest.mark.parametrize("text", [
    "name;phase;x;y\nmy pole;a;-0,6;9\n;b;0,6;9\n;n;;\nM1;a;0;10\n", "Y,X,Fase,Nome,Cabo\n9,-0.6,A,My Pole,336\n10,0,A,m1,\n\n9,0.6,B,MY_POLE,x\n",
    "\ufeffnome\tfase\tx\ty\tcable\nMY_POLE\tA\t-0,6\t9\t\nMY_POLE\tB\t0,6\t9\t\nM1\tA\t0\t10\t1/0\n"])
def test_other_ways_to_write_it(text):
    got = {g.name: g for g in geo.read(decode(text.encode()))}
    assert {n.upper(): replace(g, name=n.upper()) for n, g in got.items()} == \
        {"MY_POLE": _geometry("MY_POLE", A=("-0.6", "9"), B=("0.6", "9")), "M1": _geometry("M1", A=("0", "10"))}


def test_the_file_of_the_other_window_serves():
    g, = geo.read(decode((EXAMPLES / "arrangements" / "IEEE_601.csv").read_bytes()))
    assert g.name == "IEEE_601" and [c.phase for c in g.conductors] == list("ABCN") and not any(c.cable for c in g.conductors)


@pytest.mark.parametrize("text, wrong", [
    ("", ("columns", "name, phase, x, y", 1)), ("name;x\nP;1\n", ("columns", "phase, y", 1)), ("name;phase;x;y\n", ("empty", "", 1)),
    ("name;phase;x;y\nP;A;;\n", ("empty", "", 1)), ("name;phase;x;y\n;A;0;9\n", ("no name", "", 2)),
    ("name;phase;x;y\nP;A;0;9\nP;D;0;9\n", ("phase", "D", 3)), ("name;phase;x;y\nP;A;zero;9\n", ("number", "zero", 2)),
    ("name;phase;x;y\nP;A;0;9\nP;A;1;9\n", ("phase twice", "1", 3)), ("name;phase;x;y\nP;A;0;\n", ("no place", "Y", 2)),
    ("name;phase;x;y\nP;A;0;0\n", ("ground", "", 2)), ("name;phase;x;y\nP;A;0;9\nP;B;0;9\n", ("same place", "1", 3))])
def test_a_file_that_is_not_one(text, wrong):
    with pytest.raises(ValueError) as e:
        geo.read(text)
    assert e.value.args == wrong


def test_data_go_before_the_elements_that_name_them(open_script):
    s = open_script("New LineCode.top nphases=3", "New Line.a bus1=sourcebus bus2=b", "New LoadShape.day npts=2 mult=[1 1]",
                    "New Load.l bus1=b kv=13.8", "Solve")
    assert s.apply(ConsoleStmt("New LineCode.late nphases=3")).ok
    for cls, name in (("LineCode", "new"), ("LoadShape", "night"), ("XfmrCode", "first")):
        assert s.apply(Create(cls, name)).ok
    heads = [ln.split()[1] for ln in _script(s) if ln.startswith("New ")]
    assert heads == ["Circuit.x", "XfmrCode.first", "LineCode.top", "LineCode.new", "Line.a", "LoadShape.day", "LoadShape.night", "Load.l", "LineCode.late"]
