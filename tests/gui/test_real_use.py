"""What the guide of the README tells, with the mouse and the keyboard only: the first steps with the
example, and a circuit from nothing to the results, and then to the official OpenDSS by itself."""

from __future__ import annotations

import shutil

import numpy as np
import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest

import mouse
from dssdraw.ui.main_window import COLOR_VOLTAGE

from conftest import BETA
from test_connections_gui import _handles
from test_gestures import _choose, _key, _names, _px, _shape, _value
from test_navigation import T, _bus_px, _near, _open, window  # noqa: F401
from test_new_circuit import _dialog, _file, win  # noqa: F401
from test_properties_window import _double_click, _type
from test_symbols import _change, _sym_px

NONE = Qt.KeyboardModifier.NoModifier


def _bus_of(win, element, terminal=0) -> str:
    m = win.project.model
    return m.bus_names[m.elem_buses[m.elem_index[element.lower()]][terminal]]


def _middle(win, line) -> QPoint:
    a, b = (_bus_px(win, _bus_of(win, line, k)) for k in (0, 1))
    return (a + b) / 2


def _open_window(qtbot, win, cls, name):
    _double_click(win.canvas, _middle(win, f"Line.{name}") if cls == "Line" else _sym_px(win, f"{cls}.{name}"))
    qtbot.waitUntil(lambda: win.props.current == (cls, name) and win.props_dock.isVisible(), timeout=T)


def test_the_first_steps_with_the_example(qtbot, window, tmp_path):  # noqa: F811
    win, props = window, window.props
    shutil.copytree(BETA / "examples" / "ieee13", tmp_path / "ieee13")
    _open(qtbot, win, tmp_path / "ieee13" / "IEEE13Nodeckt.dss")
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        _key(win, Qt.Key.Key_F2, NONE)
    assert win.color_mode.currentIndex() == COLOR_VOLTAGE and win.ctl.results["converged"]
    before = np.nanmin(win.vmin)

    _open_window(qtbot, win, "Load", "671")
    assert props.value("kW") == "1155"
    _type(win, "kW", "1500")
    _change(qtbot, win, lambda: QTest.mouseClick(props.ok_button, mouse.LEFT))
    with qtbot.waitSignal(win.ctl.solved, timeout=T):                      # F5 solves it again, and opens the tables
        _key(win, Qt.Key.Key_F5, NONE)
    qtbot.waitUntil(win.results_dock.isVisible, timeout=T)
    assert np.nanmin(win.vmin) != pytest.approx(before, abs=1e-4)
    from test_element_values import _shown, _tab, _titles, _turn               # (that one imports this one)

    e = _tab(win)
    qtbot.waitUntil(lambda: e.values is not None, timeout=T)
    mouse.click(win.canvas, _middle(win, "Line.670671"))
    _turn(e.quantity, "Current (A)")
    assert _shown(e)[:3] == ("(all classes)", "Line.670671", "Current (A)") and _titles(e)[:3] == ["IA", "IB", "IC"]

    _change(qtbot, win, lambda: _key(win, Qt.Key.Key_Z, at=win.results))
    assert _value(win, "Load", "671", "kW") == "1155"


def test_from_nothing_to_the_official_opendss(qtbot, win, tmp_path, monkeypatch, engines):  # noqa: F811
    view, props = win.canvas, win.props
    win.resize(1100, 760)
    qtbot.waitUntil(lambda: view.width() > 700, timeout=T)

    # File > New
    _key(win, Qt.Key.Key_N)
    d = _dialog(qtbot, win)
    d.bases.setFocus()
    d.bases.selectAll()
    QTest.keyClicks(d.bases, "13,8 0,38")
    _file(monkeypatch, tmp_path / "feeder.dss")
    with qtbot.waitSignal(win.ctl.project_loaded, timeout=T):
        QTest.keyClick(d.bases, Qt.Key.Key_Return)
    qtbot.wait(100)

    # a transformer from the menu of the right button, turned to hang below the source
    source = _bus_px(win, "sourcebus")
    _choose(win, "Transformer", source + QPoint(90, 60))
    _key(win, Qt.Key.Key_R)
    first, second = (_px(win, *p) for p in _shape(win).ends)
    assert first.x() == second.x() and first.y() < second.y()
    there = source + QPoint(4, (second.y() - first.y()) // 2 + 5)                 # (the pointer holds it by the middle)
    mouse.move(view, there)
    assert _shape(win).note == "sourcebus - new bus"
    _change(qtbot, win, lambda: mouse.click(view, there))
    low = _bus_of(win, "Transformer.transformer1", 1)
    assert _bus_of(win, "Transformer.transformer1") == "sourcebus" and _bus_px(win, low).y() > source.y()

    # its low voltage; the first winding took the voltage of its bus
    _open_window(qtbot, win, "Transformer", "transformer1")
    assert props.value("kV", 1) == "13.8"
    _type(win, "kV", "0,38", winding=2)
    _change(qtbot, win, lambda: QTest.mouseClick(props.ok_button, mouse.LEFT))

    # a line with its letter: click, click, right click, Esc
    here = _bus_px(win, low)
    _key(win, Qt.Key.Key_L, NONE)
    mouse.click(view, here)
    _change(qtbot, win, lambda: mouse.click(view, here + QPoint(120, 0)))
    mouse.click(view, here + QPoint(160, 40), mouse.RIGHT)
    _key(win, Qt.Key.Key_Escape, NONE)
    qtbot.waitUntil(lambda: not win.tool.pending and not win.ctl.edits_running, timeout=T)
    end = _bus_of(win, "Line.line1", 1)
    assert view.mode == "select" and _bus_of(win, "Line.line1") == low and _near(_bus_px(win, end), here + QPoint(120, 0), 8)
    _open_window(qtbot, win, "Line", "line1")
    for prop, value in (("length", "0,05"), ("units", "km"), ("r1", "0.32"), ("x1", "0.1")):
        _type(win, prop, value)
    _change(qtbot, win, lambda: QTest.mouseClick(props.ok_button, mouse.LEFT))

    # a load near the end of the line: it is connected to it, with its voltage
    _choose(win, "Load", _bus_px(win, end) + QPoint(60, 80))
    _change(qtbot, win, lambda: mouse.click(view, _bus_px(win, end) + QPoint(5, 5)))
    assert _bus_of(win, "Load.load1") == end and _value(win, "Load", "load1", "kV") == "0.38"
    _open_window(qtbot, win, "Load", "load1")
    _type(win, "kW", "40")
    _change(qtbot, win, lambda: QTest.mouseClick(props.ok_button, mouse.LEFT))

    # the line and the load again: a rectangle, Ctrl+D, and the new line goes to the transformer
    a, b = _bus_px(win, low), _sym_px(win, "Load.load1")
    mouse.drag(view, a + QPoint(20, -25), b + QPoint(35, 35))
    assert _names(win) == ({end}, {"load.load1"})
    mouse.click(view, _middle(win, "Line.line1"), mods=Qt.KeyboardModifier.ShiftModifier)
    assert _names(win)[1] == {"load.load1", "line.line1"}
    _change(qtbot, win, lambda: _key(win, Qt.Key.Key_D))
    copies = _names(win)[1]
    line, load = (next(n for n in copies if n.startswith(c)) for c in ("line.", "load."))
    far = _bus_of(win, load)
    assert far not in (low, end) and _bus_of(win, line, 1) == far
    if _bus_of(win, line) != low:
        mouse.click(view, _middle(win, line))
        _change(qtbot, win, lambda: mouse.drag(view, _handles(win)[_bus_of(win, line)], _bus_px(win, low)))
    assert _bus_of(win, line) == low

    # another name for a bus
    _double_click(view, _bus_px(win, low))
    qtbot.waitUntil(lambda: props.node.name.hasFocus(), timeout=T)
    QTest.keyClicks(props.node.name, "Board")
    _change(qtbot, win, lambda: QTest.keyClick(props.node.name, Qt.Key.Key_Return))
    assert {_bus_of(win, line), _bus_of(win, "Line.line1"), _bus_of(win, "Transformer.transformer1", 1)} == {"board"}

    # F2, F5, Ctrl+S
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        _key(win, Qt.Key.Key_F2, NONE)
    assert not win.notice.isVisible() and 0.9 < np.nanmin(win.vmin) <= np.nanmax(win.vmax) < 1.1
    _key(win, Qt.Key.Key_F5, NONE)
    qtbot.waitUntil(lambda: win.results_dock.isVisible() and "elements" in win.ctl.results, timeout=T)
    ours = win.ctl.results
    _key(win, Qt.Key.Key_S, at=win.results_dock)
    win.ctl.wait_for_edits()
    qtbot.waitUntil(lambda: not win.dirty, timeout=T)

    # the file alone, in OpenDSS (F2 solved it once more from there: the last digits are not the same)
    e = engines()
    assert e.call("compile_native", str(tmp_path / "feeder.dss"))[0] == 0
    theirs = e.call("solution_results", ("Line.", "Transformer."))
    assert [n.lower() for n in theirs["node_names"]] == [n.lower() for n in ours["node_names"]]
    np.testing.assert_allclose(theirs["node_vpu"], ours["node_vpu"], rtol=1e-6)
    power = dict(zip((n.lower() for n in theirs["pd_names"]), theirs["pd_p1"]))
    assert power["transformer.transformer1"] == pytest.approx(80, rel=0.1) and power[line] == pytest.approx(40, rel=0.1)
