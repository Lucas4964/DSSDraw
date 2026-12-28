"""The geometry and the cable of a line, in the window of one line and of several."""

from __future__ import annotations

from pathlib import Path

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog

import mouse
from dssdraw.project.line_geometry import Choice
from dssdraw.ui import settings, theme
from dssdraw.ui.cable_file import FILE
from dssdraw.ui.line_geometry_dialog import LineGeometryDialog
from dssdraw.ui.property_panel import MADE

from test_line_geometry_dialog import BIG, EXAMPLES, POLE, _keys, _new, _say, _script
from test_navigation import T, window  # noqa: F401
from test_properties_window import _shows, _type

K = Qt.Key
THIN, NEUTRAL = "4/0_CA_NEXANS", "1/0_CA_NEXANS"
ENDS = "bus1=sourcebus%s bus2=%s%s"
LINES = ("new line.abc " + ENDS % ("", "b", ""), "new line.bc phases=2 " + ENDS % (".2.3", "c", ".2.3"),
         "new line.an phases=2 " + ENDS % (".1.4", "d", ".1.4"), "new line.a phases=1 " + ENDS % (".1", "e", ".1"))
SWITCH = "new line.sw switch=y " + ENDS % ("", "f", "")
OTHER = "new linespacing.n2 nconds=3 nphases=3 units=m x=[-1 0 1] h=[8 8 8]"


@pytest.fixture
def circuit(qtbot, window, tmp_path):  # noqa: F811
    settings.store().setValue(FILE, str(EXAMPLES / "cables_distribution.csv"))
    return lambda *lines: _new(qtbot, window, tmp_path, *lines)


def _open(qtbot, win, *names: str):
    """The window of these lines."""
    if len(names) == 1:
        win._select_object("Line", names[0])
        win.open_properties()
        _shows(qtbot, win, "Line", names[0])
    else:
        win.canvas.select_group([], [win.project.model.elem_index[f"line.{n}"] for n in names])
        win.open_properties()
        qtbot.waitUntil(lambda: win.props.current == ("Line", names) and win.props.table.rowCount() > 0, timeout=T)
    qtbot.waitUntil(lambda: QApplication.activeWindow() is win.props_dock, timeout=T)
    return win.props.boxes


def _says(boxes) -> list[str]:
    return [box.currentText() or box.lineEdit().placeholderText() for box in boxes.boxes]


def _blue(box) -> bool:
    return theme.TYPED in box.styleSheet()


def _tells(boxes) -> str:
    """The text below the boxes, without its colors."""
    from PyQt6.QtGui import QTextDocumentFragment
    return QTextDocumentFragment.fromHtml(boxes.result.text()).toPlainText() if not boxes.result.isHidden() else ""


def _pick(box, text: str, key=K.Key_Tab) -> None:
    """Click it, type in the place of what it has, and go on: Tab takes the first one of the list."""
    QTest.mouseClick(box.lineEdit(), mouse.LEFT)
    box.lineEdit().selectAll()
    if not text:
        QTest.keyClick(box, K.Key_Delete)
    _keys(text, key)


def _apply(qtbot, win, ok: bool = True) -> None:
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T) as tx:
        QTest.mouseClick(win.props.ok_button, mouse.LEFT)
    assert tx.args[0].ok == ok, tx.args[0].diagnostics
    done = []
    win.ctl.after_edits(lambda: done.append(1))
    qtbot.waitUntil(lambda: bool(done), timeout=T)


def _codes(win, *names: str) -> list[str]:
    return [_say(win, "Line", n, "linecode").upper() for n in names]


# ------------------------------------------------------------------ one line
def test_choose_the_geometry_and_the_cable(qtbot, circuit):
    """Any pieces of the names do.  The LineCode waits in blue, and OK puts everything in the circuit in one step."""
    win = circuit(POLE, *LINES)
    b = _open(qtbot, win, "bc")
    assert _says(b) == ["", "", "same cable"] and _tells(b) == "" and not win.props.pending
    _pick(b.geometry, "n1")
    assert b.geometry.currentText() == "N1" and _blue(b.geometry) and _tells(b) == "The cable is missing"
    assert win.props.value("linecode") == "" and b.cable.hasFocus()
    _keys("336 nex")
    assert _says(b) == ["N1", BIG, "same cable"] and _blue(b.cable) and not _blue(b.neutral)
    assert _tells(b) == f"N1-{BIG}-BC" == win.props.value("linecode") and win.props.pending == [(MADE, Choice("N1", BIG, ""), None)]
    before = _script(win)
    QTest.keyClick(b.cable, K.Key_Return)                                       # Enter again is OK
    qtbot.waitUntil(lambda: not win.props_dock.isVisible(), timeout=T)
    qtbot.waitUntil(lambda: not win.ctl.edits_running, timeout=T)
    new = [ln for ln in _script(win) if ln not in before]
    assert [ln.split()[1] for ln in new] == [f"WireData.{BIG}", f"LineGeometry.N1-{BIG}-BC", f"LineCode.N1-{BIG}-BC", "line.bc"]
    assert new[-1] == LINES[1] + f" linecode=N1-{BIG}-BC units=km" and _codes(win, "bc", "abc") == [f"N1-{BIG}-BC", ""]
    b = _open(qtbot, win, "bc")
    assert _says(b) == ["N1", BIG, "same cable"] and not any(map(_blue, b.boxes)) and _tells(b) == ""
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.undo()
    assert _script(win) == before
    qtbot.waitUntil(lambda: _says(b) == ["", "", "same cable"], timeout=T)


def test_only_for_lines(qtbot, circuit):
    win = circuit(POLE, *LINES, "new load.x bus1=b kv=13.8")
    b = _open(qtbot, win, "abc")
    assert b.geometry.isVisible()
    win._select_object("Load", "x")
    _shows(qtbot, win, "Load", "x")
    assert not b.geometry.isVisible() and not b.result.isVisible()


def test_the_neutral(qtbot, circuit):
    win = circuit(POLE, *LINES)
    b = _open(qtbot, win, "an")
    b.choose(geometry="N1")
    b.choose(cable=BIG)
    _pick(b.neutral, "1/0 ca")
    assert b.neutral.currentText() == NEUTRAL and _tells(b) == f"N1-{BIG}+{NEUTRAL}-AN"
    _apply(qtbot, win)
    b = _open(qtbot, win, "an")
    assert _says(b) == ["N1", BIG, NEUTRAL]
    _pick(b.neutral, "same")
    assert _says(b)[2] == "same cable" and _blue(b.neutral) and _tells(b) == f"N1-{BIG}-AN"
    _pick(b.neutral, "1/0 ca")                                                  # as it was: there is nothing to do
    assert not win.props.pending and _tells(b) == "" and not _blue(b.neutral)
    _pick(b.neutral, "")
    assert _tells(b) == f"N1-{BIG}-AN"                                          # empty is the same cable, too
    _apply(qtbot, win)
    assert _codes(win, "an") == [f"N1-{BIG}-AN"]


def test_what_is_missing_or_wrong(qtbot, circuit):
    """The window tells it before OK, and does not close with it."""
    win = circuit(POLE, OTHER, *LINES, SWITCH, "new linespacing.one nconds=2 nphases=1 units=m x=[0 0] h=[9 7]",
                  "new linespacing.two nconds=2 nphases=2 units=m x=[0 1] h=[9 9]")
    b = _open(qtbot, win, "an")
    before = _script(win)
    _pick(b.cable, "336 nex")
    assert _tells(b) == "The geometry is missing"
    QTest.mouseClick(win.props.ok_button, mouse.LEFT)
    qtbot.waitUntil(lambda: win.props.status.isVisible(), timeout=T)
    assert win.props.status.text() == "The geometry is missing" and win.props_dock.isVisible() and _script(win) == before
    assert not win.messages_dock.isVisible() and b.cable.currentText() == BIG and b.geometry.isEnabled()
    _pick(b.geometry, "n2")
    assert _tells(b) == "The geometry N2 has no neutral" and not win.props.status.isVisible()
    _pick(b.cable, "nothing like it")
    assert b.cable.currentText() == "nothing like it" and "no cable nothing like it" in _tells(b)
    b.choose(cable=BIG)
    b.choose(geometry="TWO")
    assert _tells(b) == "The geometry TWO has 2 phase(s)" and win.props.value("linecode") == ""
    b.choose(geometry="ONE")
    assert _tells(b) == f"ONE-{BIG}-AN"                                         # one with a single phase is for any of them
    b.choose(geometry="N1")
    _apply(qtbot, win)
    b = _open(qtbot, win, "sw")
    b.choose(geometry="N1")
    b.choose(cable=BIG)
    assert _tells(b) == "It is a switch"


def test_emptied_it_is_as_it_was(qtbot, circuit):
    win = circuit(POLE, OTHER, *LINES)
    b = _open(qtbot, win, "abc")
    b.choose(geometry="N1")
    b.choose(cable=BIG)
    _apply(qtbot, win)
    b = _open(qtbot, win, "abc")
    _pick(b.geometry, "n2")
    assert _tells(b) == f"N2-{BIG}-ABC"
    _pick(b.geometry, "")
    assert b.geometry.currentText() == "N1" and not win.props.pending and _tells(b) == ""
    b.choose(geometry="N2")
    win.undo()                                                                  # Ctrl+Z takes what was chosen away
    assert b.geometry.currentText() == "N1" and not win.props.pending
    b.choose(geometry="N2")
    QTest.mouseClick(b.cable.lineEdit(), mouse.LEFT)
    QTest.keyClicks(b.cable, "x")
    win.props.cancel()
    assert not win.props_dock.isVisible() and _says(b) == ["N1", BIG, "same cable"]


# ------------------------------------------------- together with typed values
def test_the_last_one_counts(qtbot, circuit):
    """The geometry and the cable, or the LineCode of the usual list, or an impedance."""
    win = circuit(POLE, "new linecode.mine nphases=3 units=km r1=0.2", *LINES)
    b, props = _open(qtbot, win, "abc"), win.props
    b.choose(geometry="N1")
    b.choose(cable=BIG)
    _type(win, "linecode", "mine")
    assert props.pending == [("linecode", "mine", None)] and _says(b)[:2] == ["", ""] and _tells(b) == ""
    b.choose(geometry="N1")
    b.choose(cable=BIG)
    assert [p for p, _v, _w in props.pending] == [MADE] and props.value("linecode") == f"N1-{BIG}-ABC"
    _type(win, "r1", "0.5")
    assert props.pending == [("r1", "0.5", None)] and _says(b)[:2] == ["", ""]
    b.choose(geometry="N1")
    b.choose(cable=BIG)
    _type(win, "length", "3")
    _type(win, "normamps", "123")
    _type(win, "units", "mi")
    assert [p for p, _v, _w in props.pending] == [MADE, "length", "normamps", "units"]
    _apply(qtbot, win)
    assert [_say(win, "Line", "abc", p).lower() for p in ("linecode", "length", "normamps", "units")] == [
        f"n1-{BIG}-abc".lower(), "3", "123", "mi"]
    assert [ln for ln in _script(win) if "line.abc" in ln] == [LINES[0] + f" linecode=N1-{BIG}-ABC length=3 normamps=123 units=mi"]


def test_phases_and_name_typed_together(qtbot, circuit):
    """The phases that are typed are the ones that count, and the line can get another name at once."""
    win = circuit(POLE, *LINES)
    b = _open(qtbot, win, "abc")
    b.choose(geometry="N1")
    b.choose(cable=BIG)
    _type(win, "bus1", "sourcebus.3.1")
    assert "2" not in _tells(b) and "with 3 conductor(s)" in _tells(b)
    _type(win, "phases", "2")
    _type(win, "bus2", "b.3.1")
    assert _tells(b) == f"N1-{BIG}-CA"
    win.props.set_name("trunk")
    _apply(qtbot, win)
    assert _codes(win, "trunk") == [f"N1-{BIG}-CA"] and _say(win, "Line", "trunk", "phases") == "2"
    assert win.props.current == ("Line", "trunk")


def test_the_impedance_of_the_line_goes_away(qtbot, circuit):
    """OpenDSS would go on with it: with the boxes, and with a LineCode of the usual list."""
    win = circuit(POLE, "new linecode.mine nphases=3 units=km r1=0.2 x1=0.4", LINES[0] + " r1=9 x1=9 normamps=77", LINES[1],
                  "new line.own " + ENDS % ("", "g", "") + " length=2 r1=9 x1=9 normamps=77")
    b = _open(qtbot, win, "abc")
    b.choose(geometry="N1")
    b.choose(cable=BIG)
    _apply(qtbot, win)
    assert [ln for ln in _script(win) if "line.abc" in ln] == [LINES[0] + f" linecode=N1-{BIG}-ABC units=km"]
    assert float(_say(win, "Line", "abc", "rmatrix").strip("[").split()[0]) < 1
    _open(qtbot, win, "own")
    _type(win, "linecode", "mine")
    _apply(qtbot, win)
    assert [ln for ln in _script(win) if "line.own" in ln] == ["new line.own " + ENDS % ("", "g", "") + " linecode=mine length=2 normamps=77"]
    assert float(_say(win, "Line", "own", "r1")) == pytest.approx(0.2)


def test_an_impedance_that_the_script_shares(qtbot, circuit):
    """It cannot be taken out for one line: the window tells it, and the line stays as it is."""
    win = circuit(POLE, "new linecode.mine nphases=3 units=km r1=0.2", *LINES, "batchedit line..* r1=9")
    before = _script(win)
    b = _open(qtbot, win, "abc")
    b.choose(geometry="N1")
    b.choose(cable=BIG)
    QTest.mouseClick(win.props.ok_button, mouse.LEFT)
    qtbot.waitUntil(lambda: win.props.status.isVisible(), timeout=T)
    assert win.props.status.text().startswith("Its own impedance stays in the script") and _script(win) == before
    _type(win, "linecode", "mine")
    QTest.mouseClick(win.props.ok_button, mouse.LEFT)
    qtbot.waitUntil(lambda: win.props.status.isVisible(), timeout=T)
    assert win.props.status.text().startswith("Its own impedance stays in the script") and _script(win) == before


def test_the_window_goes_to_something_else(qtbot, circuit):
    """What was chosen goes to the circuit; and what cannot comes back, with the reason."""
    win = circuit(POLE, *LINES)
    b = _open(qtbot, win, "abc")
    b.choose(geometry="N1")
    b.choose(cable=BIG)
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win._select_object("Line", "bc")
    assert _codes(win, "abc") == [f"N1-{BIG}-ABC"]
    _shows(qtbot, win, "Line", "bc")
    qtbot.waitUntil(lambda: _says(b) == ["", "", "same cable"], timeout=T)
    b.choose(geometry="N1")
    win._select_object("Line", "a")
    qtbot.waitUntil(lambda: win.props.current == ("Line", "bc") and win.props.status.isVisible(), timeout=T)
    assert win.props.status.text() == "The cable is missing" and b.geometry.currentText() == "N1" and _blue(b.geometry)
    b.choose(cable=THIN)
    _apply(qtbot, win)
    assert _codes(win, "bc", "a") == [f"N1-{THIN}-BC", ""]


# ------------------------------------------------------------- several lines
def test_several_lines(qtbot, circuit):
    """Each one gets the LineCode of its phases; and where they are not alike, each keeps what it has."""
    win = circuit(POLE, OTHER, *LINES)
    b = _open(qtbot, win, "abc", "bc", "an", "a")
    b.choose(geometry="N1")
    b.choose(cable=BIG)
    assert _tells(b) == f"N1-{BIG}-ABC, N1-{BIG}-BC, N1-{BIG}-AN, and 1 more"
    before = _script(win)
    _apply(qtbot, win)
    assert _codes(win, "abc", "bc", "an", "a") == [f"N1-{BIG}-{p}" for p in ("ABC", "BC", "AN", "A")]
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.undo()
    assert _script(win) == before
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.act_redo.trigger()
    b = _open(qtbot, win, "bc")
    b.choose(geometry="N2")
    _apply(qtbot, win)
    b = _open(qtbot, win, "abc", "bc", "a")
    assert _says(b) == ["(several)", BIG, "same cable"] and _tells(b) == ""
    _pick(b.cable, "4/0 ca nex")
    assert _says(b) == ["(several)", THIN, "same cable"] and _blue(b.cable) and not _blue(b.geometry)
    assert _tells(b) == f"N1-{THIN}-ABC, N2-{THIN}-BC, N1-{THIN}-A"
    _apply(qtbot, win)
    assert _codes(win, "abc", "bc", "a", "an") == [f"N1-{THIN}-ABC", f"N2-{THIN}-BC", f"N1-{THIN}-A", f"N1-{BIG}-AN"]


def test_some_of_them_stay(qtbot, circuit):
    """The others get theirs, and a bar above the drawing tells which ones did not."""
    win = circuit(POLE, OTHER, *LINES, SWITCH)
    b = _open(qtbot, win, "abc", "an", "sw")
    b.choose(geometry="N2")
    b.choose(cable=BIG)
    assert _tells(b) == f"N2-{BIG}-ABC\nan: the geometry N2 has no neutral; sw: it is a switch"
    _apply(qtbot, win)
    assert win.notice.isVisible() and win.notice.text.text() == "Not changed: an: the geometry N2 has no neutral; sw: it is a switch."
    assert _codes(win, "abc", "an", "sw")[:2] == [f"N2-{BIG}-ABC", ""]
    QTest.mouseClick(win.notice.button, mouse.LEFT)
    assert win.messages_dock.isVisible()
    b = _open(qtbot, win, "an", "sw")                                            # none of them can: it is refused
    b.choose(geometry="N2")
    b.choose(cable=BIG)
    before = _script(win)
    QTest.mouseClick(win.props.ok_button, mouse.LEFT)
    qtbot.waitUntil(lambda: win.props.status.isVisible(), timeout=T)
    assert win.props.status.text() == "an: the geometry N2 has no neutral; sw: it is a switch" and _script(win) == before


# ------------------------------------------------ the phases and the LineCode
FULL = "new linecode.full nphases=3 units=km rmatrix=[1 | 0.1 1 | 0.1 0.1 1] xmatrix=[2 | 0.2 2 | 0.2 0.2 2]"
TWO = "new linecode.two nphases=2 units=km rmatrix=[1 | 0.1 1] xmatrix=[2 | 0.2 2]"
SEQ = "new linecode.seq nphases=3 units=km r1=0.2 x1=0.4 r0=0.5 x0=1.2"
OWN = "new line.own phases=3 " + ENDS % ("", "g", "") + " linecode=full length=2 units=km"


def test_other_phases_in_the_window(qtbot, circuit):
    """The LineCode of a geometry and a cable goes with them.  Another one cannot, and it is told before OpenDSS leaves the
    line with three phases and says nothing."""
    win = circuit(POLE, FULL, *LINES, OWN)
    b = _open(qtbot, win, "abc")
    b.choose(geometry="N1")
    b.choose(cable=BIG)
    _apply(qtbot, win)
    b = _open(qtbot, win, "abc")
    _type(win, "phases", "2")
    assert _tells(b) == f"N1-{BIG}-AB" == win.props.value("linecode") and _says(b) == ["N1", BIG, "same cable"]
    assert not any(map(_blue, b.boxes)) and win.props.pending == [("phases", "2", None)]
    _apply(qtbot, win)
    assert _say(win, "Line", "abc", "phases") == "2" and _codes(win, "abc") == [f"N1-{BIG}-AB"]
    before = _script(win)
    b = _open(qtbot, win, "own")
    _type(win, "phases", "2")
    assert _tells(b) == "The LineCode FULL is for 3 conductor(s), and the line has 2" and win.props.value("linecode") == "full"
    QTest.mouseClick(win.props.ok_button, mouse.LEFT)
    qtbot.waitUntil(lambda: win.props.status.isVisible(), timeout=T)
    assert win.props.status.text() == _tells(b) and _script(win) == before and win.props.pending == [("phases", "2", None)]
    b.choose(geometry="N1")                                                     # and now it can
    b.choose(cable=BIG)
    _apply(qtbot, win)
    assert [_say(win, "Line", "own", p) for p in ("phases", "length", "units")] == ["2", "2", "km"] and _codes(win, "own") == [f"N1-{BIG}-AB"]


def test_a_line_code_of_another_number_of_conductors(qtbot, circuit):
    """It is not in the list.  Typed for several lines, it goes to the ones that can have it."""
    win = circuit(FULL, TWO, SEQ, *LINES)
    t = win.props.table
    b = _open(qtbot, win, "bc")
    assert t.serve == {"linecode": {"two", "seq"}}
    _type(win, "phases", "3")
    assert t.serve == {"linecode": {"full", "seq"}}
    win.props.discard()
    _type(win, "linecode", "full")
    assert _tells(b) == "The LineCode FULL is for 3 conductor(s), and the line has 2" and win.props.pending == [("linecode", "full", None)]
    win.props.discard()
    assert _tells(b) == ""
    b = _open(qtbot, win, "abc", "bc", "an")
    assert t.serve == {"linecode": {"full", "two", "seq"}}
    _type(win, "linecode", "two")
    assert _tells(b) == "abc: the LineCode TWO is for 2 conductor(s), and the line has 3"
    _apply(qtbot, win)
    assert _codes(win, "abc", "bc", "an") == ["", "TWO", "TWO"] and [_say(win, "Line", n, "phases") for n in ("abc", "bc", "an")] == ["3", "2", "2"]
    assert win.notice.text.text() == "Not changed: abc: the LineCode TWO is for 2 conductor(s), and the line has 3."
    b = _open(qtbot, win, "a")
    _type(win, "linecode", "seq")                                               # one for any number of phases
    assert _tells(b) == ""
    _apply(qtbot, win)
    assert _codes(win, "a") == ["SEQ"] and _say(win, "Line", "a", "phases") == "1"


def test_a_line_code_typed_right_after_ok(qtbot, circuit, monkeypatch):
    """What OK sent is shown until the values of the circuit come, but not over what is typed after it."""
    win, said = circuit(POLE, TWO, *LINES), []
    b = _open(qtbot, win, "abc")
    b.choose(geometry="N1")
    b.choose(cable=BIG)
    real = win.props.finished

    def finished(*answer) -> bool:
        taken = real(*answer)
        said.append(win.props.value("linecode"))
        win.props.set_value("linecode", "two")
        said.extend([win.props.value("linecode"), _tells(b)])
        return taken

    monkeypatch.setattr(win.props, "finished", finished)
    win.props.flush()
    qtbot.waitUntil(lambda: bool(said), timeout=T)
    assert said == [f"N1-{BIG}-ABC", "two", "The LineCode TWO is for 2 conductor(s), and the line has 3"]


def test_a_property_that_is_emptied(qtbot, circuit):
    """It goes out of the script.  With linecode="" OpenDSS did not read the rest of the line."""
    win = circuit(FULL, OWN, "new load.x bus1=g kv=13.8 daily=default kw=100 conn=delta")
    _open(qtbot, win, "own")
    win.props.set_value("linecode", "")
    _apply(qtbot, win)
    assert [_say(win, "Line", "own", p) for p in ("linecode", "length", "units")] == ["", "2", "km"]
    assert _script(win)[-2] == OWN.replace(" linecode=full", "")
    win._select_object("Load", "x")
    _shows(qtbot, win, "Load", "x")
    win.props.set_value("daily", "")
    _apply(qtbot, win)
    assert [_say(win, "Load", "x", p).lower() for p in ("daily", "kv", "kw", "conn")] == ["", "13.8", "100", "delta"]


# --------------------------------------------------------------- the lists
def test_a_new_geometry_from_the_window(qtbot, circuit):
    """The button beside the list: the one made there comes chosen, and what was chosen before still waits."""
    win = circuit(*LINES)
    b = _open(qtbot, win, "abc")
    _pick(b.cable, "336 nex")
    QTest.mouseClick(b.more, mouse.LEFT)
    qtbot.waitUntil(lambda: any(d.isVisible() for d in win.findChildren(LineGeometryDialog)), timeout=T)
    d = win.findChildren(LineGeometryDialog)[0]
    assert win.props.pending and not win.props.status.isVisible()
    d.name.setText("POLE")
    d._named("POLE")
    for r, (x, y) in enumerate((("-1", "9"), ("0", "9"), ("1", "9"))):
        d.grid.columns[2][r], d.grid.columns[3][r] = x, y
    d._typed()
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T) as tx:
        QTest.mouseClick(d.ok, mouse.LEFT)
    assert tx.args[0].ok
    qtbot.waitUntil(lambda: b.geometry.currentText() == "POLE", timeout=T)
    assert b.geometry.names() == ["POLE"] and _tells(b) == f"POLE-{BIG}-ABC"
    _apply(qtbot, win)
    b = _open(qtbot, win, "abc")
    QTest.mouseClick(b.more, mouse.LEFT)                                         # and there it begins with this one
    qtbot.waitUntil(lambda: any(d.isVisible() for d in win.findChildren(LineGeometryDialog)), timeout=T)
    d = next(d for d in win.findChildren(LineGeometryDialog) if d.isVisible())
    assert d.name.text() == "POLE" and "LineCodes made with it: 1" in d.status.text()
    d.reject()


def test_the_file_of_cables(qtbot, circuit, monkeypatch, tmp_path):
    """The circuit's own come first, and then the ones of the file, which can be another one."""
    win = circuit(POLE, "new wiredata.zz rac=0.3 runits=km diam=10 radunits=mm", *LINES)
    b = _open(qtbot, win, "abc")
    assert b.cable.names()[0] == "ZZ" and len(b.cable.names()) == 156 and b.neutral.names()[:2] == ["same cable", "ZZ"]
    (tmp_path / "mine.csv").write_text("name;Rac;Runits;diam;radunits\nmy cable;0,2;km;12;mm\nbad;x;km;1;mm\n")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a: (str(tmp_path / "mine.csv"), ""))
    QTest.mouseClick(b.browse, mouse.LEFT)
    assert b.cable.names() == ["ZZ", "MY_CABLE"] and Path(settings.store().value(FILE)).name == "mine.csv"
    b.choose(geometry="N1")
    b.choose(cable="MY_CABLE")
    _apply(qtbot, win)
    assert _codes(win, "abc") == ["N1-MY_CABLE-ABC"]
    (tmp_path / "mine.csv").write_text("nothing here")
    b = _open(qtbot, win, "abc")
    QTest.mouseClick(b.browse, mouse.LEFT)
    assert win.messages_dock.isVisible() and b.cable.names() == ["ZZ", "MY_CABLE"]          # (it is in the circuit now)


def test_locked_or_busy_it_takes_nothing(qtbot, circuit):
    win = circuit(POLE, *LINES)
    b = _open(qtbot, win, "abc")
    win.props.set_read_only(True, "not now")
    assert not b.geometry.isEnabled()
    b.choose(geometry="N1")
    assert not win.props.pending and b.geometry.currentText() == ""
    win.props.set_read_only(False)
    assert b.geometry.isEnabled()
