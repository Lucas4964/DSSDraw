"""Tools > Line code from cables: the table, the drawing, the matrices and what the circuit gets."""

from __future__ import annotations

from pathlib import Path

import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox, QPushButton

import mouse
from dssdraw.project import arrangement as arr
from dssdraw.engine.client import EngineCrashed
from dssdraw.ui import line_engine, settings, table_dialog
from dssdraw.ui.cables_dialog import FILE
from dssdraw.ui.line_code_dialog import CABLE, PHASE, X, Y, LineCodeDialog

from test_navigation import T, _open, window  # noqa: F401

K = Qt.Key
EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
BIG, NEUTRAL, THIN = "336_CA_NEXANS", "1/0_CA_NEXANS", "4/0_CA_NEXANS"
POLE = ((BIG, "A", "-0.6", "9"), (BIG, "B", "0", "9.2"), (BIG, "C", "0.6", "9"), (NEUTRAL, "N", "0", "7.2"))


@pytest.fixture
def circuit(qtbot, window, tmp_path):  # noqa: F811
    settings.store().setValue(FILE, str(EXAMPLES / "cables_distribution.csv"))
    _new(qtbot, window, tmp_path)
    return window


def _new(qtbot, win, tmp_path, *lines: str) -> None:
    master = tmp_path / "m.dss"
    master.write_bytes(("\r\n".join(["clear", "new circuit.x basekv=13.8", *lines]) + "\r\n").encode())
    _open(qtbot, win, master)


def _window(qtbot, win) -> LineCodeDialog:
    win.act_line_codes.trigger()
    qtbot.waitUntil(lambda: any(d.isVisible() for d in win.findChildren(LineCodeDialog)), timeout=T)
    d = next(d for d in win.findChildren(LineCodeDialog) if d.isVisible())
    qtbot.waitUntil(lambda: QApplication.activeWindow() is d, timeout=T)
    return d


def _center(d, r, c) -> QPoint:
    return d.view.visualRect(d.grid.index(r, c)).center()


def _keys(text, key=K.Key_Return) -> None:
    """Type where the letters go: the list that is open, or the widget with the focus."""
    for ch in text:
        QTest.keyClicks(QApplication.activePopupWidget() or QApplication.focusWidget(), ch)
    QTest.keyClick(QApplication.activePopupWidget() or QApplication.focusWidget(), key)
    QApplication.processEvents()                                         # Qt closes a cell with the next events


def _type(d, r, c, text, key=K.Key_Return) -> None:
    """Click a cell, type over it and leave it with a key."""
    QTest.mouseClick(d.view.viewport(), mouse.LEFT, pos=_center(d, r, c))
    _keys(text, key)


def _rows(d) -> tuple:
    return tuple(zip(*d.grid.columns))


def _fill(d, rows=POLE) -> None:
    d.grid.replace([list(c) for c in zip(*rows)])


def _calculated(qtbot, d) -> None:
    qtbot.waitUntil(lambda: d.matrices is not None and d.result_of == d._key(), timeout=T)


def _ok(qtbot, win, d) -> None:
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T):
        mouse_click(d.ok)
    qtbot.waitUntil(lambda: not win.findChildren(LineCodeDialog), timeout=T)


def mouse_click(w) -> None:
    QTest.mouseClick(w, mouse.LEFT)


def _names(win, cls) -> list[str]:
    return sorted(win.project.objects.get(cls, []))


def _value(win, cls, name, prop) -> str:
    s = win.project.session
    return win.ctl.session_exec.submit(lambda: s.property_value(cls, name, prop)).result(timeout=T)


def _make(qtbot, win, name="POLE", rows=POLE) -> None:
    d = _window(qtbot, win)
    _fill(d, rows)
    d.name.set_text(name)
    _ok(qtbot, win, d)


def test_a_line_code_with_the_keyboard(qtbot, circuit):
    """The cables, column by column; the phases come by themselves."""
    win = circuit
    d = _window(qtbot, win)
    assert d.file.text() == "cables_distribution.csv" and len(d.view.names) == 155 and _rows(d) == () and d.view.hasFocus()
    order, w = [], d.load                                                # the order of Tab is the one on the screen
    while w is not d.load or not order:
        order += [w.text()] if isinstance(w, QPushButton) else []
        w = w.nextInFocusChain()
    assert order[:5] == ["Import...", "Export...", "OK", "Cancel", "Help"]
    for r in range(3):
        _type(d, r, CABLE, "nex 336 ca_")
    _type(d, 3, CABLE, "1/0 ca_nex")
    assert _rows(d) == tuple((c, p, "", "") for c, p, _x, _y in POLE)
    assert [d.grid.text(0, c) for c in range(Y + 1, 7)] == ["0.206", "16.9", "510"]
    assert d.matrices is None and "Row 1" in d.status.text() and "X" in d.status.text()
    _type(d, 0, X, "-0,6")                                               # a decimal comma, and Enter goes down
    for text in ("0", "0,6", "0"):
        _keys(text)
    _type(d, 0, Y, "9")
    for text in ("9.2", "9", "7,2"):
        _keys(text)
    assert _rows(d) == POLE
    _calculated(qtbot, d)
    assert d.status.text() == "Give it a name" and "510 A" in d.current.text()
    assert [t.grid.titles for t in d.tables] == [["A", "B", "C"]] * 3 and float(d.tables[0].grid.text(0, 0)) == pytest.approx(0.336, abs=0.01)

    mouse_click(d.ok)                                                    # without a name
    assert d.isVisible() and d.error.isVisible() and "name" in d.error.text() and d.name.hasFocus()
    assert not _names(win, "LineCode")
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T):
        _keys("my pole")                                                 # Enter there is OK
    qtbot.waitUntil(lambda: not win.findChildren(LineCodeDialog), timeout=T)
    assert (_names(win, "WireData"), _names(win, "LineGeometry"), _names(win, "LineCode")) == \
        (["1/0_ca_nexans", "336_ca_nexans"], ["my_pole"], ["my_pole"])
    assert "MY_POLE" in win.status.hint.text() and win.side.selection.code.currentText() == "MY_POLE"
    assert (_value(win, "LineCode", "my_pole", "normamps"), _value(win, "LineCode", "my_pole", "units")) == ("510", "km")
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.act_undo.trigger()
    assert not _names(win, "WireData") and not _names(win, "LineGeometry") and not _names(win, "LineCode")
    assert win.side.selection.line_props() == () and win.side.selection.code.names() == [""]


def test_the_mouse_and_the_lists(qtbot, circuit):
    d = _window(qtbot, circuit)
    QTest.mouseDClick(d.view.viewport(), mouse.LEFT, pos=_center(d, 0, CABLE))
    box = d.view.lists.box
    assert box.list.isVisible() and box.list.model().rowCount() == 155
    one = box.list.model().index(10, 0)
    name = one.data()
    box.list.scrollTo(one)
    QTest.mouseClick(box.list.viewport(), mouse.LEFT, pos=box.list.visualRect(one).center())
    assert _rows(d) == ((name, "A", "", ""),) and d.view.state() == d.view.State.NoState
    cell = d.view.visualRect(d.grid.index(0, PHASE))                     # the arrow of the phase
    QTest.mouseClick(d.view.viewport(), mouse.LEFT, pos=QPoint(cell.right() - 6, cell.center().y()))
    box = d.view.lists.box
    assert box.list.isVisible() and box.list.currentIndex().data() == "A"
    QTest.keyClick(QApplication.activePopupWidget(), K.Key_Down)
    QTest.keyClick(QApplication.activePopupWidget(), K.Key_Return)
    assert _rows(d) == ((name, "B", "", ""),)
    _type(d, 0, PHASE, "d")
    assert _rows(d) == ((name, "B", "", ""),) and "'d' is not a phase" in d.status.text()
    QTest.keyClick(d.view, K.Key_F4)
    assert QApplication.activePopupWidget() is not None
    QTest.keyClick(QApplication.activePopupWidget(), K.Key_Escape)
    QTest.keyClick(QApplication.focusWidget(), K.Key_Escape)
    assert d.isVisible()                                                 # Escape closed the list, and then the cell


def test_tab_goes_through_the_cells_that_take_values(qtbot, circuit):
    d = _window(qtbot, circuit)
    _type(d, 0, CABLE, "336 ca_nex", K.Key_Tab)
    for text in ("c", "1,5", "8"):
        _keys(text, K.Key_Tab)
    assert _rows(d) == ((BIG, "C", "1.5", "8"),)
    assert (d.view.currentIndex().row(), d.view.currentIndex().column()) == (1, CABLE)


def test_one_cable_for_several_rows(qtbot, circuit):
    d = _window(qtbot, circuit)
    _fill(d)
    d.view.go(0, CABLE)
    QTest.mouseClick(d.view.viewport(), mouse.LEFT, Qt.KeyboardModifier.ShiftModifier, _center(d, 2, CABLE))
    assert len(d.view.selectedIndexes()) == 3
    cell = d.view.visualRect(d.grid.index(1, CABLE))
    QTest.mouseClick(d.view.viewport(), mouse.LEFT, pos=QPoint(cell.right() - 6, cell.center().y()))       # they stay selected
    _keys("4/0 ca_nex")
    assert [r[CABLE] for r in _rows(d)] == [THIN, THIN, THIN, NEUTRAL]
    QTest.keyClick(d.view, K.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert _rows(d) == POLE


def test_the_buttons_of_the_rows(qtbot, circuit):
    d = _window(qtbot, circuit)
    _fill(d, POLE[:1])
    d.view.go(0, Y)
    mouse_click(d.copy)
    assert _rows(d)[1] == (BIG, "B", "-0.6", "9") and d.view.currentIndex().column() == X
    assert "Row 2" in d.status.text() and "same place as row 1" in d.status.text()
    _keys("0")
    d.view.go(1, X)
    mouse_click(d.up)
    assert [r[PHASE] for r in _rows(d)] == ["B", "A"] and d.view.currentIndex().row() == 0
    mouse_click(d.up)                                                    # it is the first one
    mouse_click(d.down)
    assert [r[PHASE] for r in _rows(d)] == ["A", "B"] and d.view.currentIndex().row() == 1
    mouse_click(d.add)
    assert _rows(d)[2] == ("", "C", "", "") and d.view.currentIndex().column() == CABLE
    assert "Row 3: choose the cable" in d.status.text()
    mouse_click(d.remove)
    _calculated(qtbot, d)
    assert len(_rows(d)) == 2 and d.status.text() == "Give it a name" and [len(m) for m in d.matrices] == [2, 2, 2]


@pytest.mark.parametrize("change, said, at", [
    ({0: ("336_ca", "A", "-0.6", "9")}, "there is no cable 336_CA", (0, CABLE)),
    ({2: (BIG, "A", "0.6", "9")}, "Row 3: the same phase as in row 1", (2, PHASE)),
    ({1: (BIG, "", "0", "9.2")}, "Row 2: choose the phase", (1, PHASE)),
    ({1: (BIG, "B", "0", "")}, "Row 2: fill in Y", (1, Y)),
    ({3: (NEUTRAL, "N", "0", "0")}, "Row 4: Y, the height", (3, Y)),
    ({3: (NEUTRAL, "N", "0", "9.2")}, "Row 4: in the same place as row 2", (3, X)),
])
def test_what_is_wrong_in_words(qtbot, circuit, change, said, at):
    d = _window(qtbot, circuit)
    _fill(d, [change.get(r, row) for r, row in enumerate(POLE)])
    d.name.set_text("P")
    assert said.lower() in d.status.text().lower() and d.matrices is None and not d.error.isVisible()
    d.view.go(0, 0)
    mouse_click(d.ok)
    assert d.isVisible() and d.error.isVisible() and said.lower() in d.error.text().lower() and d.status.text() == ""
    assert (d.view.currentIndex().row(), d.view.currentIndex().column()) == at
    _fill(d)                                                             # and right again
    _calculated(qtbot, d)
    assert not d.error.isVisible() and d.status.text() == ""


def test_soil_frequency_and_neutral(qtbot, circuit):
    d = _window(qtbot, circuit)
    _fill(d)
    _calculated(qtbot, d)
    first = d.matrices
    d.rho.setText("1000")
    _calculated(qtbot, d)
    wet, d_r = d.matrices, float(d.matrices[0][0][0]) - float(first[0][0][0])
    assert d_r > 0
    d.earth.setCurrentText("Deri")
    _calculated(qtbot, d)
    assert arr.apart(wet, d.matrices) > arr.SAME
    d.reduce.setChecked(False)
    _calculated(qtbot, d)
    assert [t.grid.titles for t in d.tables] == [["A", "B", "C", "N"]] * 3 and len(d.matrices[0]) == 4
    d.rho.setText("0")
    assert "Rho" in d.status.text() and d.matrices is None
    mouse_click(d.ok)
    assert "Rho" in d.error.text() and d.isVisible()


def test_opened_again_and_changed(qtbot, circuit):
    """Name brings back the cables, the soil and the earth model.  OK without a change writes nothing."""
    win = circuit
    d = _window(qtbot, win)
    _fill(d, (POLE[3], *POLE[:3]))                                       # the neutral first, which OpenDSS would not say
    d.name.set_text("POLE")
    d.rho.setText("250")
    d.earth.setCurrentText("FullCarson")
    _ok(qtbot, win, d)
    code = _value(win, "LineCode", "pole", "rmatrix")
    revision = win.project.revision

    d = _window(qtbot, win)
    assert d.name.names() == ["POLE"] and _rows(d) == ()
    mouse_click(d.name)
    QTest.mouseClick(d.name, mouse.LEFT, pos=QPoint(d.name.width() - 6, d.name.height() // 2))
    QTest.keyClick(QApplication.activePopupWidget(), K.Key_Down)
    QTest.keyClick(QApplication.activePopupWidget(), K.Key_Return)
    _calculated(qtbot, d)
    assert _rows(d) == POLE and (d.rho.text(), d.earth.currentText(), d.status.text()) == ("250", "FullCarson", "")
    mouse_click(d.ok)
    qtbot.waitUntil(lambda: not win.findChildren(LineCodeDialog), timeout=T)
    assert win.project.revision == revision and _value(win, "LineCode", "pole", "rmatrix") == code

    with qtbot.waitSignal(win.ctl.tx_done, timeout=T):
        win.ctl.edit("line", lambda ops: ([ops.create_element("Line", [], name="l", extra=(("linecode", "POLE"),))[0]], None, None))
    d = _window(qtbot, win)
    d.open_arrangement("POLE")
    _calculated(qtbot, d)
    _type(d, 0, CABLE, "4/0 ca_nex")
    assert "OK replaces it" in d.status.text()
    _ok(qtbot, win, d)
    assert _value(win, "Line", "l", "normamps") == "380" and _names(win, "LineCode") == ["pole"]
    assert win.ctl.session_exec.submit(win.project.session.check_consistency).result(timeout=T) == []


def test_a_name_that_the_lines_use_for_something_else(qtbot, circuit, tmp_path):
    win = circuit
    _new(qtbot, win, tmp_path, "new linecode.two nphases=2 units=km", "new linecode.miles units=mi")
    d = _window(qtbot, win)
    _fill(d)
    _calculated(qtbot, d)
    for name, said in (("two", "2 conductor(s)"), ("Miles", "another unit (mi)")):
        d.name.set_text(name)
        assert said in d.status.text()
        mouse_click(d.ok)
        assert d.isVisible() and said in d.error.text()
    d.name.set_text("new")
    assert not d.status.text()
    win.phase_buttons["C"].click()                                       # the next lines have two conductors
    _ok(qtbot, win, d)
    assert _names(win, "LineCode") == ["miles", "new", "two"]
    assert "NEW is in the circuit, for the lines with 3 conductor(s)" in win.status.hint.text()
    assert win.side.selection.line_code == ""
    win.phase_buttons["C"].click()
    assert win.side.selection.line_code == "NEW"


def test_a_line_code_that_is_not_of_these_cables(qtbot, circuit, tmp_path):
    win = circuit
    _make(qtbot, win)
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T):
        win.ctl.edit("other", lambda _ops: ([arr.Create("LineCode", "POLE", (("nphases", "3"), ("units", "km"), ("r1", "0.5")), instead=True)], None, None))
    d = _window(qtbot, win)
    d.open_arrangement("POLE")
    _calculated(qtbot, d)
    assert "is not what these cables give" in d.status.text() and _rows(d) == POLE
    _ok(qtbot, win, d)
    d = _window(qtbot, win)
    d.open_arrangement("POLE")
    _calculated(qtbot, d)
    assert d.status.text() == ""
    d.close()


def test_only_the_geometry_is_in_the_circuit(qtbot, circuit, tmp_path):
    """It stays as it was written, in feet, while the cables and their places are the same."""
    win = circuit
    _new(qtbot, win, tmp_path, "new wiredata.big rac=0.306 runits=mi gmrac=0.0244 gmrunits=ft diam=0.721 radunits=in normamps=530",
         "new linegeometry.two nconds=2 nphases=2", "~ cond=1 wire=big x=-2 h=28 units=ft", "~ cond=2 wire=big x=2 h=28 units=ft",
         "new line.l bus1=sourcebus bus2=b geometry=two phases=2 length=1 units=km")
    d = _window(qtbot, win)
    d.open_arrangement("two")
    _calculated(qtbot, d)
    assert _rows(d) == (("BIG", "A", "-0.6096", "8.5344"), ("BIG", "B", "0.6096", "8.5344"))
    assert "LineGeometry TWO, and no LineCode" in d.status.text()
    _ok(qtbot, win, d)
    assert _names(win, "LineCode") == ["two"] and b"cond=1 wire=big x=-2 h=28 units=ft" in win.ctl.session.doc.master.data
    d = _window(qtbot, win)
    d.open_arrangement("TWO")
    _calculated(qtbot, d)
    d.grid.replace([["BIG", "BIG"], ["A", "B"], ["-1", "1"], ["8", "8"]])
    assert "TWO is in the circuit. OK replaces it" in d.status.text()
    _ok(qtbot, win, d)
    assert b"h=28 units=ft" not in win.ctl.session.doc.master.data
    assert _value(win, "LineGeometry", "two", "conductors").lower().strip("[] ").split() == ["big", "big"]


def test_ok_before_the_answer(qtbot, circuit):
    """OpenDSS did not say yet what the arrangement is: OK waits for it."""
    win = circuit
    _make(qtbot, win)
    revision = win.project.revision
    d = _window(qtbot, win)
    d.open_arrangement("POLE")
    mouse_click(d.ok)
    assert d.isVisible() and not d.isEnabled()
    qtbot.waitUntil(lambda: not win.findChildren(LineCodeDialog), timeout=T)
    assert win.project.revision == revision


def test_nothing_to_choose_from(qtbot, circuit, monkeypatch):
    settings.store().remove(FILE)
    d = _window(qtbot, circuit)
    assert "There are no cables to choose from" in d.status.text() and d.file.text() == "only those of the circuit"
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a: (str(EXAMPLES / "cables_distribution.csv"), ""))
    mouse_click(d.browse)
    assert len(d.view.names) == 155 and "Choose a cable for each row" in d.status.text()


def test_other_files_of_cables(qtbot, circuit, tmp_path, monkeypatch):
    d = _window(qtbot, circuit)
    _fill(d)
    _calculated(qtbot, d)
    mine, bad = tmp_path / "mine.csv", tmp_path / "bad.csv"
    mine.write_text("name;Rac;Runits;Diam;Radunits\nmy cable;0.3;km;12;mm\n")
    bad.write_text("a;b\n1;2\n")
    chosen = [str(bad), str(mine), ""]
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a: (chosen.pop(0), ""))
    mouse_click(d.browse)
    assert "bad.csv has no cables" in d.error.text() and len(d.view.names) == 155 and d.matrices is not None
    mouse_click(d.browse)
    assert d.view.names == ["MY_CABLE"] and d.file.text() == "mine.csv" and not d.error.isVisible()
    assert "there is no cable " + BIG in d.status.text() and d.matrices is None
    mouse_click(d.browse)                                                # cancelled
    assert d.view.names == ["MY_CABLE"] and Path(settings.store().value(FILE)) == mine


def test_import_and_export(qtbot, circuit, tmp_path, monkeypatch):
    win, asked = circuit, []
    d = _window(qtbot, win)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda _p, _t, at, *_a: (asked.append(at), (str(EXAMPLES / "arrangements" / "IEEE_601.csv"), ""))[1])
    mouse_click(d.load)
    _calculated(qtbot, d)
    assert d.name.currentText() == "IEEE_601" and [r[PHASE] for r in _rows(d)] == list("ABCN") and d.status.text() == ""
    assert not _names(win, "LineCode")                                   # only OK puts it in the circuit
    d.reduce.setChecked(False)
    to = tmp_path / "out" / "x"
    to.parent.mkdir()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda _p, _t, at, *_a: (asked.append(at), (str(to), ""))[1])
    mouse_click(d.save)
    assert Path(asked[1]) == EXAMPLES / "arrangements" / "IEEE_601.csv" and str(to) in d.status.text()     # the folder is remembered
    got = arr.read(Path(str(to) + ".csv").read_text())
    assert got == d.arrangement() and not got.reduce
    rows = _rows(d)
    for text, said in (("name;cable\nx;y\n", "phase, x, y"), ("name;cable;phase;x;y\nP;C;A;0;9\nQ;C;A;0;9\n", "line 3: there are two"),
                       ("name;cable;phase;x;y\nP;C;Z;0;9\n", "'Z' is not a phase")):
        bad = tmp_path / "bad.csv"
        bad.write_text(text)
        d.load_file(str(bad))
        assert said in d.error.text() and d.error.isVisible() and _rows(d) == rows
    d.load_file(str(tmp_path / "none.csv"))
    assert d.error.isVisible()
    (tmp_path / "other.csv").write_text("nome;cabo;fase;x;y\nOTHER;NOBODY HAS IT;A;0;9\n")
    d.load_file(str(tmp_path / "other.csv"))
    assert not d.error.isVisible() and "there is no cable NOBODY_HAS_IT" in d.status.text() and d.name.currentText() == "OTHER"
    d.close()
    d = _window(qtbot, win)
    mouse_click(d.load)
    assert Path(asked[-1]) == tmp_path                                  # where the last one was


def test_paste_from_excel(qtbot, circuit, monkeypatch):
    d, board = _window(qtbot, circuit), QApplication.clipboard()

    class Clip:
        def text(self):
            return self.value

        def setText(self, value):
            self.value = value

    clip = Clip()
    monkeypatch.setattr(table_dialog, "clipboard", lambda: clip)
    clip.value = "336 ca nexans\ta\t-0,6\t9\r\n336 ca nexans\tb\t0\t9,2\r\n"
    d.view.setFocus()
    d.view.go(0, CABLE)
    QTest.keyClick(d.view, K.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert _rows(d) == POLE[:2]
    clip.value = "x\ty\r\n"
    d.view.go(0, X)
    QTest.keyClick(d.view, K.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert _rows(d) == POLE[:2] and "'x' does not go in its column" in d.status.text()
    assert board is not None


def test_the_drawing(qtbot, circuit):
    d = _window(qtbot, circuit)
    v = d.drawing
    d.view.go(0, CABLE)
    _fill(d)
    assert [(r, p) for r, p, _x, _y in v.cables] == [(0, "A"), (1, "B"), (2, "C"), (3, "N")] and v.row == 0
    at = v._pixel(0, 7.2).toPoint()
    assert v.rect().contains(at) and v.rect().contains(v._pixel(0, 0).toPoint())
    QTest.mouseMove(v, at)
    QTest.mouseClick(v, mouse.LEFT, pos=at)
    assert d.view.currentIndex().row() == 3 and v.row == 3 and d.view.hasFocus()
    here = v._metres(v._pixel(0.6, 9))
    pos, scale = v._pixel(0.6, 9), v._view()[0]
    v.zoom(4, pos)
    assert v._view()[0] == pytest.approx(4 * scale) and (v._pixel(0.6, 9) - pos).manhattanLength() < 1e-6 and here.y() == pytest.approx(9)
    middle = v._view()[1]
    QTest.mousePress(v, mouse.LEFT, pos=QPoint(60, 60))
    from PyQt6.QtCore import QEvent, QPointF
    from PyQt6.QtGui import QMouseEvent
    to = QPointF(110, 60)
    QApplication.sendEvent(v, QMouseEvent(QEvent.Type.MouseMove, to, v.mapToGlobal(to), Qt.MouseButton.NoButton, mouse.LEFT, mouse.NOMOD))
    QTest.mouseRelease(v, mouse.LEFT, pos=to.toPoint())
    assert v._view()[1].x() == pytest.approx(middle.x() - 50 / v._view()[0]) and d.view.currentIndex().row() == 3
    assert v.pointer.text().startswith("X ")
    v.fit()
    assert v._view()[0] == pytest.approx(scale)


def test_cancel_asks_only_if_something_would_be_lost(qtbot, circuit, monkeypatch):
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *_a: (asked.append(1), QMessageBox.StandardButton.No)[1])
    d = _window(qtbot, circuit)
    d.reject()
    assert not d.isVisible() and not asked
    d = _window(qtbot, circuit)
    _fill(d)
    d.reject()
    assert d.isVisible() and asked == [1]
    monkeypatch.setattr(QMessageBox, "question", lambda *_a: QMessageBox.StandardButton.Yes)
    d.reject()
    assert not d.isVisible()


def test_the_engine_apart_dies_and_comes_back(qtbot, circuit, monkeypatch):
    """And it ends with the window."""
    win, died = circuit, []

    def dies(answers):
        if len(died) < limit:
            died.append(d.engine.engine)
            d.engine.engine.kill()
            raise EngineCrashed("it died")
        return arr.matrices(answers)

    monkeypatch.setattr(line_engine, "matrices", dies)
    d, limit = _window(qtbot, win), 1
    _fill(d)
    _calculated(qtbot, d)                                                # once more, and nobody noticed
    assert len(died) == 1 and d.engine.engine is not died[0]
    limit = 100
    d.rho.setText("400")
    qtbot.waitUntil(lambda: "it died" in d.status.text(), timeout=T)
    assert len(died) == 3 and d.matrices is None
    mouse_click(d.ok)
    assert "it died" in d.error.text() and d.isVisible()
    limit = 0
    d.rho.setText("450")
    _calculated(qtbot, d)
    first = d.engine.engine
    first.kill()
    d.rho.setText("500")
    _calculated(qtbot, d)
    assert d.engine.engine is not first and d.engine.engine.alive
    d.name.set_text("P")
    d.rho.setText("300")                                                 # OK does not wait for the matrices: it asks for them
    assert d.result_of != d._key()
    _ok(qtbot, win, d)
    assert not win.ctl.line_engine.engine.alive and win.ctl.line_engine.closed
    assert _value(win, "LineCode", "p", "rho") == "300"
