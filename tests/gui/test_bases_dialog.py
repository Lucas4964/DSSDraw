"""OpenDSS > Voltage bases: a table to add and delete them, and a square with the colour of each one."""

from __future__ import annotations

import numpy as np
import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QColorDialog, QLineEdit

from dssdraw.ui import settings
from dssdraw.ui.bases_dialog import KV, BasesDialog
from dssdraw.ui.main_window import COLOR_BLACK, COLOR_LEVELS, COLOR_LOADING, COLOR_VOLTAGE, MainWindow
from dssdraw.ui.view_options import ViewOptions
from dssdraw.viz.network import INK_RGBA, KV_COLORS, kv_rgba, rgba

from test_navigation import T, _open, window  # noqa: F401

LOW, MEDIUM = KV_COLORS[:2]
LEFT, ENTER = Qt.MouseButton.LeftButton, Qt.Key.Key_Return


@pytest.fixture
def circuit(qtbot, window, tmp_path):  # noqa: F811
    """The one that showed the need: a transformer of 13.8/0.38 kV, and only the base of 13.8."""
    master = tmp_path / "m.dss"
    master.write_bytes(b"clear\r\nnew circuit.x basekv=13.8\r\nnew line.l bus1=sourcebus bus2=a\r\n"
                       b"new transformer.t phases=3 windings=2 buses=[a b] kvs=[13.8 0.38] kvas=[500 500]\r\n"
                       b"new line.low bus1=b bus2=c length=0.01\r\nSet VoltageBases=[13.8]\r\nCalcVoltageBases\r\nSolve\r\n")
    _open(qtbot, window, master)
    return window


def _dialog(qtbot, win) -> BasesDialog:
    qtbot.waitUntil(lambda: any(d.isVisible() for d in win.findChildren(BasesDialog)), timeout=T)
    return next(d for d in win.findChildren(BasesDialog) if d.isVisible())


def _start(qtbot, win) -> BasesDialog:
    win.act_bases.trigger()
    return _dialog(qtbot, win)


def _solve(qtbot, win) -> None:
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.act_solve.trigger()


def _ok(qtbot, win, d) -> None:
    """OK, with a change for the circuit."""
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T) as tx:
        QTest.mouseClick(d.ok, LEFT)
    assert tx.args[0].ok
    _closed(qtbot, win)


def _closed(qtbot, win) -> None:
    qtbot.waitUntil(lambda: not any(d.isVisible() for d in win.findChildren(BasesDialog)), timeout=T)


def _rows(d) -> list[str]:
    return [d.table.item(r, KV).text() for r in range(d.table.rowCount())]


def _type(d, text: str, end=ENTER) -> None:
    """In the cell that is being typed, with the keys."""
    editor = QApplication.focusWidget()
    assert isinstance(editor, QLineEdit) and d.table.isAncestorOf(editor)
    editor.selectAll()
    QTest.keyClicks(editor, text)
    if end is not None:
        QTest.keyClick(editor, end)
        QApplication.processEvents()


def _choose(monkeypatch, d, row: int, color: str) -> None:
    monkeypatch.setattr(QColorDialog, "getColor", lambda *_a: QColor(color))
    QTest.mouseClick(d.square(row), LEFT)


def _line(win) -> str:
    return next(ln for ln in win.project.doc.master.data.decode().splitlines() if ln.lower().startswith("set voltagebases"))


def _drawn(win, name: str) -> int:
    """The colour of an element on the drawing."""
    net, e = win.scene.net, win.project.model.elem_index[name.lower()]
    k = int(np.flatnonzero(net.seg_elem == e)[0])
    return next(g.color for g in net._groups if k in g.idx)


def test_from_the_warning_to_the_right_pu(qtbot, circuit):
    win = circuit
    _solve(qtbot, win)
    j = win.project.model.bus_index["b"]
    assert win.vmin[j] == pytest.approx(0.38 / 13.8, abs=1e-3)
    assert win.notice.isVisible() and "0.38 kV (Transformer.t)" in win.notice.text.text()
    QTest.mouseClick(win.notice.button, LEFT)
    d = _dialog(qtbot, win)
    assert _rows(d) == ["13.8"] and d.note.text() == "Missing: 0.38 kV (Transformer.t)." and d.missing_button.isEnabled()
    QTest.mouseClick(d.missing_button, LEFT)
    assert _rows(d) == ["13.8", "0.38"] and "Missing" not in d.note.text() and not d.missing_button.isEnabled()
    assert [d.square(r).color for r in (0, 1)] == [MEDIUM, LOW]                # until one is chosen: as on the drawing
    depth = len(win.project.session.undo_stack)
    _ok(qtbot, win, d)
    assert _line(win) == "Set VoltageBases=[13.8 0.38]" and not win.notice.isVisible()
    assert len(win.project.session.undo_stack) == depth + 1
    assert win.color_mode.currentIndex() == COLOR_BLACK                         # no colour was chosen
    _solve(qtbot, win)
    assert win.vmin[win.project.model.bus_index["b"]] == pytest.approx(1.0, abs=0.01) and not win.notice.isVisible()
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.act_undo.trigger()
    assert _line(win) == "Set VoltageBases=[13.8]"


def test_add_and_delete(qtbot, circuit):
    win = circuit
    d = _start(qtbot, win)
    QTest.mouseClick(d.add_button, LEFT)
    _type(d, "0,38")                                                            # a comma; Enter does not close the window
    assert d.isVisible() and _rows(d) == ["13.8", "0,38"] and d.square(1).color == LOW and "Missing" not in d.note.text()
    QTest.mouseClick(d.add_button, LEFT)
    _type(d, "0.380")
    assert d.error.isVisible() and "0.38 kV is there twice" in d.error.text()
    QTest.mouseClick(d.ok, LEFT)
    assert d.isVisible() and win.ctl.edits_running == 0                          # OK says why, and changes nothing
    for bad in ("abc", "0", "-1"):
        d.table.editItem(d.table.item(2, KV))
        _type(d, bad)
        assert d.error.text().startswith(f"{bad}: type a number above zero") and d.square(2).color == "#ffffff"
    # the row that is typed when OK is clicked counts too
    d.table.editItem(d.table.item(2, KV))
    _type(d, "34.5", end=None)
    _ok(qtbot, win, d)
    assert _line(win) == "Set VoltageBases=[34.5 13.8 0.38]"

    # Del and the button take a row away; one in use is said to be missing at once
    d = _start(qtbot, win)
    assert _rows(d) == ["34.5", "13.8", "0.38"] and d.table.currentRow() == 0
    QTest.keyClick(d.table, Qt.Key.Key_Delete)
    assert _rows(d) == ["13.8", "0.38"] and d.error.isHidden() and "Missing" not in d.note.text()
    d.table.go(1)
    QTest.mouseClick(d.delete_button, LEFT)
    assert _rows(d) == ["13.8"] and "Missing: 0.38 kV" in d.note.text()
    QTest.mouseClick(d.delete_button, LEFT)
    assert _rows(d) == [] and "at least one" in d.error.text() and not d.delete_button.isEnabled()
    QTest.mouseClick(d.ok, LEFT)
    assert d.isVisible()
    d.reject()
    assert _line(win) == "Set VoltageBases=[34.5 13.8 0.38]"

    # an empty row is no base, and Add goes back to it; OK without a change is no edit
    d, depth = _start(qtbot, win), len(win.project.session.undo_stack)
    for _ in range(2):
        QTest.mouseClick(d.add_button, LEFT)
        _type(d, "", end=Qt.Key.Key_Escape)
        assert d.isVisible() and _rows(d) == ["34.5", "13.8", "0.38", ""] and d.error.isHidden()
    QTest.mouseClick(d.ok, LEFT)
    _closed(qtbot, win)
    assert len(win.project.session.undo_stack) == depth


def test_without_bases_in_the_script(qtbot, window, tmp_path):  # noqa: F811
    win, master = window, tmp_path / "m.dss"
    master.write_bytes(b"clear\nnew circuit.x basekv=13.8\nnew transformer.t windings=2 buses=[sourcebus b] kvs=[13.8 0.22]\nsolve\n")
    assert not win.act_bases.isEnabled()
    _open(qtbot, win, master)
    d = _start(qtbot, win)
    assert _rows(d) == ["13.8", "0.22"]                                          # what one would type
    _ok(qtbot, win, d)
    lines = [ln.split()[0].lower() for ln in win.project.doc.master.data.decode().splitlines()]
    assert lines == ["clear", "new", "set", "new", "calcvoltagebases", "solve"]
    _solve(qtbot, win)
    assert win.vmin == pytest.approx([1.0, 1.0], abs=0.01)


def test_the_color_of_a_base(qtbot, circuit, monkeypatch, tmp_path):
    win, red, green = circuit, "#d00000", "#00a040"
    d = _start(qtbot, win)
    QTest.mouseClick(d.missing_button, LEFT)
    _choose(monkeypatch, d, 1, green)
    assert d.square(1).color == green and win.view.base_colors == ()              # nothing before OK
    d.reject()
    assert ViewOptions.load().base_colors == () and win.color_mode.currentIndex() == COLOR_BLACK

    # the drawing goes to the colours of the voltage levels: only the lines of that base change
    d = _start(qtbot, win)
    QTest.mouseClick(d.missing_button, LEFT)
    _choose(monkeypatch, d, 1, green)
    _ok(qtbot, win, d)
    qtbot.waitUntil(lambda: win.color_mode.currentIndex() == COLOR_LEVELS, timeout=T)
    assert _drawn(win, "Line.low") == rgba(green) and _drawn(win, "Line.l") == rgba(MEDIUM)
    _solve(qtbot, win)                                                          # and Solve leaves them there
    assert win.color_mode.currentIndex() == COLOR_LEVELS and _drawn(win, "Line.low") == rgba(green)

    # only a colour: no edit of the circuit, also with results on the drawing
    win.color_mode.setCurrentIndex(COLOR_LOADING)
    depth = len(win.project.session.undo_stack)
    d = _start(qtbot, win)
    assert [d.square(r).color for r in (0, 1)] == [MEDIUM, green]
    _choose(monkeypatch, d, 0, red)
    QTest.mouseClick(d.ok, LEFT)
    _closed(qtbot, win)
    assert len(win.project.session.undo_stack) == depth and win.vmin is not None
    assert win.color_mode.currentIndex() == COLOR_LEVELS and _drawn(win, "Line.l") == rgba(red)
    assert not win.project.session.sidecar.extra.get("base_colors")

    # a deleted base keeps its colour for the other circuits, and for when it comes back
    d = _start(qtbot, win)
    d.table.go(1)
    QTest.keyClick(d.table, Qt.Key.Key_Delete)
    _ok(qtbot, win, d)
    assert _line(win) == "Set VoltageBases=[13.8]" and _drawn(win, "Line.low") == rgba(red)       # (OpenDSS takes 13.8 for it)
    other = tmp_path / "other.dss"
    other.write_bytes(b"clear\nnew circuit.y basekv=0.38\nnew line.k bus1=sourcebus bus2=z\nset voltagebases=[0.38]\ncalcv\nsolve\n")
    _open(qtbot, win, other)
    assert _drawn(win, "Line.k") == rgba(green)
    win.color_mode.setCurrentIndex(COLOR_BLACK)
    assert _drawn(win, "Line.k") == INK_RGBA
    _solve(qtbot, win)
    assert win.color_mode.currentIndex() == COLOR_VOLTAGE                       # from black, the results come by themselves

    again = MainWindow()
    qtbot.addWidget(again)
    assert again.view.base_colors == ((0.38, green), (13.8, red)) and again.scene.net.base_colors == again.view.base_colors
    for wrong in ("0.38", "x=#ffffff", "0.38=nothing", "0=#ffffff", "nan=#ffffff"):
        settings.store().setValue("view/base_colors", wrong)
        assert ViewOptions.load().base_colors == (), wrong


def test_the_nearest_base_gives_the_color():
    own = ((13.2, "#110000"), (13.8, "#220000"))
    kv = np.array([13.2, 13.79999, 13.5, 0.38, 0.0])
    assert kv_rgba(kv, KV_COLORS, own).tolist() == [rgba("#110000"), rgba("#220000"), rgba(MEDIUM), rgba(LOW), rgba(MEDIUM)]
    assert kv_rgba(np.empty(0), KV_COLORS, own).tolist() == []
    v = ViewOptions(base_colors=own)
    assert [v.color_of(b) for b in (13.2, 13.8, 13.5, 0.38)] == ["#110000", "#220000", MEDIUM, LOW]
    assert v.with_colors({13.8: "#330000", 0.38: "#440000"}) == ((0.38, "#440000"), (13.2, "#110000"), (13.8, "#330000"))
