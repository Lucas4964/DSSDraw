"""Tools > Line geometries: the places of the phases and of the neutral, for any cable."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

import mouse
from dssdraw.project import cables
from dssdraw.project import line_geometry as geo
from dssdraw.project.line_geometry import Choice
from dssdraw.project.tables import decode
from dssdraw.ui import settings, table_dialog
from dssdraw.ui.line_code_dialog import PHASE, X, Y
from dssdraw.ui.line_geometry_dialog import LineGeometryDialog

from test_navigation import T, _open, window  # noqa: F401

K = Qt.Key
EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
BIG = "336_CA_NEXANS"
POLE = "new linespacing.n1 nconds=4 nphases=3 units=m x=[-0.6 0 0.6 0] h=[9 9.2 9 7.2]"
LINES = ("new line.l1 bus1=sourcebus bus2=a", "new line.l2 phases=2 bus1=a.2.3 bus2=b.2.3", "new line.l3 phases=2 bus1=a.1.4 bus2=c.1.4")


@pytest.fixture
def circuit(qtbot, window, tmp_path):  # noqa: F811
    return lambda *lines: _new(qtbot, window, tmp_path, *lines)


def _new(qtbot, win, tmp_path, *lines: str):
    master = tmp_path / "m.dss"
    master.write_bytes(("\r\n".join(["clear", "new circuit.x basekv=13.8", *lines]) + "\r\n").encode())
    _open(qtbot, win, master)
    return win


def _window(qtbot, win) -> LineGeometryDialog:
    win.act_line_geometries.trigger()
    qtbot.waitUntil(lambda: any(d.isVisible() for d in win.findChildren(LineGeometryDialog)), timeout=T)
    d = next(d for d in win.findChildren(LineGeometryDialog) if d.isVisible())
    qtbot.waitUntil(lambda: QApplication.activeWindow() is d, timeout=T)
    return d


def _keys(text: str, key=K.Key_Return) -> None:
    """Type where the letters go, and leave the cell or the field with a key."""
    for ch in text:
        QTest.keyClicks(QApplication.activePopupWidget() or QApplication.focusWidget(), ch)
    QTest.keyClick(QApplication.activePopupWidget() or QApplication.focusWidget(), key)
    QApplication.processEvents()


def _cell(d, r: int, c: int, text: str) -> None:
    QTest.mouseClick(d.view.viewport(), mouse.LEFT, pos=d.view.visualRect(d.grid.index(r, c)).center())
    _keys(text)


def _click(w) -> None:
    QTest.mouseClick(w, mouse.LEFT)


def _rows(d) -> list[tuple]:
    return list(zip(*d.grid.columns[PHASE:]))


def _names(d) -> list[str]:
    return [d.list.item(k).text() for k in range(d.list.count())]


def _ok(qtbot, win, d) -> None:
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T) as tx:
        _click(d.ok)
    assert tx.args[0].ok, tx.args[0].diagnostics
    qtbot.waitUntil(lambda: not win.findChildren(LineGeometryDialog), timeout=T)


def _script(win) -> list[str]:
    return win.project.doc.master.data.decode().splitlines()


def _say(win, cls: str, name: str, prop: str) -> str:
    s = win.project.session
    return win.ctl.session_exec.submit(lambda: s.property_value(cls, name, prop)).result(timeout=T)


def _dress(qtbot, win, *lines: str) -> None:
    """The LineCode of the geometry N1 and a cable, for these lines."""
    found = cables.read(decode((EXAMPLES / "cables_distribution.csv").read_bytes()), win.ctl.schema.cls("WireData")).cables
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T) as tx:
        win.ctl.edit("Cables", lambda ops: (geo.fill(ops.s, dict.fromkeys(lines), Choice("N1", BIG), found, win.ctl.calculator.calculate).intents,
                                            None, None))
    assert tx.args[0].ok


# ----------------------------------------------------------------- typing them
def test_a_geometry_with_the_keyboard(qtbot, circuit):
    """The rows are there, the decimal comma is fine, and Enter goes on."""
    win = circuit()
    d = _window(qtbot, win)
    assert _names(d) == ["G1"] and d.name.hasFocus() and d.name.selectedText() == "G1"
    assert _rows(d) == [("A", "", ""), ("B", "", ""), ("C", "", ""), ("N", "", "")] and "Fill in X" in d.status.text()
    assert [d.grid.titles[c] for c in range(d.grid.columnCount()) if not d.view.isColumnHidden(c)] == ["Phase", "X [m]", "Y [m]"]
    _keys("my pole")
    assert d.name.text() == "MY_POLE" and _names(d) == ["MY_POLE"] and d.view.hasFocus()
    for text in ("-0,6", "0", "0,6", "0"):
        _keys(text)
    assert "Row 1" in d.status.text() and "Y" in d.status.text() and not d.error.isVisible()
    _cell(d, 0, Y, "9")
    for text in ("9,2", "9", "7.2"):
        _keys(text)
    assert _rows(d) == [("A", "-0.6", "9"), ("B", "0", "9.2"), ("C", "0.6", "9"), ("N", "0", "7.2")] and d.status.text() == ""
    assert [c[:2] for c in d.drawing.cables] == [(0, "A"), (1, "B"), (2, "C"), (3, "N")]
    before = _script(win)
    _ok(qtbot, win, d)
    assert _script(win) == [*before[:2], POLE.replace("new linespacing.n1", "New LineSpacing.MY_POLE"), *before[2:]]
    assert list(win.project.geometries) == ["my_pole"]
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.undo()
    assert _script(win) == before and win.project.geometries == {}


def test_the_rows_that_are_empty_do_not_count(qtbot, circuit):
    """A pole without neutral, and one with a single phase."""
    win = circuit()
    d = _window(qtbot, win)
    for r, (x, y) in enumerate((("-0.6", "9"), ("0", "9.2"), ("0.6", "9"))):
        _cell(d, r, X, x)
        _cell(d, r, Y, y)
    assert d.status.text() == ""
    _click(d.add_button)
    assert _names(d) == ["G1", "G2"] and d.name.hasFocus()
    _cell(d, 1, X, "0")
    _cell(d, 1, Y, "8.5")
    _cell(d, 3, X, "0")
    assert "Row 4" in d.status.text()
    _cell(d, 3, Y, "7")
    assert d.status.text() == "It is for any line with 1 phase(s), in the order A, B, C"
    _ok(qtbot, win, d)
    assert [ln for ln in _script(win) if "LineSpacing" in ln] == [
        "New LineSpacing.G1 nconds=3 nphases=3 units=m x=[-0.6 0 0.6] h=[9 9.2 9]",
        "New LineSpacing.G2 nconds=2 nphases=1 units=m x=[0 0] h=[8.5 7]"]
    d = _window(qtbot, win)                                                 # OpenDSS keeps the order, not the letters
    d.show_one(1)
    assert _rows(d) == [("A", "0", "8.5"), ("N", "0", "7")] and not d.changed()
    d.reject()


def test_a_phase_from_its_list_and_one_more_neutral(qtbot, circuit):
    win = circuit(POLE)
    d = _window(qtbot, win)
    assert _names(d) == ["N1"] and d.view.hasFocus() and d.view.currentIndex().column() == X
    d.view.go(4, PHASE)
    _keys("n")
    assert d.grid.rows == 5 and _rows(d)[4] == ("N", "", "")
    _cell(d, 4, X, "0")
    _cell(d, 4, Y, "11")
    QTest.keyClick(d.view, K.Key_Tab)                                        # from Y to the phase of the next row, or stays in the table
    assert not d.view.isColumnHidden(d.view.currentIndex().column())
    _cell(d, 0, PHASE, "x")
    assert "not a phase" in d.status.text() and _rows(d)[0][0] == "A"
    _ok(qtbot, win, d)
    assert _script(win)[2] == "New LineSpacing.N1 nconds=5 nphases=3 units=m x=[-0.6 0 0.6 0 0] h=[9 9.2 9 7.2 11]"


# --------------------------------------------------------------- the list
def test_each_one_keeps_what_was_typed(qtbot, circuit):
    win = circuit(POLE, "new linespacing.b1 nconds=1 nphases=1 units=m x=[0] h=[9]")
    d = _window(qtbot, win)
    _cell(d, 0, X, "-1")
    d.list.setCurrentRow(1)
    assert _rows(d) == [("A", "0", "9")] and d.name.text() == "B1" and len(d.drawing.cables) == 1
    d.view.setFocus()
    QTest.keySequence(d.view, "Ctrl+Z")                                       # nothing of the other one comes here
    assert _rows(d) == [("A", "0", "9")]
    _cell(d, 0, Y, "10")
    QTest.keySequence(d.view, "Ctrl+Z")
    assert _rows(d) == [("A", "0", "9")]
    d.list.setCurrentRow(0)
    assert _rows(d)[0] == ("A", "-1", "9") and d.changed()
    _ok(qtbot, win, d)
    assert _script(win)[2].endswith("x=[-1 0 0.6 0] h=[9 9.2 9 7.2]") and _script(win)[3].endswith("h=[9]")


def test_copy_and_delete(qtbot, circuit):
    win = circuit(POLE, "new linespacing.n2 nconds=1 nphases=1 units=m x=[0] h=[9]")
    d = _window(qtbot, win)
    _click(d.copy_button)
    assert _names(d) == ["N1", "N2", "N3"] and d.name.text() == "N3" and d.name.selectedText() == "N3" and len(_rows(d)) == 4
    _cell(d, 3, Y, "6.5")
    d.list.setCurrentRow(1)
    _click(d.delete_button)
    assert _names(d) == ["N1", "N3"] and d.name.text() in ("N1", "N3") and _rows(d)
    _ok(qtbot, win, d)
    assert [ln.split()[1] for ln in _script(win) if "ineSpacing" in ln or "linespacing" in ln] == ["linespacing.n1", "LineSpacing.N3"]
    d = _window(qtbot, win)
    for _k in range(2):
        _click(d.delete_button)
    assert _names(d) == [] and _rows(d) == [] and not d.view.isEnabled() and "no geometries" in d.status.text()
    _click(d.add_button)
    assert _names(d) == ["N1"] or _names(d) == ["G1"]
    _click(d.delete_button)
    _ok(qtbot, win, d)
    assert win.project.geometries == {}


@pytest.mark.parametrize("name, says", [("", "Give it a name"), ("a.b", "does not take A.B"), ("n1", "another one with the name N1"),
                                        ("six", "another one with the name SIX")])
def test_names_that_do_not_serve(qtbot, circuit, name, says):
    win = circuit(POLE, "new linespacing.six nconds=6 nphases=6 units=m x=[1 2 3 4 5 6] h=[9 9 9 9 9 9]")
    d = _window(qtbot, win)
    assert _names(d) == ["N1"]
    _click(d.copy_button)
    _keys(name) if name else QTest.keyClick(d.name, K.Key_Delete)
    assert says in d.status.text() and not d.error.isVisible()
    d.list.setCurrentRow(0)
    _click(d.ok)
    assert d.isVisible() and says in d.error.text() and d.list.currentRow() == 1 and d.name.hasFocus()


def test_ok_goes_to_what_is_missing(qtbot, circuit):
    win = circuit(POLE)
    d = _window(qtbot, win)
    _click(d.copy_button)
    _cell(d, 1, X, "")
    d.view.go(1, X)
    QTest.keyClick(d.view, K.Key_Delete)
    d.list.setCurrentRow(0)
    _click(d.ok)
    assert d.error.text() == "N2: Row 2: fill in X" and d.name.text() == "N2"
    assert (d.view.currentIndex().row(), d.view.currentIndex().column()) == (1, X)
    _keys("0.3")
    assert not d.error.isVisible() and d.status.text() == ""
    _cell(d, 3, X, "0.3")
    _cell(d, 3, Y, "9.2")
    assert d.status.text() == "Row 4: in the same place as row 2"
    _cell(d, 3, PHASE, "b")
    assert d.status.text() == "Row 4: the same phase as in row 2"


def test_a_new_one_that_nobody_filled_in_is_left_out(qtbot, circuit):
    win = circuit(POLE)
    d = _window(qtbot, win)
    _click(d.add_button)
    _click(d.add_button)
    assert _names(d) == ["N1", "G1"]
    before, undo = _script(win), len(win.project.session.undo_stack)
    _click(d.ok)                                                              # nothing changed: there is nothing to undo
    qtbot.waitUntil(lambda: not win.findChildren(LineGeometryDialog), timeout=T)
    assert _script(win) == before and len(win.project.session.undo_stack) == undo


def test_cancel_asks_before_losing_what_was_typed(qtbot, circuit, monkeypatch):
    win = circuit(POLE)
    d = _window(qtbot, win)
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *_a: asked.append(1) or QMessageBox.StandardButton.No)
    _cell(d, 0, X, "-1")
    d.reject()
    assert d.isVisible() and asked == [1]
    QTest.keySequence(d.view, "Ctrl+Z")
    d.reject()
    assert not d.isVisible() and asked == [1]


# ------------------------------------------------------- with lines that have them
def test_one_that_lines_have(qtbot, circuit):
    """Its LineCodes follow it, with another name too; the one that it cannot make stays, and the window tells."""
    win = circuit(POLE, *LINES)
    _dress(qtbot, win, "l1", "l2", "l3")
    was = {n: _say(win, "Line", n, "xmatrix") for n in ("l1", "l2", "l3")}
    d = _window(qtbot, win)
    assert d.status.text() == "LineCodes made with it: 3"
    _cell(d, 0, X, "-1.5")
    assert d.status.text() == "LineCodes made with it: 3. OK makes them again, and their lines change"
    QTest.mouseClick(d.name, mouse.LEFT)
    d.name.selectAll()
    _keys("cruzeta")
    _ok(qtbot, win, d)
    assert not win.notice.isVisible()
    now = {n: _say(win, "Line", n, "xmatrix") for n in ("l1", "l2", "l3")}
    assert {n for n in was if was[n] != now[n]} == {"l1", "l3"}                # A is not in l2
    assert [_say(win, "Line", n, "linecode").lower() for n in was] == [f"cruzeta-{BIG}-{p}".lower() for p in ("ABC", "BC", "AN")]
    d = _window(qtbot, win)
    d.view.go(3, X)
    d.view.delete_rows()
    _ok(qtbot, win, d)
    assert win.notice.isVisible() and f"CRUZETA-{BIG}-AN: the geometry CRUZETA has no neutral" in win.notice.text.text()
    assert _say(win, "Line", "l3", "xmatrix") == now["l3"] and _say(win, "Line", "l1", "xmatrix") != now["l1"]
    d = _window(qtbot, win)                                                    # without it, the lines go on
    _click(d.delete_button)
    _ok(qtbot, win, d)
    assert win.project.geometries == {} and _say(win, "Line", "l2", "linecode").lower() == f"cruzeta-{BIG}-bc".lower()


def test_what_the_circuit_refuses(qtbot, circuit):
    """Something else of the script names the geometry: the window stays, and says why."""
    win = circuit(POLE, "new wiredata.w rac=1 runits=km diam=5 radunits=mm", "new line.k bus1=sourcebus bus2=z spacing=n1 wires=[w w w w]")
    d = _window(qtbot, win)
    before = _script(win)
    _click(d.delete_button)
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T):
        _click(d.ok)
    qtbot.waitUntil(lambda: d.isEnabled(), timeout=T)
    assert d.isVisible() and "line.k" in d.error.text() and _script(win) == before and not win.messages_dock.isVisible()


def test_a_name_that_another_one_gives_up(qtbot, circuit):
    win = circuit(POLE, "new linespacing.n2 nconds=1 nphases=1 units=m x=[0] h=[9]")
    d = _window(qtbot, win)
    d.list.setCurrentRow(1)
    d.name.setFocus()
    d.name.selectAll()
    _keys("n3")
    d.list.setCurrentRow(0)
    d.name.setFocus()
    d.name.selectAll()
    _keys("n2")
    assert "still has another one with the name N2" in d.status.text()
    d.name.setFocus()
    d.name.selectAll()
    _keys("n4")
    _ok(qtbot, win, d)
    assert sorted(win.project.geometries) == ["n3", "n4"]


# ------------------------------------------------------------------- the file
def test_import_and_export(qtbot, circuit, monkeypatch, tmp_path):
    win = circuit("new linespacing.ieee_605 nconds=1 nphases=1 units=m x=[0] h=[9]")
    d = _window(qtbot, win)
    asked = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: asked.append(a[2]) or (str(EXAMPLES / "line_geometries.csv"), ""))
    _click(d.load_button)
    assert asked[0].endswith("line_geometries.csv")
    assert _names(d) == ["IEEE_605", "IEEE_601", "IEEE_602", "IEEE_603", "IEEE_604"] and d.name.text() == "IEEE_601"
    assert d.status.text() == "5 geometries from line_geometries.csv. OK puts them in the circuit" and len(d.drawing.cables) == 4
    d.list.setCurrentRow(0)
    assert _rows(d) == [("C", "0.1524", "8.8392"), ("N", "0", "7.3152")]            # the one of the file takes its place
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "mine"), ""))
    _click(d.save_button)
    assert "5 geometries saved" in d.status.text()
    d.reject()                                                                     # and nothing to lose
    assert not d.isVisible()
    got = {g.name: g for g in geo.read(decode((tmp_path / "mine.csv").read_bytes()))}
    assert got == {g.name: g for g in geo.read(decode((EXAMPLES / "line_geometries.csv").read_bytes()))}
    d = _window(qtbot, win)
    d.load_file(str(tmp_path / "mine.csv"))
    _ok(qtbot, win, d)
    assert len(win.project.geometries) == 5 and Path(settings.store().value("geometries/file")).name == "mine.csv"
    a = win.project.geometries["ieee_601"]
    assert a == replace(got["IEEE_601"], conductors=a.conductors) and [c.x for c in a.conductors] == ["0.762", "0", "2.1336", "1.2192"]


@pytest.mark.parametrize("text, says", [
    ("name;x;y\n", "line 1: the first line has to name the columns name;phase;x;y, and these are missing: phase"),
    ("name;phase;x;y\nP;A;0;nine\n", "line 2: 'nine' is not a number"), ("name;phase;x;y\n;A;0;9\n", "line 2: the name"),
    ("name;phase;x;y\nP;A;0;9\nP;R;0;9\n", "line 3: 'R' is not a phase"), ("name;phase;x;y\nP;A;0;9\nP;A;1;9\n", "line 3: this geometry has the phase twice"),
    ("name;phase;x;y\nP;A;0;\n", "line 2: Y is missing"), ("name;phase;x;y\nP;A;0;-9\n", "line 2: Y, the height"),
    ("name;phase;x;y\nP;A;0;9\nP;B;0;9\n", "line 3: another conductor"), ("name;phase;x;y\n", "it has no geometries")])
def test_a_file_that_does_not_serve(qtbot, circuit, tmp_path, text, says):
    d = _window(qtbot, circuit(POLE))
    (tmp_path / "f.csv").write_text(text)
    d.load_file(str(tmp_path / "f.csv"))
    assert d.error.isVisible() and d.error.text().startswith("f.csv, line") and says in d.error.text() and _names(d) == ["N1"] and not d.changed()


def test_the_rows_go_to_a_spreadsheet(qtbot, circuit, monkeypatch):
    """Without the columns that are not there; and what a spreadsheet has comes to them."""
    d = _window(qtbot, circuit(POLE))
    d.view.selectRow(0)
    kept = QApplication.clipboard()
    monkeypatch.setattr(table_dialog, "clipboard", lambda: _Clipboard)
    monkeypatch.setattr(table_dialog.QLocale, "decimalPoint", lambda _self: ".")
    QTest.keySequence(d.view, "Ctrl+C")
    assert _Clipboard.said == "A\t-0.6\t9" and kept is not None
    _Clipboard.said = "B\t0,5\t8\nN\t0\t7\n"
    d.view.go(0, PHASE)
    QTest.keySequence(d.view, "Ctrl+V")
    assert _rows(d)[:2] == [("B", "0.5", "8"), ("N", "0", "7")] and d.status.text() == "2 row(s) pasted"


class _Clipboard:
    said = ""

    @classmethod
    def setText(cls, text):
        cls.said = text

    @classmethod
    def text(cls):
        return cls.said
