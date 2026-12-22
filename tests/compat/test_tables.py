"""Curves and matrices read into a table and written back, with the real engine."""

from __future__ import annotations

import pytest

from dssdraw.engine.pool import EnginePool
from dssdraw.project.session import ProjectSession, same_value
from dssdraw.project.tables import curve_edits, matrix_edits, read_table
from dssdraw.schema import curated
from dssdraw.schema.registry import load_schema

pytestmark = pytest.mark.compat


@pytest.fixture(scope="module")
def pool():
    p = EnginePool(spares=1, statement_timeout=20.0)
    yield p
    p.close()


@pytest.fixture
def open_script(pool, tmp_path):
    opened = []

    def _open(*lines: str) -> ProjectSession:
        master = tmp_path / "Master.dss"
        master.write_bytes(("\r\n".join(["Clear", "New Circuit.x", *lines]) + "\r\n").encode())
        s = ProjectSession(master, load_schema(), pool)
        s.open()
        opened.append(s)
        return s

    yield _open
    for s in opened:
        s.close()


def _script(s: ProjectSession) -> str:
    return next(iter(s.buffers.values())).decode()


def _apply(s: ProjectSession, edits) -> None:
    """The edits are taken as they are, one step undoes them, and a clean load agrees."""
    before = _script(s)
    r = s.apply(edits)
    assert r.ok and not r.diagnostics, r.diagnostics
    assert s.check_consistency() == []
    after = _script(s)
    assert s.undo() and _script(s) == before
    assert s.redo() and _script(s) == after


SHAPES = {
    "parentheses": "New LoadShape.a npts=3 interval=1 mult=(0.5 0.7 0.123456789)",
    "brackets, commas": "New LoadShape.a npts=3 mult=[0.5, 0.7, 0.123456789]",
    "Pmult": "New LoadShape.a npts=3 Pmult=(0.5 0.7 0.123456789)",
    "minutes": "New LoadShape.a npts=3 minterval=15 mult=(0.5 0.7 0.123456789)",
    "two statements": "New LoadShape.a npts=3\r\n~ mult=(0.5 0.7 0.123456789)",
    "count changed later": "New LoadShape.a npts=4 mult=(0.5 0.7 0.123456789 9)\r\nEdit LoadShape.a npts=3",
    "copied": "New LoadShape.z npts=3 mult=(0.5 0.7 0.123456)\r\nNew LoadShape.a like=z",
    "file": "New LoadShape.a npts=3 mult=(file=m.csv)",
    "file, count too big": "New LoadShape.a npts=9 mult=(file=m.csv)",
    "csvfile": "New LoadShape.a npts=3 csvfile=m.csv",
    "expression": "New LoadShape.a npts=3 mult=[0.5 (0.3 0.4 +) 0.123456789]",
}


@pytest.mark.parametrize("rows", [2, 3, 5])
@pytest.mark.parametrize("form", SHAPES)
def test_loadshape_in_every_form(open_script, tmp_path, form, rows):
    (tmp_path / "m.csv").write_text("0.5\n0.7\n0.123456789\n")
    s = open_script(SHAPES[form])
    t = read_table(s, "LoadShape", "a")
    hour, mult, qmult = t.columns
    assert t.rows == 3 and [round(float(v), 5) for v in mult.values] == [0.5, 0.7, 0.12346]
    if form not in ("copied", "expression"):
        assert mult.values[2] == "0.123456789"                       # not the 6 digits of the engine
    assert (("file", "m.csv") in t.notes) == ("file" in form)
    assert curve_edits(t, [c.values for c in t.columns]) == []       # nothing touched, nothing written

    new = ["0.9", *mult.values[1:], "0.25", "0.35"][:rows]
    _apply(s, curve_edits(t, [[], new, []]))
    assert s.property_value("LoadShape", "a", "npts") == str(rows)
    assert same_value(" ".join(new), s.property_value("LoadShape", "a", "mult"), 1e-5)
    again = read_table(s, "LoadShape", "a")
    assert again.columns[1].values == new and again.interval == t.interval


def test_a_new_curve_and_its_reactive_part(open_script):
    s = open_script("New LoadShape.a")
    t = read_table(s, "LoadShape", "a")
    assert t.rows == 0 and [c.values for c in t.columns] == [[], [], []]
    _apply(s, curve_edits(t, [[], ["0.5", "1.0"], []]))
    assert "New LoadShape.a npts=2 mult=(0.5 1.0)\r\n" in _script(s)
    t = read_table(s, "LoadShape", "a")
    _apply(s, curve_edits(t, [[], ["0.5", "1.0"], ["0.1", "0.2"]]))
    assert "New LoadShape.a npts=2 mult=(0.5 1.0) qmult=(0.1 0.2)\r\n" in _script(s)


def test_hours_and_interval(open_script):
    s = open_script("New LoadShape.a npts=3 minterval=15 mult=(1 2 3)")
    t = read_table(s, "LoadShape", "a")
    assert t.interval == "0.25" and t.interval_prop == "minterval"
    _apply(s, curve_edits(t, [[], t.columns[1].values, []], "0.5"))
    assert "minterval=30 " in _script(s) and s.property_value("LoadShape", "a", "interval") == "0.5"
    t = read_table(s, "LoadShape", "a")
    _apply(s, curve_edits(t, [["0", "2.5", "9"], t.columns[1].values, []], "0"))
    t = read_table(s, "LoadShape", "a")
    assert t.interval == "0" and t.columns[0].values == ["0", "2.5", "9"]
    assert same_value(s.property_value("LoadShape", "a", "hour"), "0 2.5 9")


def test_values_changed_after_the_list(open_script):
    """The table shows what the script says, which is what it replaces."""
    s = open_script("New LoadShape.a npts=3 mult=(1 2 4) action=normalize")
    t = read_table(s, "LoadShape", "a")
    assert t.columns[1].values == ["1", "2", "4"] and t.notes == [("changed later", "mult")]
    assert s.apply(curve_edits(t, [[], ["1", "2", "5"], []])).ok
    assert "mult=(1 2 5) action=normalize" in _script(s)
    assert same_value("0.2 0.4 1", s.property_value("LoadShape", "a", "mult"))


@pytest.mark.parametrize("cls, text, new", [
    ("XYcurve", "npts=2 xarray=[0 1] yarray=[1 0.9]", [["0", "1", "2"], ["1", "0.9", "0.7"]]),
    ("XYcurve", "npts=2 points=[0 1 1 0.9]", [["0", "1", "2"], ["1", "0.9", "0.7"]]),
    ("XYcurve", "", [["0", "1", "2"], ["1", "0.9", "0.7"]]),
    ("TCC_Curve", "npts=2 c_array=(1, 2) t_array=(10, 3)", [["1", "2", "5"], ["10", "3", "0.5"]]),
    ("TCC_Curve", "", [["1", "2", "5"], ["10", "3", "0.5"]]),
    ("Spectrum", "numharm=2 harmonic=(1 3) %mag=(100 20) angle=(0 0)", [["1", "3", "5"], ["100", "20", "9"], ["0", "5", "-5"]]),
    ("Spectrum", "", [["1", "3", "5"], ["100", "20", "9"], ["0", "5", "-5"]]),
])
def test_other_curves(open_script, cls, text, new):
    s = open_script(f"New {cls}.mine {text}".rstrip())
    t = read_table(s, cls, "mine")
    assert t.rows == (2 if text else 0) and curve_edits(t, [c.values for c in t.columns]) == []
    _apply(s, curve_edits(t, new))
    t = read_table(s, cls, "mine")
    assert [c.values for c in t.columns] == new
    for c in t.columns:
        assert same_value(" ".join(c.values), s.property_value(cls, "mine", c.prop), 1e-5)


@pytest.mark.parametrize("cls, column", [("PriceShape", "price"), ("TShape", "temp")])
def test_prices_and_temperatures(open_script, cls, column):
    s = open_script(f"New {cls}.a npts=2 interval=1 {column}=(20 25)")
    t = read_table(s, cls, "a")
    assert t.columns[1].values == ["20", "25"]
    _apply(s, curve_edits(t, [[], ["20", "25", "31.5"]]))
    assert same_value("20 25 31.5", s.property_value(cls, "a", column))


def test_engine_default_curve(open_script):
    """'default' is not in the script: it gets an Edit line, with the count first."""
    s = open_script("New LoadShape.a")
    t = read_table(s, "LoadShape", "default")
    assert t.rows == 24
    _apply(s, curve_edits(t, [[], ["0.5", "1"], []]))
    assert same_value("0.5 1", s.property_value("LoadShape", "default", "mult"))


@pytest.mark.parametrize("cls, text, column", [
    ("LoadShape", "interval=0.25 mult=(file=long.csv)", 1), ("LoadShape", "interval=0.25 csvfile=long.csv", 1),
    ("LoadShape", "mult=({values}) qmult=(file=long.csv)", 1), ("XYcurve", "xarray=(file=x.csv) yarray=(file=long.csv)", 1),
    ("PriceShape", "price=(file=long.csv)", 1), ("TShape", "interval=1 temp=({values})", 1)])
def test_lists_the_engine_cannot_show(open_script, tmp_path, cls, text, column):
    """Reading 264,000 characters of a property kills the engine: a year of quarter hours."""
    n = 35_040
    values = [f"{0.3 + 0.5 * (k % 96) / 96:.7f}" for k in range(n)]
    (tmp_path / "long.csv").write_text("\n".join(values))
    (tmp_path / "x.csv").write_text("\n".join(map(str, range(n))))
    s = open_script(f"New {cls}.mine npts={n} " + text.format(values=" ".join(values)))
    t = read_table(s, cls, "mine")
    assert t.rows == n and t.columns[column].values == values
    new = ["0.7654321", *values[1:]]
    r = s.apply(curve_edits(t, [new if k == column else c.values for k, c in enumerate(t.columns)]))
    assert r.ok and not r.diagnostics, r.diagnostics[0][:300]
    assert s.check_consistency() == [] and s.engine.alive
    assert read_table(s, cls, "mine").columns[column].values == new


# ------------------------------------------------------------------ matrices
def test_linecode_matrices(open_script):
    s = open_script("New LineCode.c nphases=2 units=mi rmatrix=(0.3 | 0.1 0.4) xmatrix=[1.0 0.5 | 0.5 1.1]",
                    "New Line.l bus1=sourcebus.1.2 bus2=b.1.2 linecode=c length=1 units=mi")
    t = read_table(s, "LineCode", "c")
    r, x, c = t.matrices
    assert r.values == [["0.3", "0.1"], ["0.1", "0.4"]] and x.values == [["1.0", "0.5"], ["0.5", "1.1"]]
    assert matrix_edits(t, [m.values for m in t.matrices]) == []
    _apply(s, matrix_edits(t, [[["0.3", "0.12"], ["0.12", "0.4"]], x.values, [["9", "-2"], ["-2", "9"]]]))
    assert "rmatrix=(0.3 | 0.12 0.4) xmatrix=[1.0 0.5 | 0.5 1.1]" in _script(s)       # x as it was
    assert same_value("9 | -2 9", s.property_value("LineCode", "c", "cmatrix"))
    assert same_value("0.3 | 0.12 0.4", s.property_value("Line", "l", "rmatrix"))      # the line follows
    assert s.property_value("LineCode", "c", "units") == "mi"


def test_matrix_older_than_the_number_of_phases(open_script):
    """The engine starts over when the phases change: the new matrix goes after them."""
    s = open_script("New LineCode.c nphases=3 rmatrix=(1 | .1 1 | .1 .1 1) units=mi nphases=2")
    t = read_table(s, "LineCode", "c")
    assert len(t.matrices[0].values) == 2
    new = [["7", "0.5"], ["0.5", "7"]]
    _apply(s, matrix_edits(t, [new, t.matrices[1].values, t.matrices[2].values]))
    assert same_value("7 | 0.5 7", s.property_value("LineCode", "c", "rmatrix"))


def test_matrix_reduced_by_kron(open_script):
    s = open_script("New LineCode.c nphases=3 rmatrix=(1 | .5 1 | .5 .5 1) xmatrix=(1 | .5 1 | .5 .5 1) kron=y")
    t = read_table(s, "LineCode", "c")
    r, _x, c = t.matrices
    assert len(r.values) == 3 and not r.locked and c.locked             # c is not in the script: only its 2x2 result is known
    assert ("changed later", "rmatrix") in t.notes and ("reduced", "cmatrix") in t.notes


CORPUS = ["ieee13", "ieee34_mod1", "ieee37", "ieee123", "ieee8500", "epri_ckt5", "epri_ckt7", "epri_ckt24"]


@pytest.mark.parametrize("case", CORPUS)
def test_every_table_of_the_reference_circuits(pool, case_copy, case):
    """All of them open, agree with the engine, and OK without a change writes nothing."""
    s = ProjectSession(case_copy(case), load_schema(), pool)
    s.open()
    try:
        seen = 0
        for cls, names in s.objects.items():
            if cls.lower() not in curated.tables():
                continue
            for name in sorted(names)[:40]:
                t = read_table(s, cls, name)
                changed = {about for what, about in t.notes if what == "changed later"}
                seen += 1
                if t.matrices:
                    assert matrix_edits(t, [m.values for m in t.matrices]) == []
                    got = [(m.column.prop, " | ".join(" ".join(r) for r in m.values)) for m in t.matrices]
                else:
                    assert curve_edits(t, [c.values for c in t.columns]) == []
                    got = [(c.prop, " ".join(c.values)) for c in t.columns if c.values]
                for prop, text in got:
                    assert prop in changed or not text or same_value(text, s.property_value(cls, name, prop), 2e-5), (cls, name, prop)
        assert seen
    finally:
        s.close()
