"""The gestures of ATPDraw on the drawing, with the real mouse and keyboard: each one of the table in
Help > Keys and mouse, each with Undo and Redo."""

from __future__ import annotations

import numpy as np
import pytest
from PyQt6.QtCore import QKeyCombination, QPoint, QPointF, Qt
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox

import mouse
from test_navigation import T, _bus_px, _near, _open, window  # noqa: F401
from test_symbols import _change, _elem, _sym_px

SHIFT, CTRL = Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.ControlModifier
EMPTY = QPoint(25, 25)


def _key(win, key, mods=CTRL, at=None):
    """A key, on the drawing or on another widget.  Qt gives shortcuts only to the window in front; if
    another program holds the front, trigger the action the key is bound to."""
    at = at or win.canvas
    at.window().activateWindow()
    at.setFocus()
    if QTest.qWaitForWindowActive(at.window(), 1000):
        QApplication.processEvents()                                      # (Windows may know it before Qt)
        QTest.keyClick(at, key, mods)
        return
    action, = [a for a in win.findChildren(QAction) if QKeySequence(QKeyCombination(mods, key)) in a.shortcuts()]
    action.trigger()


def _choose(win, name, at=EMPTY):
    """The right button on an empty place, and an entry of the menu it opens."""
    mouse.click(win.canvas, at, mouse.RIGHT)
    assert win.menu is win.select_menu and win.select_menu.isVisible()
    action, = [a for sub in win.select_menu.actions() if sub.menu() for a in sub.menu().actions() if a.text() == name]
    win.select_menu.close()
    action.trigger()


def _settle(qtbot, win):
    qtbot.waitUntil(lambda: not win.tool.pending and not win.ctl.edits_running, timeout=T)


def _shape(win):
    return win.scene.ghost.shapes[0]


def _value(win, cls, name, prop) -> str:
    s = win.ctl.session
    return win.ctl.session_exec.submit(s.property_value, cls, name, prop).result(30)


def _names(win) -> tuple[set[str], set[str]]:
    m = win.project.model
    return {m.bus_names[j].lower() for j in win.canvas.selected_buses}, {m.elem_names[e].lower() for e in win.canvas.selected_elems}


def _px(win, x, y) -> QPoint:
    return win.canvas.mapFromScene(QPointF(x, y))


# ------------------------------------------------------------------- placing
def test_a_component_goes_with_the_mouse(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    loads, step = len(win.project.objects["Load"]), view.grid_step() / view.pixel()
    at = _bus_px(win, "652") + QPoint(110, 20)
    _choose(win, "Load", at)
    # whole and in its frame, where the menu was opened, before the mouse moves
    s = _shape(win)
    assert s.solid and s.frame and s.note == "new bus" and view.mode == "place" and win.placing == "Load"
    assert _near(_px(win, *s.ends[0]), at, step / 2 + 1) and not win.draw_actions["Load"].isChecked()
    mouse.move(view, at + QPoint(30, 40))
    (x, y), (_k, sx, sy, r, _a) = _shape(win).ends[0], _shape(win).symbol
    assert _near(_px(win, x, y), at + QPoint(30, 40), step / 2 + 1)
    assert sx == pytest.approx(x) and sy - y == pytest.approx(3 * view.grid_step())         # it hangs down
    # the pointer may leave the drawing: the component waits there
    from PyQt6.QtCore import QEvent
    view.leaveEvent(QEvent(QEvent.Type.Leave))
    assert _shape(win).ends == [(x, y)]
    # Ctrl+R, Ctrl+L, Ctrl+F and Shift + right click turn it
    ways = []
    for turn in (lambda: _key(win, Qt.Key.Key_R), lambda: _key(win, Qt.Key.Key_R), lambda: _key(win, Qt.Key.Key_L),
                 lambda: _key(win, Qt.Key.Key_F), lambda: mouse.click(view, _px(win, x, y), mouse.RIGHT, SHIFT)):
        turn()
        _k, sx, sy, *_ = _shape(win).symbol
        ways.append((round((sx - _shape(win).ends[0][0]) / view.grid_step()), round((sy - _shape(win).ends[0][1]) / view.grid_step())))
    assert ways == [(-3, 0), (0, -3), (-3, 0), (3, 0), (0, 3)]
    # a click puts it there; the tool has done its work and the new load is selected
    here = _shape(win).ends[0]
    _change(qtbot, win, lambda: mouse.click(view, _px(win, *here)))
    assert view.mode == "select" and win.placing is None and win.selected == ("Load", "load1")
    assert len(win.project.objects["Load"]) == loads + 1 and not win.scene.ghost.shapes
    bus = win.project.model.bus_names[win.project.model.elem_ends[_elem(win, "Load.load1"), 0]].lower()
    assert win.project.layout[bus] == pytest.approx((here[0], -here[1])) and "load.load1" in win.project.layout
    _change(qtbot, win, win.ctl.undo)
    assert len(win.project.objects["Load"]) == loads and bus not in win.project.model.bus_index
    _change(qtbot, win, win.ctl.redo)
    assert _near(_bus_px(win, bus), _px(win, *here))


def test_a_terminal_near_a_bus_is_connected(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    step = view.grid_step() / view.pixel()
    _choose(win, "Generator")
    mouse.move(view, _bus_px(win, "680") + QPoint(7, -6))
    assert _shape(win).note == "680" and win.scene.ghost.shapes[1].ring is not None and not _shape(win).dots
    _change(qtbot, win, lambda: mouse.click(view, _bus_px(win, "680") + QPoint(7, -6)))
    assert _value(win, "Generator", "generator1", "bus1").partition(".")[0] == "680"
    # a line: its second terminal is eight steps to the right, in line with the bus that caught the first
    _choose(win, "Line")
    x, y = win.scene.px[win.project.model.bus_index["680"]], win.scene.py[win.project.model.bus_index["680"]]
    near = _bus_px(win, "680") + QPoint(int(4 * step) + 5, 5)
    mouse.move(view, near)
    (x1, y1, x2, y2), = _shape(win).wires
    assert (x1, y1) == (x, y) and (x2, y2) == pytest.approx((x + 8 * view.grid_step(), y)) and _shape(win).note == "680 - new bus"
    _change(qtbot, win, lambda: mouse.click(view, near))
    assert _value(win, "Line", "line1", "bus1").partition(".")[0] == "680" and win.selected == ("Line", "line1")
    # Enter puts it where it is; Esc gives up; without Shift the tool leaves
    n = len(win.project.objects["Transformer"])
    _choose(win, "Transformer", _bus_px(win, "652") + QPoint(150, 40))
    _change(qtbot, win, lambda: QTest.keyClick(view, Qt.Key.Key_Return))
    assert len(win.project.objects["Transformer"]) == n + 1 and view.mode == "select"
    _choose(win, "Transformer")
    QTest.keyClick(view, Qt.Key.Key_Escape)
    assert view.mode == "select" and not win.scene.ghost.shapes and win.ctl.edits_running == 0


def test_shift_places_another_one_and_the_right_button_has_a_menu(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    _choose(win, "Capacitor")
    for bus in ("680", "652"):
        mouse.click(view, _bus_px(win, bus), mods=SHIFT)
        assert view.mode == "place" and win.placing == "Capacitor"
    _settle(qtbot, win)
    assert _value(win, "Capacitor", "capacitor2", "bus1").partition(".")[0] == "652"
    mouse.click(view, _bus_px(win, "634"), mouse.RIGHT)
    assert [a.text().partition("\t")[0].replace("&", "") for a in win.menu.actions() if not a.isSeparator()] == [
        "Rotate R", "Rotate L", "Flip", "Cancel"]
    before = _shape(win).symbol
    win.menu.actions()[0].trigger()
    assert _shape(win).symbol != before
    win.menu.actions()[-1].trigger()
    win.menu.close()
    assert view.mode == "select" and win.placing is None
    # the second click of a quick pair on the last place opens nothing
    _choose(win, "Load")
    p = _bus_px(win, "652") + QPoint(120, 60)
    mouse.click(view, p)
    from PyQt6.QtCore import QEvent
    mouse._send(view, QEvent.Type.MouseButtonDblClick, p, mouse.LEFT, mouse.LEFT)
    mouse.release(view, p)
    assert view.mode == "select" and not win.props_dock.isVisible()
    _settle(qtbot, win)


def test_controls_and_meters_go_on_an_element(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    _choose(win, "RegControl")
    assert view.mode == "attach" and _shape(win).frame and _shape(win).note == "click an element"
    line = _bus_px(win, "632") * 0.35 + _bus_px(win, "645") * 0.65
    mouse.move(view, line)
    assert "goes on one of these" in _shape(win).note
    mouse.click(view, line)
    assert view.mode == "attach" and win.ctl.edits_running == 0                     # refused before it is tried
    p = _sym_px(win, "Transformer.XFM1")
    mouse.move(view, p)
    assert _shape(win).note.lower() == "on transformer.xfm1"
    _change(qtbot, win, lambda: mouse.click(view, p))
    assert _value(win, "RegControl", "regcontrol1", "transformer").lower() == "xfm1" and view.mode == "select"
    m = win.project.model
    assert m.elem_names[m.elem_target[_elem(win, "RegControl.regcontrol1")]].lower() == "transformer.xfm1"
    _choose(win, "Monitor")
    _change(qtbot, win, lambda: mouse.click(view, line))
    assert _value(win, "Monitor", "monitor1", "element").lower() == "line.632645"
    _choose(win, "GICsource")                                                       # it has the name of its line
    _change(qtbot, win, lambda: mouse.click(view, line))
    assert win.project.objects["GICsource"] == ["632645"]


def test_a_switch_is_a_line_that_opens(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    _choose(win, "Switch", _bus_px(win, "652") + QPoint(150, 60))
    assert len(_shape(win).wires) == 1 and _shape(win).symbol is not None
    _change(qtbot, win, lambda: mouse.click(view, _bus_px(win, "652") + QPoint(150, 60)))
    assert win.selected == ("Line", "switch1") and _value(win, "Line", "switch1", "switch").lower() in ("true", "yes")
    assert win.project.model.elem_switch[_elem(win, "Line.switch1")]


def test_the_side_bar_takes_a_component_to_the_drawing(qtbot, window, case_copy):  # noqa: F811
    win = window
    _open(qtbot, win, case_copy("ieee13"))
    win.side.setCurrentIndex(0)
    item, = win.library.findItems("Load", Qt.MatchFlag.MatchExactly | Qt.MatchFlag.MatchRecursive)
    win.library.scrollToItem(item)
    QTest.mouseClick(win.library.viewport(), Qt.MouseButton.LeftButton, pos=win.library.visualItemRect(item).center())
    middle = win.canvas.viewport().rect().center()
    assert win.canvas.mode == "place" and win.canvas.hasFocus()
    assert _near(_px(win, *_shape(win).ends[0]), middle, 0.5 * win.canvas.grid_step() / win.canvas.pixel() + 15)
    win.place_name.setText("mine")
    win.place_bus.setText("here")
    _change(qtbot, win, lambda: mouse.click(win.canvas, EMPTY + QPoint(20, 20)))
    assert win.selected == ("Load", "mine") and "here" in win.project.model.bus_index


# ------------------------------------------------------------------- selecting
def test_shift_adds_and_takes(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    mouse.click(view, _sym_px(win, "Load.671"))
    assert win.selected == ("Load", "671")
    mouse.click(view, _bus_px(win, "680"), mods=SHIFT)
    mouse.click(view, _sym_px(win, "Load.692"), mods=SHIFT)
    assert _names(win) == ({"680"}, {"load.671", "load.692"}) and win.selected is None
    assert win.act_copy.isEnabled() and not win.act_connection.isEnabled()
    mouse.click(view, EMPTY, mods=SHIFT)                                            # a miss loses nothing
    assert len(view.selected_elems) == 2
    mouse.click(view, _sym_px(win, "Load.692"), mods=SHIFT)
    mouse.click(view, _bus_px(win, "680"), mods=SHIFT)
    assert _names(win) == (set(), {"load.671"}) and win.selected == ("Load", "671")
    # a rectangle with Shift adds what is inside it
    c = _bus_px(win, "675")
    mouse.drag(view, c + QPoint(-110, -60), c + QPoint(110, 110), mods=SHIFT)
    buses, elems = _names(win)
    assert buses == {"675"} and {"load.671", "load.675a", "load.675b", "load.675c", "capacitor.cap1"} <= elems
    # Ctrl+A, and an empty place clears
    _key(win, Qt.Key.Key_A)
    assert len(view.selected_buses) == win.project.model.n_buses and "line.650632" in _names(win)[1]
    mouse.click(view, EMPTY)
    assert _names(win) == (set(), set()) and not win.act_copy.isEnabled()
    # a symbol and its own bus are still that element for the properties
    mouse.click(view, _sym_px(win, "Load.671"))
    mouse.click(view, _bus_px(win, "671"), mods=SHIFT)
    assert win.selected == ("Load", "671") and _names(win) == ({"671"}, {"load.671"})
    # what is selected stays selected after an edit
    mouse.click(view, _sym_px(win, "Load.692"), mods=SHIFT)
    kept = _names(win)
    _change(qtbot, win, lambda: win.ctl.console("New Load.extra bus1=680 kV=4.16 kW=10", lambda *_: None))
    assert _names(win) == kept and len(win.scene.sel.elems) == 2


def test_polygon(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    c = _bus_px(win, "675")
    corners = [c + QPoint(-20, -45), c + QPoint(140, -50), c + QPoint(120, 130), c + QPoint(-60, 110)]
    m = win.project.model
    want = {m.elem_names[e].lower() for e in range(len(m.elem_names)) if "675" in m.elem_names[e] and "692" not in m.elem_names[e]}

    def start():
        mouse.press(view, corners[0])
        mouse.release(view, corners[0])
        from PyQt6.QtCore import QEvent
        mouse._send(view, QEvent.Type.MouseButtonDblClick, corners[0], mouse.LEFT, mouse.LEFT)
        mouse.release(view, corners[0])
        assert view.mode == "inside" and len(view._corners) == 1
        mouse.move(view, corners[1])
        assert len(_shape(win).wires) == 2                                          # to the pointer and back
        for p in corners[1:]:
            mouse.click(view, p)

    start()
    mouse.click(view, corners[-1], mouse.RIGHT)
    assert view.mode == "select" and not win.scene.ghost.shapes and win.menu is None
    buses, elems = _names(win)
    assert buses == {"675"} and want <= elems and "load.671" not in elems
    start()
    QTest.keyClick(view, Qt.Key.Key_Return)
    assert _names(win) == (buses, elems)
    start()
    QTest.keyClick(view, Qt.Key.Key_Escape)
    assert view.mode == "select" and not win.scene.ghost.shapes
    # from the menu, closed with two quick clicks on the last corner
    win.act_select_none.trigger()
    assert _names(win) == (set(), set())
    win.act_select_inside.trigger()
    for p in corners:
        mouse.click(view, p)
    from PyQt6.QtCore import QEvent
    mouse._send(view, QEvent.Type.MouseButtonDblClick, corners[-1], mouse.LEFT, mouse.LEFT)
    mouse.release(view, corners[-1])
    assert view.mode == "select" and _names(win) == (buses, elems)


def test_the_menu_of_a_group(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    mouse.click(view, _sym_px(win, "Load.671"))
    mouse.click(view, _sym_px(win, "Load.692"), mods=SHIFT)
    mouse.click(view, _sym_px(win, "Load.692"), mouse.RIGHT)                       # on a member: the group stays
    assert len(view.selected_elems) == 2
    texts = [a.text().replace("&", "") for a in win.menu.actions() if not a.isSeparator()]
    assert texts == ["Open", "Enabled", "Cut", "Copy", "Delete", "Duplicate", "Rotate R", "Rotate L", "Flip", "Align"]
    enabled = win.menu.actions()[1]
    assert enabled.isChecked()
    _change(qtbot, win, enabled.trigger)
    win.menu.close()
    assert not win.project.model.elem_enabled[[_elem(win, "Load.671"), _elem(win, "Load.692")]].any()
    assert len(view.selected_elems) == 2 and not win.editing.is_enabled()
    _change(qtbot, win, win.ctl.undo)                                               # one step for both
    assert win.project.model.elem_enabled.all() and win.editing.is_enabled()
    mouse.click(view, _sym_px(win, "Load.634a"), mouse.RIGHT)                       # on another one: only it
    assert _names(win) == (set(), {"load.634a"}) and win.selected == ("Load", "634a")
    win.menu.close()


# ------------------------------------------------------------------- turning
def test_turning_one_element(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    master = case_copy("ieee13")
    _open(qtbot, win, master)
    bus, at = _bus_px(win, "671"), _sym_px(win, "Load.671")
    d, seen = at - bus, []
    mouse.click(view, at)
    for _ in range(4):
        _change(qtbot, win, lambda: _key(win, Qt.Key.Key_R))
        seen.append(_sym_px(win, "Load.671") - bus)
    assert all(_near(a, b, 2) for a, b in zip(seen, (QPoint(-d.y(), d.x()), QPoint(-d.x(), -d.y()), QPoint(d.y(), -d.x()), d)))
    _change(qtbot, win, win.ctl.undo)
    assert _near(_sym_px(win, "Load.671") - bus, seen[2], 2)
    _change(qtbot, win, win.ctl.redo)
    _change(qtbot, win, lambda: mouse.click(view, _sym_px(win, "Load.671"), mouse.RIGHT, SHIFT))
    assert _near(_sym_px(win, "Load.671") - bus, seen[0], 2) and win.menu is None

    # a transformer turns where it is, and the file keeps its angle
    e, place = _elem(win, "Transformer.XFM1"), _sym_px(win, "Transformer.XFM1")
    was = win.scene.net.sym_angle[e]
    _change(qtbot, win, lambda: mouse.click(view, place, mouse.RIGHT, SHIFT))
    assert win.selected[1].lower() == "xfm1" and _near(_sym_px(win, "Transformer.XFM1"), place)
    turned = win.scene.net.sym_angle[e]
    assert np.cos(turned - was) == pytest.approx(0, abs=1e-6) and len(win.project.layout["transformer.xfm1"]) == 3
    j = win.project.model.bus_index["634"]
    p = _bus_px(win, "634")
    _change(qtbot, win, lambda: mouse.drag(view, p, p + QPoint(30, 40)))
    assert win.scene.net.sym_angle[e] == pytest.approx(turned) and win.scene.px[j] != p.x()
    win.ctl.save().result(60)
    _open(qtbot, win, master)
    assert win.scene.net.sym_angle[_elem(win, "Transformer.XFM1")] == pytest.approx(turned)
    # a line goes from bus to bus: it says what to do
    mouse.click(view, _bus_px(win, "632") * 0.35 + _bus_px(win, "645") * 0.65)
    win.act_flip.trigger()
    assert "select its buses too" in win.statusBar().currentMessage() and win.ctl.edits_running == 0


def test_turning_a_group(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    _key(win, Qt.Key.Key_A)
    m, sc = win.project.model, win.scene
    was = sc.px.copy(), sc.py.copy(), sc.sym.x.copy(), sc.sym.y.copy()
    volts = lambda: (sc.px - sc.px.mean(), sc.py - sc.py.mean())                    # noqa: E731
    before = volts()
    _change(qtbot, win, lambda: _key(win, Qt.Key.Key_R))
    after = volts()
    assert after[0] == pytest.approx(-before[1]) and after[1] == pytest.approx(before[0])
    assert len(view.selected_buses) == m.n_buses                                    # and it is still selected
    for _ in range(3):
        _change(qtbot, win, lambda: _key(win, Qt.Key.Key_R))
    now = sc.px, sc.py, sc.sym.x, sc.sym.y
    for a, b in zip(now, was):
        ok = ~np.isnan(b)
        assert a[ok] == pytest.approx(b[ok], abs=1e-3 * sc.unit)
    _change(qtbot, win, lambda: _key(win, Qt.Key.Key_F))
    assert volts()[0] == pytest.approx(-before[0]) and volts()[1] == pytest.approx(before[1])
    _change(qtbot, win, win.ctl.undo)
    assert volts()[0] == pytest.approx(before[0])


# ----------------------------------------------------------------- clipboard
def _group(win, c="675"):
    """What hangs from a bus, and the bus."""
    view, p = win.canvas, _bus_px(win, c)
    mouse.drag(view, p + QPoint(-40, -60), p + QPoint(110, 110))
    return _names(win)


def test_copy_paste_duplicate_and_cut_a_group(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    buses, elems = _group(win)
    assert buses == {"675"} and len(elems) >= 4
    objects = {k: list(v) for k, v in win.project.objects.items()}
    at = {n: _sym_px(win, n) for n in elems}
    step = 3 * view.grid_step() / view.pixel()
    _key(win, Qt.Key.Key_C)
    _change(qtbot, win, lambda: _key(win, Qt.Key.Key_V))
    copies = {n + "_c" for n in elems}
    assert _names(win) == ({"675_c"}, copies)                                       # the copies are selected now
    assert all(_near(_sym_px(win, n + "_c"), p + QPoint(round(step), round(step)), 2) for n, p in at.items())
    assert _value(win, "Load", "675a_c", "kW") == _value(win, "Load", "675a", "kW")
    # they can be dragged at once
    p = _bus_px(win, "675_c")
    _change(qtbot, win, lambda: mouse.drag(view, p, p + QPoint(30, 60)))
    assert _near(_sym_px(win, "Load.675a_c"), at["load.675a"] + QPoint(round(step), round(step)) + QPoint(30, 60), 3)
    _change(qtbot, win, win.ctl.undo)
    _change(qtbot, win, lambda: _key(win, Qt.Key.Key_V))                            # again: a step further
    assert _names(win)[0] == {"675_c1"} and _near(_bus_px(win, "675_c1"), _bus_px(win, "675") + QPoint(round(2 * step), round(2 * step)), 2)
    for _ in range(2):
        _change(qtbot, win, win.ctl.undo)                                           # one step of Undo each
    assert win.project.objects == objects
    # Ctrl+D is both in one
    _group(win)
    _change(qtbot, win, lambda: _key(win, Qt.Key.Key_D))
    assert _names(win) == ({"675_c"}, copies)
    _change(qtbot, win, win.ctl.undo)
    # cut, and back at the same place with the same names
    _group(win)
    _change(qtbot, win, lambda: _key(win, Qt.Key.Key_X))
    assert not elems & {n.lower() for n in win.project.model.elem_names} and _names(win)[1] == set()
    _change(qtbot, win, lambda: _key(win, Qt.Key.Key_V))                            # (the bus is still there: a line ends at it)
    assert _names(win) == (buses, elems) and all(_near(_sym_px(win, n), p) for n, p in at.items())
    assert win.project.model.n_buses == 16
    _change(qtbot, win, lambda: _key(win, Qt.Key.Key_V))                            # the next one is a copy
    assert _names(win) == ({"675_c"}, copies)
    s = win.ctl.session
    assert win.ctl.session_exec.submit(s.check_consistency).result(60) == []


def test_a_control_needs_its_element(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    view.select_group([], [_elem(win, "Load.671"), _elem(win, "RegControl.reg1")])
    _change(qtbot, win, win.act_duplicate.trigger)
    assert _names(win) == ({"671_c"}, {"load.671_c"})
    assert "regcontrol.reg1" in win.messages.toPlainText().lower() and "not copied" in win.messages.toPlainText()
    _change(qtbot, win, win.ctl.undo)
    view.select_group([], [_elem(win, "Transformer.reg1"), _elem(win, "RegControl.reg1")])
    _change(qtbot, win, win.act_duplicate.trigger)
    assert _names(win)[1] == {"transformer.reg1_c", "regcontrol.reg1_c"}
    assert _value(win, "RegControl", "reg1_c", "transformer").lower() == "reg1_c"
    # data of the tree has no place in the drawing, but it can be copied as well
    win._select_object("LineCode", "mtx601")
    _change(qtbot, win, win.act_duplicate.trigger)
    assert win.selected == ("LineCode", "mtx601_c") and _value(win, "LineCode", "mtx601_c", "nphases") == "3"


def test_delete_a_group(qtbot, window, case_copy, monkeypatch):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    asked = []

    def question(_w, _title, text, *_a, **_k):
        asked.append(text)
        return answer

    monkeypatch.setattr(QMessageBox, "question", question)
    n = len(win.project.model.elem_names)
    _, elems = _group(win)
    _change(qtbot, win, lambda: _key(win, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier))
    assert not asked and len(win.project.model.elem_names) == n - len(elems) and _names(win)[1] == set()
    _change(qtbot, win, win.ctl.undo)
    assert len(win.project.model.elem_names) == n
    # everything: the regulators take their controls along; the source of the circuit stays
    view.select_group([], [_elem(win, f"Transformer.reg{k}") for k in (1, 2, 3)] + [_elem(win, "Vsource.source")])
    answer = QMessageBox.StandardButton.No
    win.act_delete.trigger()
    qtbot.waitUntil(lambda: len(asked) == 1 and not win.ctl.edits_running, timeout=T)
    assert "regcontrol.reg1" in asked[0] and len(win.project.model.elem_names) == n
    answer = QMessageBox.StandardButton.Yes
    _change(qtbot, win, win.act_delete.trigger)
    assert len(win.project.model.elem_names) == n - 6 and "vsource.source" in win.project.model.elem_index
    _change(qtbot, win, win.ctl.undo)
    assert len(win.project.model.elem_names) == n


# ------------------------------------------------------------- lock, Esc
def test_a_locked_drawing_does_not_move(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    n, layout = len(win.project.model.elem_names), dict(win.project.layout)
    mouse.click(view, _sym_px(win, "Load.671"))
    win.act_copy.trigger()
    win.act_lock.trigger()
    assert view.locked and win.act_lock.isChecked()
    off = "cut paste duplicate delete rotate_r rotate_l flip align_h align_v".split()
    assert not any(getattr(win, f"act_{a}").isEnabled() for a in off) and not win.draw_actions["Line"].isEnabled()
    p = _sym_px(win, "Load.671")
    mouse.drag(view, p, p + QPoint(60, 40))                                          # a rectangle, nothing else
    assert _near(_sym_px(win, "Load.671"), p) and win.project.layout == layout
    for key, mods in ((Qt.Key.Key_X, CTRL), (Qt.Key.Key_V, CTRL), (Qt.Key.Key_R, CTRL),
                      (Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier), (Qt.Key.Key_L, Qt.KeyboardModifier.NoModifier)):
        QTest.keyClick(view, key, mods)
    mouse.click(view, p, mouse.RIGHT, SHIFT)
    _choose(win, "Load")
    assert "locked" in win.statusBar().currentMessage()
    assert win.ctl.edits_running == 0 and len(win.project.model.elem_names) == n and view.mode == "select"
    # it can still be selected, opened and given values
    mouse.click(view, _sym_px(win, "Load.692"))
    assert win.selected == ("Load", "692") and win.act_connection.isEnabled() and win.act_copy.isEnabled()
    win._select_object("Line", "684611")
    assert not win.scene.handles.isVisible() or view._handle_at(_bus_px(win, "611")) is None
    win.act_lock.trigger()
    assert not view.locked and win.act_delete.isEnabled() and win.draw_actions["Line"].isEnabled()
    _open(qtbot, win, win.project.master)
    assert not view.locked


def test_esc_gives_up_a_drag(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    before = win.scene.px.copy(), win.scene.sym.x.copy()
    p = _bus_px(win, "671")
    mouse.press(view, p)
    mouse.move(view, p + QPoint(50, 30), mouse.LEFT)
    assert not _near(_bus_px(win, "671"), p, 20)
    QTest.keyClick(view, Qt.Key.Key_Escape)
    mouse.move(view, p + QPoint(80, 60), mouse.LEFT)
    mouse.release(view, p + QPoint(80, 60))
    assert np.array_equal(win.scene.px, before[0]) and np.array_equal(win.scene.sym.x, before[1], equal_nan=True)
    assert win.ctl.edits_running == 0 and not win.project.layout and view.mode == "select"
