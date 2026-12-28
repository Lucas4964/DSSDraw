"""The LineCode of the next lines, in the side bar: one of the circuit, or the one of a geometry and a cable."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QEvent, QObject, QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

import mouse
from dssdraw.project.renaming import Rename
from dssdraw.ui import settings, theme
from dssdraw.ui.cable_file import FILE
from dssdraw.ui.line_code_dialog import LineCodeDialog
from dssdraw.ui.line_geometry_dialog import LineGeometryDialog
from dssdraw.ui.main_window import MainWindow

from test_line_boxes import NEUTRAL, _pick, _says, _tells
from test_line_geometry_dialog import BIG, EXAMPLES, POLE, _click, _script
from test_navigation import T, _open, window  # noqa: F401

K = Qt.Key
CODES = ("new linecode.three nphases=3 units=km r1=0.2 normamps=510", "new linecode.other nphases=3 units=mi",
         "new linecode.two nphases=2 units=kft", "new linecode.one nphases=1 units=m", "new linecode.four nphases=4 units=none")


@pytest.fixture
def circuit(qtbot, window, tmp_path):  # noqa: F811
    _new(qtbot, window, tmp_path / "m.dss", *CODES)
    _arrow(window)
    return window


def _arrow(win) -> None:
    """Show the boxes of the lines, or put them away."""
    QTest.mouseClick(win.side.selection.lines, mouse.LEFT)
    QApplication.processEvents()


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
    page.set_letters("AB")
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


# --------------------------------------------------- a geometry and a cable
@pytest.fixture
def closed(qtbot, window, tmp_path):  # noqa: F811
    """As the program begins."""
    settings.store().setValue(FILE, str(EXAMPLES / "cables_distribution.csv"))
    _new(qtbot, window, tmp_path / "m.dss", POLE, "new linespacing.two nconds=2 nphases=2 units=m x=[0 1] h=[9 9]", *CODES)
    return window


@pytest.fixture
def poles(closed):
    _arrow(closed)
    return closed


def _choose(win, geometry: str = "N1", cable: str = BIG, neutral: str = ""):
    boxes = win.side.selection.boxes
    for name in {"geometry": geometry, "cable": cable, "neutral": neutral}.items():
        boxes.choose(**dict([name]))
    return win.side.selection


def test_each_line_on_its_own_phases(qtbot, poles):
    """Chosen once: the letters that are on choose the places, and each LineCode is made only once, before its line."""
    win, page = poles, poles.side.selection
    b = page.boxes
    assert _says(b) == ["none", "none", "same cable"] and _tells(b) == ""
    _pick(b.geometry, "n1")
    assert _tells(b) == "The cable is missing" and page.line_code == ""
    _pick(b.cable, "336 nex")
    assert _says(b) == ["N1", BIG, "same cable"] and _tells(b) == ""
    for x, letters in zip(range(-200, 100, 50), ("ABC", "BC", "A", "ABCN", "AC", "BC")):
        _letters(win, letters)
        code = f"N1-{BIG}-{letters}"
        assert page.line_code == page.code.currentText() == code and page.code.toolTip().startswith(code)
        assert _line(qtbot, win, x) == {"phases": str(len(letters)), "linecode": code.lower(), "units": "km", "normamps": "510", "length": "1"}
    new = [ln.split()[1] for ln in _script(win) if ln.startswith("New L") and "LineGeometry" not in ln]
    assert [n for n in new if n.startswith("LineCode")] == [f"LineCode.N1-{BIG}-{x}" for x in ("ABC", "BC", "A", "ABCN", "AC")]
    assert max(k for k, n in enumerate(new) if n.startswith("LineCode")) < min(k for k, n in enumerate(new) if n.startswith("Line."))


def test_one_undo_takes_the_line_and_its_code(qtbot, poles):
    win, was = poles, _script(poles)
    _choose(win, neutral=NEUTRAL)
    assert _line(qtbot, win, 0)["linecode"] == f"n1-{BIG}+{NEUTRAL}-abc".lower() and len(_script(win)) == len(was) + 5
    for undo, want in ((True, len(was)), (False, len(was) + 5)):
        with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
            win.ctl.undo() if undo else win.ctl.redo()
        assert len(_script(win)) == want
    assert _says(win.side.selection.boxes) == ["N1", BIG, NEUTRAL]                # what was chosen is not of the circuit


def test_what_was_chosen_last_counts(qtbot, poles):
    win, page = poles, _choose(poles)
    b = page.boxes
    _type(page.code, "thr")
    assert page.line_code == "THREE" and _says(b) == ["none", "none", "same cable"] and _tells(b) == ""
    assert _line(qtbot, win, -150)["linecode"] == "three"
    _pick(b.geometry, "n1")
    assert page.line_code == page.code.currentText() == ""
    _pick(b.cable, "336 nex")
    assert page.code.currentText() == f"N1-{BIG}-ABC"
    _letters(win, "AB")
    page.choose_code("three")                                                    # of another number of conductors
    assert page.code.currentText() == f"N1-{BIG}-AB"
    _type(page.code, "")
    assert page.line_code == "" and _says(b) == ["none", "none", "same cable"] and _line(qtbot, win, 0)["linecode"] == ""
    _choose(win)
    for box in (b.geometry, b.cable):
        _pick(box, "")
    assert _says(b) == ["none", "none", "same cable"] and _tells(b) == "" and page.line_props() == ()


def test_one_of_the_list_that_they_gave(qtbot, poles):
    """The boxes say what it is made of, and go on for the other letters."""
    win, page = poles, _choose(poles, neutral=NEUTRAL)
    _line(qtbot, win, -100)
    _type(page.code, "three")
    _type(page.code, "n1")
    assert page.line_code == f"N1-{BIG}+{NEUTRAL}-ABC" and _says(page.boxes) == ["N1", BIG, NEUTRAL]
    _letters(win, "BC")
    assert _line(qtbot, win, 0)["linecode"] == f"n1-{BIG}+{NEUTRAL}-bc".lower()


def test_letters_without_a_place(qtbot, poles):
    """The side bar says it, and the line that is drawn has no LineCode."""
    win, page = poles, _choose(poles, geometry="TWO")
    assert _tells(page.boxes) == "The geometry TWO has 2 phase(s)" and page.line_code == page.code.currentText() == ""
    was = _script(win)
    assert _line(qtbot, win, -100)["linecode"] == "" and len(_script(win)) == len(was) + 1
    assert win.notice.isVisible() and win.notice.text.text() == "The line line1 has no LineCode: the geometry TWO has 2 phase(s)."
    _letters(win, "BCN")
    assert _tells(page.boxes) == "The geometry TWO has no neutral"
    _letters(win, "BC")
    assert _tells(page.boxes) == "" and _line(qtbot, win, 0)["linecode"] == f"two-{BIG}-bc".lower()


def test_a_component_with_a_geometry_and_a_cable(qtbot, poles):
    """One of the menus goes with the pointer: a line has its LineCode, and a switch none."""
    win, _page = poles, _choose(poles)
    for what, code in (("Line", f"n1-{BIG}-abc".lower()), ("Switch", "")):
        before = set(win.project.objects.get("Line", ()))
        win.start_place(what)
        mouse.click(win.canvas, win.canvas.viewport().rect().center() + QPoint(-120 if code else 120, 80))
        qtbot.waitUntil(lambda: not win.tool.pending, timeout=T)
        name, = set(win.project.objects["Line"]) - before
        assert _props(win, name, "linecode")["linecode"] == code


def test_the_boxes_follow_the_circuit(qtbot, poles, tmp_path):
    win, page = poles, _choose(poles)
    _line(qtbot, win, -100)
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.ctl.edit("rename", lambda ops: ([Rename("LineSpacing", "n1", "pole"), Rename("WireData", BIG, "mine")], None, None))
    assert _says(page.boxes) == ["POLE", "MINE", "same cable"] and page.line_code == "POLE-MINE-ABC"
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.ctl.edit("delete", lambda ops: (ops.delete(["linespacing.pole"]), None, None))
    assert _says(page.boxes) == ["none", "MINE", "same cable"] and _tells(page.boxes) == "The geometry is missing"
    _new(qtbot, win, tmp_path / "other.dss", POLE)
    assert _says(page.boxes) == ["none", "none", "same cable"] and _tells(page.boxes) == "" and page.line_code == ""


def test_the_buttons_of_the_boxes(qtbot, poles, monkeypatch, tmp_path):
    win, page = poles, _choose(poles)
    b = page.boxes
    QTest.mouseClick(b.more, mouse.LEFT)
    qtbot.waitUntil(lambda: any(d.isVisible() for d in win.findChildren(LineGeometryDialog)), timeout=T)
    d, = win.findChildren(LineGeometryDialog)
    assert d.current.arrangement().name == "N1"
    d.show_name("TWO")
    _click(d.ok)
    qtbot.waitUntil(lambda: not win.findChildren(LineGeometryDialog), timeout=T)
    assert _says(b) == ["TWO", BIG, "same cable"]                               # the one that was there at OK
    b.choose(geometry="N1")
    QTest.mouseClick(page.more, mouse.LEFT)                                     # a LineCode that is not in the circuit yet
    qtbot.waitUntil(lambda: any(d.isVisible() for d in win.findChildren(LineCodeDialog)), timeout=T)
    d, = win.findChildren(LineCodeDialog)
    assert d.name.currentText() == f"N1-{BIG}-ABC" and d.grid.columns[0] == [BIG] * 4 and d.grid.columns[1] == list("ABCN")
    d.reject()                                                                  # nothing to ask about
    qtbot.waitUntil(lambda: not win.findChildren(LineCodeDialog), timeout=T)
    file = tmp_path / "mine.csv"
    file.write_text("name;rac;runits;diam;radunits\nMINE;0.2;km;16;mm\n")
    monkeypatch.setattr("dssdraw.ui.cable_file.QFileDialog.getOpenFileName", lambda *a, **k: (str(file), ""))
    QTest.mouseClick(b.browse, mouse.LEFT)
    assert b.cable.names() == ["MINE"] and _says(b)[1] == "none" and _tells(b) == "The cable is missing"


# --------------------------------------------------- behind the arrow
def _beside(page) -> tuple[str, str]:
    """What the row of the arrow says beside its title: whole, as in the tip, and the color that is painted there."""
    row = page.lines
    img = row.grab(row.rect().adjusted(row.column, 0, 0, 0)).toImage()
    points = (img.pixelColor(x, y) for x in range(img.width()) for y in range(img.height()))
    inks = {c.name() for c in points if c.alpha() == 255}                       # (the row has no background of its own)
    return row.toolTip().rpartition("\n")[0], " ".join(sorted(inks & {theme.ERROR, theme.TEXT}))


def test_only_the_name_and_the_bus_at_first(closed):
    """A click anywhere in the row shows the boxes, and so does the space bar.  Nothing moves sideways."""
    page, b = closed.side.selection, closed.side.selection.boxes
    inside = (*b.boxes, b.more, b.browse, page.code, page.more)

    def left(w) -> int:
        return w.mapTo(page, QPoint()).x()

    was, tall = (left(page.name), page.name.width()), page.tree.height()
    assert page.name.isVisible() and page.bus.isVisible() and not any(w.isVisible() for w in inside)
    QTest.mouseClick(page.lines, mouse.LEFT, pos=QPoint(page.lines.width() - 3, 3))
    QApplication.processEvents()
    assert all(w.isVisible() for w in inside) and page.tree.height() < tall
    assert {left(w) for w in (page.name, page.bus, *b.boxes, page.code)} == {was[0]} and page.name.width() == was[1]
    page.bus.setFocus()
    way = []
    for _ in range(4):
        QTest.keyClick(QApplication.focusWidget(), K.Key_Tab)
        way.append(QApplication.focusWidget())
    assert way == [page.lines, *b.boxes]
    page.lines.setFocus()
    QTest.keyClick(page.lines, K.Key_Space)
    QApplication.processEvents()
    assert not any(w.isVisible() for w in inside) and page.tree.height() == tall


def test_the_next_window_begins_as_this_one_was_left(qtbot, window):  # noqa: F811
    shown = []

    class Watch(QObject):
        def eventFilter(self, o, e) -> bool:
            if e.type() == QEvent.Type.Show and o.isWidgetType() and o.isWindow():
                shown.append(type(o))
            return False

    watch = Watch()
    for left in (True, False):
        _arrow(window)
        QApplication.instance().installEventFilter(watch)
        again = MainWindow()
        qtbot.addWidget(again)
        again.show()
        qtbot.waitExposed(again)
        QApplication.instance().removeEventFilter(watch)
        assert again.side.selection.lines.isChecked() == again.side.selection.code.isVisible() == left
        assert shown == [MainWindow]                                            # and not the boxes, by themselves
        shown.clear()
        again.close()


def test_what_the_closed_row_says(qtbot, closed):
    """What was chosen goes on for the next lines, so its name stays in sight.  In red, why they have none."""
    win, page = closed, closed.side.selection
    assert _beside(page) == ("", "")
    _choose(win)
    for letters in ("BC", "ABC"):
        _letters(win, letters)
        assert _beside(page) == (f"N1-{BIG}-{letters}", theme.TEXT)
    page.boxes.choose(geometry="TWO")
    assert _beside(page) == ("The geometry TWO has 2 phase(s)", theme.ERROR)
    page.choose_code("three")
    assert _beside(page) == ("THREE", theme.TEXT) and _line(qtbot, win, 0)["linecode"] == "three"
    _arrow(win)
    assert _beside(page)[1] == "" and page.code.currentText() == "THREE"        # open, the box says it


def test_a_long_name_in_a_narrow_bar(qtbot, closed):
    """It ends in three dots, and does not make the bar wider."""
    win, page = closed, _choose(closed, neutral=NEUTRAL)
    win.resizeDocks([win.side_dock], [170], Qt.Orientation.Horizontal)
    qtbot.waitUntil(lambda: win.side_dock.width() == 170, timeout=T)
    assert _beside(page) == (f"N1-{BIG}+{NEUTRAL}-ABC", theme.TEXT)
    assert page.fontMetrics().horizontalAdvance(page.line_code) > page.lines.width() and page.lines.geometry().right() < page.width()
    img = page.lines.grab().toImage()
    ink = [(x, y) for x in range(img.width()) for y in range(img.height()) if img.pixelColor(x, y).alpha() > 127]
    end = max(x for x, _y in ink)
    assert len({y for x, y in ink if x > end - 6}) <= 3                         # (a letter would be taller)


def test_closed_while_somebody_types(poles):
    """What was typed counts, as in going to another box, and the keys stay at the arrow."""
    page = poles.side.selection
    for box, text in ((page.boxes.geometry, "n1"), (page.boxes.cable, BIG.lower())):
        QTest.mouseClick(box.lineEdit(), mouse.LEFT)
        for ch in text:
            QTest.keyClicks(QApplication.activePopupWidget() or box, ch)
        QTest.keyClick(QApplication.activePopupWidget(), K.Key_Escape)          # (the list closes, and the text stays)
        _arrow(poles)
        assert QApplication.focusWidget() is page.lines
        _arrow(poles)
    assert _says(page.boxes) == ["N1", BIG, "same cable"] and page.line_code == f"N1-{BIG}-ABC"
