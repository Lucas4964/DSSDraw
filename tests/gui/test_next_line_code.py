"""The LineCode of the next lines, in the side bar."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

import mouse
from dssdraw.project.renaming import Rename
from dssdraw.ui.line_code_dialog import LineCodeDialog

from test_navigation import T, _open, window  # noqa: F401

K = Qt.Key
CODES = ("new linecode.three nphases=3 units=km r1=0.2 normamps=510", "new linecode.other nphases=3 units=mi",
         "new linecode.two nphases=2 units=kft", "new linecode.one nphases=1 units=m", "new linecode.four nphases=4 units=none")


@pytest.fixture
def circuit(qtbot, window, tmp_path):  # noqa: F811
    _new(qtbot, window, tmp_path / "m.dss", *CODES)
    return window


def _new(qtbot, win, master, *lines: str) -> None:
    master.write_bytes(("\r\n".join(["clear", "new circuit.x basekv=13.8", *lines]) + "\r\n").encode())
    _open(qtbot, win, master)


def _type(box, text, key=K.Key_Return) -> None:
    QTest.mouseClick(box.lineEdit(), mouse.LEFT)
    box.lineEdit().selectAll()
    for ch in text:
        QTest.keyClicks(QApplication.activePopupWidget() or box, ch)
    if not text:
        QTest.keyClick(box, K.Key_Delete)
        QTest.keyClick(QApplication.activePopupWidget(), K.Key_Escape)
    QTest.keyClick(QApplication.activePopupWidget() or box, key)


def _letters(win, letters: str) -> None:
    for c in sorted(win.phase_buttons, key=lambda c: c not in letters):      # what goes on first: one phase is always on
        if win.phase_buttons[c].isChecked() != (c in letters):
            QTest.mouseClick(win.phase_buttons[c], mouse.LEFT)


def _line(qtbot, win, x: int) -> dict[str, str]:
    """Draw one from an empty place to another one, and read what OpenDSS has."""
    before = set(win.project.objects.get("Line", ()))
    win.start_drawing("Line")
    middle = win.canvas.viewport().rect().center() + QPoint(x, 90)
    mouse.click(win.canvas, middle)
    mouse.click(win.canvas, middle + QPoint(30, 70))
    qtbot.waitUntil(lambda: not win.tool.pending, timeout=T)
    win.use_mode("select")
    return _props(win, *(set(win.project.objects["Line"]) - before))


def _props(win, name: str, *names: str) -> dict[str, str]:
    s = win.project.session
    return {p: win.ctl.session_exec.submit(lambda p=p: s.property_value("Line", name, p)).result(timeout=T).lower()
            for p in names or ("phases", "linecode", "units", "normamps", "length")}


def test_the_lines_take_it(qtbot, circuit):
    win, page = circuit, circuit.side.selection
    assert page.code.names() == ["", "THREE", "OTHER"] and page.code.currentText() == ""
    assert _line(qtbot, win, -200)["linecode"] == ""
    _type(page.code, "thr")
    assert page.line_code == "THREE"
    for x in (-150, -100):                                               # until another one is chosen
        got = _line(qtbot, win, x)
        assert got == {"phases": "3", "linecode": "three", "units": "km", "normamps": "510", "length": "1"}
    _letters(win, "AB")
    assert page.code.names() == ["", "TWO"] and page.code.currentText() == ""
    assert {k: v for k, v in _line(qtbot, win, -50).items() if k in ("phases", "linecode")} == {"phases": "2", "linecode": ""}
    _type(page.code, "two")
    got = _line(qtbot, win, 0)
    assert (got["phases"], got["linecode"], got["units"]) == ("2", "two", "kft")
    _letters(win, "ABCN")
    _type(page.code, "f")
    got = _line(qtbot, win, 50)
    assert (got["phases"], got["linecode"], got["units"]) == ("4", "four", "none")
    _letters(win, "ABC")
    assert page.code.currentText() == "THREE"                            # each number of conductors keeps its own
    _type(page.code, "")
    assert page.line_code == "" and _line(qtbot, win, 100)["linecode"] == ""


@pytest.mark.parametrize("letters", ["A", "B", "C", "AN", "BC", "AC", "BCN", "ABC", "ABCN"])
def test_never_one_of_another_number_of_conductors(qtbot, circuit, letters):
    """OpenDSS would change the phases of the line, and say nothing."""
    win, page = circuit, circuit.side.selection
    for name in ("one", "two", "three", "four"):
        page.choose_code(name)
    _letters(win, letters)
    got = _line(qtbot, win, 0)
    assert got["phases"] == str(len(letters)) and got["linecode"] == ("one", "two", "three", "four")[len(letters) - 1]
    assert page.line_props()[0] == ("linecode", got["linecode"].upper())


def test_a_component_that_goes_with_the_pointer(qtbot, circuit):
    """A line of the menus has it; a switch, which is also a Line for OpenDSS, has none."""
    win = circuit
    win.side.selection.choose_code("three")
    for what, code in (("Line", "three"), ("Switch", "")):
        before = set(win.project.objects.get("Line", ()))
        win.start_place(what)
        mouse.click(win.canvas, win.canvas.viewport().rect().center() + QPoint(-120 if code else 120, 80))
        qtbot.waitUntil(lambda: not win.tool.pending, timeout=T)
        name, = set(win.project.objects["Line"]) - before
        assert _props(win, name, "linecode")["linecode"] == code


def test_what_is_not_a_line_code_goes_back(qtbot, circuit):
    page = circuit.side.selection
    _type(page.code, "three")
    for text in ("nothing", "two"):                                      # (this one has two conductors)
        _type(page.code, text)
        page.name.setFocus()
        assert page.code.currentText() == "THREE" and page.line_code == "THREE"
    _type(page.code, "oth", K.Key_Tab)
    assert page.line_code == "OTHER"


def test_renamed_deleted_and_another_circuit(qtbot, circuit, tmp_path):
    win, page = circuit, circuit.side.selection
    page.choose_code("three")
    page.choose_code("two")
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.ctl.apply(Rename("LineCode", "three", "mine"), "rename")
    assert page.code.currentText() == "MINE" and page.code.names() == ["", "MINE", "OTHER"]
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.ctl.edit("delete", lambda ops: (ops.delete(["linecode.mine"]), None, None))
    assert page.code.currentText() == "" and page.line_props() == ()
    _letters(win, "AB")
    assert page.line_code == "TWO"
    _new(qtbot, win, tmp_path / "other.dss", *CODES)
    assert page.line_code == "" and page.code.names() == ["", "TWO"]


def test_the_button_opens_the_window(qtbot, circuit, tmp_path):
    """With the cables of the LineCode that is chosen, if they are in the circuit."""
    win, page = circuit, circuit.side.selection
    _new(qtbot, win, tmp_path / "cables.dss", "new wiredata.w rac=0.2 runits=km diam=16 radunits=mm normamps=500",
         "new linegeometry.g nconds=1 nphases=1 cond=1 wire=w x=0 h=9 units=m", "new linecode.g nphases=1 units=km",
         "new linecode.plain nphases=1 units=km")
    _letters(win, "A")
    for name, rows in (("G", [["W"], ["A"], ["0"], ["9"]]), ("PLAIN", [[], [], [], []])):
        page.choose_code(name)
        assert page.more.isEnabled()
        QTest.mouseClick(page.more, mouse.LEFT)
        qtbot.waitUntil(lambda: bool(win.findChildren(LineCodeDialog)), timeout=T)
        d, = win.findChildren(LineCodeDialog)
        qtbot.waitUntil(lambda: d.isVisible() and not d._opening, timeout=T)
        assert d.grid.columns == rows
        d.reject()
        qtbot.waitUntil(lambda: not win.findChildren(LineCodeDialog), timeout=T)


def test_no_circuit(window):  # noqa: F811
    page = window.side.selection
    assert not page.more.isEnabled() and page.code.names() == [""] or page.code.names() == []
    page.set_conductors(2)
    assert page.line_props() == ()


def test_clicked_twice(qtbot, circuit):
    """OpenDSS may be busy: only one window opens."""
    win = circuit
    win.act_line_codes.trigger()
    win.act_line_codes.trigger()
    done = []
    win.ctl.session_exec.submit(lambda: None).add_done_callback(done.append)
    qtbot.waitUntil(lambda: bool(done) and bool(win.findChildren(LineCodeDialog)), timeout=T)
    QTest.qWait(100)
    assert len(win.findChildren(LineCodeDialog)) == 1
