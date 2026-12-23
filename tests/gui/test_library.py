"""The Selection tab: something visible always comes of a click there."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMessageBox

from test_navigation import T, window  # noqa: F401


def _double_click(win, text: str) -> None:
    lib, left = win.library, Qt.MouseButton.LeftButton
    item = lib.findItems(text, Qt.MatchFlag.MatchExactly | Qt.MatchFlag.MatchRecursive)[0]
    lib.scrollToItem(item)
    at = lib.visualItemRect(item).center()
    QTest.mouseClick(lib.viewport(), left, pos=at)
    QTest.mouseDClick(lib.viewport(), left, pos=at)


def _boxes(win) -> list[QMessageBox]:
    return [b for b in win.findChildren(QMessageBox) if b.isVisible()]


def _new(qtbot, win, tmp_path) -> None:
    with qtbot.waitSignal(win.ctl.project_loaded, timeout=T):
        win.ctl.new_project(tmp_path / "Master.dss")


@pytest.mark.parametrize("button, dialog", [("New circuit...", "new_dialog"), ("Open...", "open_dialog")])
def test_without_a_circuit_it_says_so(qtbot, window, monkeypatch, button, dialog):  # noqa: F811
    asked = []
    monkeypatch.setattr(window, dialog, lambda: asked.append(dialog))
    _double_click(window, "WireData")
    box, = _boxes(window)
    b, = [b for b in box.buttons() if b.text() == button]
    QTest.mouseClick(b, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: asked == [dialog] and not _boxes(window), timeout=T)


def test_the_title_of_a_group_does_nothing(qtbot, window):  # noqa: F811
    group = window.library.findItems("Curves, data", Qt.MatchFlag.MatchExactly)[0]
    QTest.mouseClick(window.library.viewport(), Qt.MouseButton.LeftButton, pos=window.library.visualItemRect(group).center())
    qtbot.wait(50)
    assert group.isExpanded() and not _boxes(window)                # (it opens, that is all)


@pytest.mark.parametrize("cls", ["WireData", "LoadShape"])
def test_data_is_created_and_shown(qtbot, window, tmp_path, cls):  # noqa: F811
    win = window
    _new(qtbot, win, tmp_path)
    assert not win.props_dock.isVisible()
    for k in (1, 2):
        _double_click(win, cls)
        name = f"{cls}{k}".lower()
        qtbot.waitUntil(lambda: win.selected == (cls, name) and win.props.current == (cls, name), timeout=T)
        assert win.props_dock.isVisible() and win.props.table.rowCount() > 0
        assert win.explorer.tree.currentItem().text(0) == name
        assert name in win.statusBar().currentMessage()
    assert not _boxes(win)
