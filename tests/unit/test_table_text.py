"""Text pasted from a spreadsheet, or read from a file, into cells."""

from __future__ import annotations

import pytest

from dssdraw.project.tables import Column, Table, arrange, number, parse_rows


@pytest.mark.parametrize("text, value", [
    ("0.42", "0.42"), ("0,42", "0.42"), (" 1.0 ", "1.0"), ("1.234,5", "1234.5"), ("1,234.5", "1234.5"),
    ("1,234,567", "1234567"), ("-.5", "-.5"), ("1e-3", "1e-3"), ("1\u00a0234,5", "1234.5"),
    ("", None), ("abc", None), ("nan", None), ("1e999", None), ("10%", None), ("1 +", None)])
def test_number(text, value):
    assert number(text) == value


@pytest.mark.parametrize("text, rows", [
    ("0,42\r\n0,39\r\n", [["0.42"], ["0.39"]]),                          # a column, in Portuguese
    ("0.42\n0.39", [["0.42"], ["0.39"]]),
    ("1\t0,42\r\n2\t0,39\r\n", [["1", "0.42"], ["2", "0.39"]]),
    ("Hora\tP\n1\t0,42\n2\t\n", [["1", "0.42"], ["2", ""]]),              # a heading and a blank cell
    ("hora;mult\n1;0,42\n2;0,39\n", [["1", "0.42"], ["2", "0.39"]]),
    ("hour,mult\n1,0.42\n2,0.39\n", [["1", "0.42"], ["2", "0.39"]]),
    ("1,42\n2,39\n", [["1", "42"], ["2", "39"]]),                        # hours and whole numbers
    ("0,42\n0,39\n0,51\n", [["0.42"], ["0.39"], ["0.51"]]),
    ("0.5 0.7 1.0", [["0.5", "0.7", "1.0"]]),
    ("(0.5, 0.7, 1.0)", [["0.5", "0.7", "1.0"]]),
    ("0,5 0,7", [["0.5", "0.7"]]),
    ("0.1 | 0.02 0.1", [["0.1"], ["0.02", "0.1"]]),
    ("\n\n", [])])
def test_rows(text, rows):
    assert parse_rows(text) == rows


def test_a_line_that_is_not_numbers():
    with pytest.raises(ValueError) as e:
        parse_rows("0.1\n0.2\nabc\n")
    assert e.value.args == (3, "abc")


def _shape(interval="1", q=True):
    cols = [Column("hour", [], hours=True), Column("mult", [])] + ([Column("qmult", [], optional=True)] if q else [])
    return Table("LoadShape", "x", "steps", cols, interval=interval)


def test_arrange_the_columns_of_a_file():
    values = [["0.5"], ["0.7"], ["0.2"]]
    assert arrange(_shape(), values) == ([[], ["0.5", "0.7", "0.2"], []], "1")
    # the hour comes first: at even intervals it is the interval, otherwise each row has its own
    quarter = [["0.25", "0.5"], ["0.5", "0.7"], ["0.75", "0.2"]]
    assert arrange(_shape(), quarter) == ([[], ["0.5", "0.7", "0.2"], []], "0.25")
    from_zero = [["0", "0.5"], ["1", "0.7"], ["2", "0.2"]]
    assert arrange(_shape(), from_zero) == ([["0", "1", "2"], ["0.5", "0.7", "0.2"], []], "0")
    pq = [["0.5", "0.1"], ["0.7", "0.2"], ["0.2", "0.1"]]
    assert arrange(_shape(), pq) == ([[], ["0.5", "0.7", "0.2"], ["0.1", "0.2", "0.1"]], "1")
    xy = Table("XYcurve", "x", "line", [Column("Xarray", []), Column("Yarray", [])])
    assert arrange(xy, [["1", "2"], ["3", "4"]]) == ([["1", "3"], ["2", "4"]], None)
    for table, rows in ((xy, values), (_shape(q=False), pq), (xy, []), (xy, [["1", "2"], ["3"]])):
        with pytest.raises(ValueError):
            arrange(table, rows)
