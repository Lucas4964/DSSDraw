"""What the README tells about the results of an element: the 24 hours of the example, with the mouse and the keyboard."""

from __future__ import annotations

import shutil

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest

import mouse
from conftest import BETA
from test_element_values import _cells, _shown, _tab, _titles, _turn
from test_gestures import _key
from test_navigation import T, _open, window  # noqa: F401
from test_properties_window import _type
from test_real_use import NONE, _open_window
from test_symbols import _change


def test_a_day_of_the_example(qtbot, window, tmp_path):  # noqa: F811
    """With the curve that every circuit has, "default", in a load."""
    win, page = window, window.side.simulation
    shutil.copytree(BETA / "examples" / "ieee13", tmp_path / "ieee13")
    _open(qtbot, win, tmp_path / "ieee13" / "IEEE13Nodeckt.dss")
    _open_window(qtbot, win, "Load", "671")
    _type(win, "daily", "default")
    _change(qtbot, win, lambda: QTest.mouseClick(win.props.ok_button, mouse.LEFT))
    win.side.setCurrentWidget(page)
    _turn(page.mode, "Daily")
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        _key(win, Qt.Key.Key_F2, NONE)
    _key(win, Qt.Key.Key_F5, NONE)
    qtbot.waitUntil(win.results_dock.isVisible, timeout=T)
    e = _tab(win)
    assert _shown(e)[:2] == ("(all classes)", "Load.671")                      # (it is still selected on the drawing)
    _turn(e.quantity, "Active Power (kW)")
    qtbot.waitUntil(lambda: len(_cells(e)) == 24, timeout=T)
    rows = _cells(e)
    assert _titles(e) == ["Hour", "PA", "PB", "PC", "P total"] and rows[16][4] == "1155.0" and rows[3][4] == "673.7"
    QTest.mouseClick(e.graph, mouse.LEFT)
    assert e.curves.isVisible() and max(e.curves.ax.lines[3].get_ydata()) == pytest.approx(1155, abs=0.05)
