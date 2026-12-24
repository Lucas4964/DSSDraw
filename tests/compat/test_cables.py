"""A CSV file of cables read, checked, and put in a circuit, with the real engine."""

from __future__ import annotations

from pathlib import Path

import pytest

from dssdraw.dsl.lexer import tokenize
from dssdraw.engine.pool import EnginePool
from dssdraw.project import cables
from dssdraw.project.planner import Create, PlanError
from dssdraw.project.session import ProjectSession, same_value
from dssdraw.project.tables import decode, number
from dssdraw.schema.registry import load_schema

pytestmark = pytest.mark.compat

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
HEAD = "name;type;Rac;Runits;GMRac;GMRunits;diam;radunits;normamps"
GOOD = "CabA;CAA;0,20;km;0,60;cm;1,60;cm;400"
LINE = ("New LineSpacing.pole nconds=4 nphases=3 units=m x=[-1 0 1 0] h=[10 10 10 8.5]",
        "New Line.l bus1=sourcebus bus2=b spacing=pole wires=[%s] length=1 units=km" % " ".join(["CabA"] * 4))


@pytest.fixture(scope="module")
def pool():
    p = EnginePool(spares=1, statement_timeout=20.0)
    yield p
    p.close()


@pytest.fixture(scope="module")
def ci():
    return load_schema().cls("WireData")


@pytest.fixture
def open_script(pool, tmp_path):
    opened = []

    def _open(*lines: str) -> ProjectSession:
        master = tmp_path / "Master.dss"
        master.write_bytes(("\r\n".join(["Clear", "New Circuit.x basekv=13.8", *lines]) + "\r\n").encode())
        s = ProjectSession(master, load_schema(), pool)
        s.open()
        opened.append(s)
        return s

    yield _open
    for s in opened:
        s.close()


def _read(ci, *rows: str, head: str = HEAD) -> cables.CableFile:
    return cables.read("\r\n".join([head, *rows]), ci)


def _script(s: ProjectSession) -> list[str]:
    return next(iter(s.buffers.values())).decode("cp1252").splitlines()


def _line(pool, tmp_path, s: ProjectSession) -> dict[str, list[float]]:
    """Line.l after OpenDSS alone runs the script: its matrices exist only then."""
    master = tmp_path / "run.dss"
    master.write_bytes(next(iter(s.buffers.values())))
    e = pool.acquire("verify")
    try:
        assert e.call("compile_native", str(master))[0] == 0
        texts = {p: e.call("command", f"? Line.l.{p}").result for p in ("rmatrix", "xmatrix", "normamps")}
        return {p: [float(x) for x in t.strip("[] ").replace("|", " ").split()] for p, t in texts.items()}
    finally:
        e.close()


def _same(value: str, got: str) -> bool:
    """(the engine shows 6 digits)"""
    n = number(value)
    return same_value(value, got) if n is None else float(got) == pytest.approx(float(n), rel=1e-5)


def _import(s: ProjectSession, found: list[cables.Cable]) -> None:
    existing = {n.lower() for n in s.built.objects.get("WireData", [])}
    before = _script(s)
    r = s.apply(cables.intents(found, existing))
    assert r.ok and not r.diagnostics, r.diagnostics
    assert s.check_consistency() == []
    after = _script(s)
    assert s.undo() and _script(s) == before                         # all of them in one step
    assert s.redo() and _script(s) == after


# ------------------------------------------------------------------ the file
def test_values_as_opendss_takes_them(ci):
    f = _read(ci, GOOD, "Cab B  2/0;CA;0.6;KM;;;1;CM;1.200,5;;;", ";;;;;;;;")
    a, b = f.cables
    assert a.props == (("Rac", "0.20"), ("Runits", "km"), ("GMRac", "0.60"), ("GMRunits", "cm"), ("radunits", "cm"),
                       ("normamps", "400"), ("diam", "1.60"))
    assert (a.name, b.name) == ("CABA", "CAB_B_2/0") and dict(b.props)["normamps"] == "1200.5" and "GMRac" not in dict(b.props)
    assert (a.problem, b.problem) == (None, None) and f.others == ["type"]
    assert (a.line, b.line) == (2, 3)


@pytest.mark.parametrize("head, row", [
    ("Nome,RAC,runits,Diam,RadUnits", 'x,"0,2",km,"1,6",cm'),                  # commas: Excel puts the numbers in quotes
    ("RAC\tRunits\tdiam\tradunits\tNAME", "0,2\tkm\t1,6\tcm\tx"),               # pasted from Excel to a text file
    ("name;Rac;Runits;diam;radunits;;", "x;0,2;km;1,6;cm;;"),
])
def test_other_kinds_of_csv(ci, head, row):
    f = cables.read(decode(f"\ufeff{head}\r\n\r\n{row}\r\n".encode()), ci)      # "CSV UTF-8" of Excel starts so
    assert [c.problem for c in f.cables] == [None]
    assert (f.cables[0].name, dict(f.cables[0].props)) == ("X", {"Rac": "0.2", "Runits": "km", "diam": "1.6", "radunits": "cm"})


@pytest.mark.parametrize("row, problem", [
    (";CAA;0,2;km;0,6;cm;1,6;cm;400", ("no name", "")),
    ("a.b;CAA;0,2;km;0,6;cm;1,6;cm;400", ("name", "A.B")),
    ("caba;CAA;0,2;km;0,6;cm;1,6;cm;400", ("twice", "2")),
    ("x;CAA;0,2x;km;0,6;cm;1,6;cm;400", ("number", "Rac: 0,2x")),
    ("x;CAA;0;km;0,6;cm;1,6;cm;400", ("number", "Rac: 0")),
    ("x;CAA;-1;km;0,6;cm;1,6;cm;400", ("number", "Rac: -1")),
    ("x;CAA;0,2;banana;0,6;cm;1,6;cm;400", ("unit", "Runits: banana")),
    ("x;CAA;;km;0,6;cm;1,6;cm;400", ("resistance", "")),
    ("x;CAA;0,2;;0,6;cm;1,6;cm;400", ("no unit", "Runits")),
    ("x;CAA;0,2;none;0,6;cm;1,6;cm;400", ("no unit", "Runits")),
    ("x;CAA;0,2;km;;;;;400", ("size", "")),
    ("x;CAA;0,2;km;;;1,6;;400", ("no unit", "radunits")),
    ("x;CAA;0,2;km;0,6;;1,6;;400", ("no unit", "GMRunits")),
    ("x;CAA;0,2;km;0,6;cm;1,6;cm;400;7", ("cells", "")),
])
def test_what_is_wrong_with_a_row(ci, row, problem):
    f = _read(ci, GOOD, row)
    assert [c.problem for c in f.cables] == [None, problem]


def test_what_is_wrong_with_the_columns(ci):
    for text in ("", "\n\n", "Rac;Runits\n1;km", "PK\x03\x04"):
        with pytest.raises(ValueError):
            cables.read(text, ci)
    assert _read(ci, head="name;Rac").cables == []
    assert _read(ci, "x;1;2;km;1;cm", head="name;Rac;rac;Runits;diam;radunits").cables[0].problem == ("column twice", "Rac")
    head = "name;Rac;Runits;diam;radius;radunits"
    assert [c.problem for c in _read(ci, "x;1;km;1,6;0,8;cm", "y;1;km;1,6;1,6;cm", head=head).cables] == [None, ("two sizes", "")]


# --------------------------------------------------------------- the circuit
@pytest.mark.parametrize("name, count", [("cables.csv", 36), ("cables_distribution.csv", 155)])
def test_every_cable_of_the_examples(ci, open_script, name, count):
    f = cables.read(decode((EXAMPLES / name).read_bytes()), ci)
    assert len(f.cables) == count and not [c for c in f.cables if c.problem]
    assert [c.name for c in f.cables] == [c.cells[f.name_column] for c in f.cables]       # in capitals in the file too
    s = open_script("Solve")
    _import(s, f.cables)
    assert _script(s)[-1] == "Solve" and len(s.built.objects["WireData"]) == len(f.cables)
    for c in f.cables:
        for prop, value in c.props:
            assert _same(value, s.property_value("WireData", c.name, prop)), (c.name, prop)


def test_every_property(ci, open_script):
    head = "name;Rdc;Rac;Runits;GMRac;GMRunits;radius;radunits;normamps;emergamps;diam;Seasons;Ratings;Capradius"
    f = _read(ci, "Alumínio;0,19;0,2;km;0,6;cm;0,8;cm;400;500;1,6;2;400 450,5;0,9", head=head)
    assert f.cables[0].problem is None and f.others == []
    s = open_script()
    _import(s, f.cables)
    got = {p: s.property_value("WireData", f.cables[0].name, p) for p, _v in f.cables[0].props}
    assert len(got) == 13 and all(_same(v, got[p]) for p, v in f.cables[0].props if p != "Ratings"), got
    assert [float(x) for x in got["Ratings"].strip("[]").split(",") if x.strip()] == [400, 450.5]


def test_a_line_with_the_cable(ci, open_script, pool, tmp_path):
    """The same line as with the WireData written by hand."""
    found = _read(ci, GOOD).cables
    byhand = open_script("New WireData.CabA Rac=0.2 Runits=km GMRac=0.6 GMRunits=cm diam=1.6 radunits=cm normamps=400", *LINE, "Solve")
    want = _line(pool, tmp_path, byhand)
    assert want["normamps"] == [400] and 0.2 < want["rmatrix"][0] < 0.4 and 0.4 < want["xmatrix"][0] < 0.8       # ohm/km
    s = open_script(*LINE[:1], "Solve")
    _import(s, found)
    assert s.apply(Create("Line", "l", (("bus1", "sourcebus"), ("bus2", "b"), ("spacing", "pole"),
                                        ("wires", "[CabA CabA CabA CabA]"), ("length", "1"), ("units", "km")))).ok
    assert not s.doc.report.errors and _line(pool, tmp_path, s) == want


def test_in_the_place_of_one_that_is_there(ci, open_script, pool, tmp_path):
    """The line, written after the cable, gets the new values; what the old one had and the file has not is gone."""
    s = open_script("New WireData.other Rac=1 Runits=km diam=1 radunits=cm",
                    "  New WireData.caba GMRac=0.5 GMRunits=cm Rac=9 Runits=km ! the old one", "~ radius=0.7 radunits=cm normamps=100",
                    *LINE, "Edit WireData.CabA emergamps=111", "New WireData.last like=other", "Solve")
    assert _line(pool, tmp_path, s)["rmatrix"][0] > 5
    _import(s, _read(ci, "CabA;CAA;0,20;km;;;1,60;cm;400").cables)
    assert _script(s)[2:] == ["New WireData.other Rac=1 Runits=km diam=1 radunits=cm",
                              "  New WireData.CABA Rac=0.20 Runits=km radunits=cm normamps=400 diam=1.60 ! the old one",
                              *LINE, "New WireData.last like=other", "Solve"]
    assert float(s.property_value("WireData", "caba", "GMRac")) == pytest.approx(0.7788 * 0.8, rel=1e-4)
    assert s.property_value("WireData", "caba", "emergamps") == "600"
    now = _line(pool, tmp_path, s)
    assert 0.2 < now["rmatrix"][0] < 0.4 and now["normamps"] == [400]


def test_a_name_with_an_accent(ci, open_script, pool, tmp_path):
    """For OpenDSS, ALUMÍNIO and alumínio are two names: that letter stays, or the line would lose its cable."""
    s = open_script("New WireData.alumínio Rac=9 Runits=km diam=1 radunits=cm", *(ln.replace("CabA", "Alumínio") for ln in LINE), "Solve")
    found = _read(ci, "Alumínio;CA;0,20;km;;;1,60;cm;400").cables
    assert [c.name for c in found] == ["ALUMíNIO"]
    _import(s, found)
    assert len(s.built.objects["WireData"]) == 1 and _line(pool, tmp_path, s)["normamps"] == [400]


def test_what_is_there_is_not_replaced_by_accident(open_script):
    s = open_script("New WireData.a Rac=1 Runits=km diam=1 radunits=cm", "BatchEdit WireData..* Rac=2")
    before = _script(s)
    with pytest.raises(PlanError, match="already exists"):
        s.apply(Create("WireData", "A", (("Rac", "3"),)))
    assert _script(s) == before
    s = open_script("New WireData.a Rac=1 Runits=km diam=1 radunits=cm ! x=1", "New WireData.b like=a")
    assert s.apply(Create("WireData", "A", (("Rac", "3"), ("Runits", "mi")), instead=True)).ok
    assert [t.value for t in tokenize(_script(s)[2].encode())] == ["New", "WireData.A", "3", "mi"]
    assert s.property_value("WireData", "b", "Rac") == "3"             # what is like it follows


@pytest.mark.parametrize("end", ["\r\n", ""])
def test_replace_and_create_at_once(ci, pool, tmp_path, end):
    """The new one goes after the last cable, whose lines are the ones that change."""
    master = tmp_path / "Master.dss"
    master.write_bytes(f"Clear\r\nNew Circuit.x\r\nNew WireData.caba Rac=9 Runits=km\r\n~ diam=1 radunits=cm\r\n~ normamps=7{end}".encode())
    s = ProjectSession(master, load_schema(), pool)
    s.open()
    try:
        _import(s, _read(ci, "CabB;CA;0,60;km;;;1,00;cm;200", GOOD, "CabC;CA;0,50;km;;;1,00;cm;200").cables)
        assert [ln.split()[1] for ln in _script(s) if ln.startswith("New ")] == \
            ["Circuit.x", "WireData.CABA", "WireData.CABB", "WireData.CABC"]
        assert not [ln for ln in _script(s) if ln.startswith("~")]
        assert [s.property_value("WireData", n, "normamps") for n in ("caba", "cabb", "cabc")] == ["400", "200", "200"]
    finally:
        s.close()
