"""Pan, zoom and a drawing that stays still while it is edited."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtTest import QTest

import mouse
from dssdraw.ui.main_window import COLOR_VOLTAGE, MainWindow

T = 30_000


@pytest.fixture
def window(qtbot):
    win = MainWindow()
    qtbot.addWidget(win)
    win.resize(1400, 900)
    win.show()
    qtbot.waitExposed(win)
    with qtbot.waitSignal(win.ctl.schema_ready, timeout=T):
        win.ctl.start()
    win._confirm_discard = lambda: True          # closing with unsaved edits must not ask
    yield win
    win.close()


def _open(qtbot, win, master):
    with qtbot.waitSignal(win.ctl.project_loaded, timeout=T):
        win.ctl.open(master)


def _bus_px(win, bus) -> QPoint:
    j = win.project.model.bus_index[bus]
    return win.canvas.mapFromScene(QPointF(win.scene.px[j], win.scene.py[j]))


def _all_px(win) -> dict[str, tuple[int, int]]:
    return {b.lower(): (_bus_px(win, b.lower()).x(), _bus_px(win, b.lower()).y())
            for b in win.project.model.bus_names}


def _near(a, b, tol=1):
    return abs(a.x() - b.x()) <= tol and abs(a.y() - b.y()) <= tol


def test_pan_and_zoom(qtbot, window, case_copy):
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    a, b = QPoint(300, 200), QPoint(420, 170)

    # the whole circuit is on the screen, and every way of panning moves it
    for button in (mouse.RIGHT, mouse.MIDDLE):
        before = _bus_px(win, "671")
        mouse.drag(view, a, b, button)
        assert _near(_bus_px(win, "671"), before + (b - a))
    before = _bus_px(win, "671")
    QTest.keyPress(view, Qt.Key.Key_Space)
    mouse.drag(view, a, b)
    QTest.keyRelease(view, Qt.Key.Key_Space)
    assert _near(_bus_px(win, "671"), before + (b - a))
    before = _bus_px(win, "671")
    win.act_pan.trigger()
    assert view.mode == "pan"
    mouse.drag(view, b, a)
    assert _near(_bus_px(win, "671"), before + (a - b))
    QTest.keyClick(view, Qt.Key.Key_Escape)
    assert view.mode == "select" and not win.act_pan.isChecked()
    before = _bus_px(win, "671")
    QTest.keyClick(view, Qt.Key.Key_Left)
    assert _near(_bus_px(win, "671"), before + QPoint(60, 0))
    assert not win.project.session.is_dirty                      # panning edits nothing

    # zoom keeps the point under the cursor, also right after a pan and zoomed far out or in
    for notches in (1, 3, 0.5, -2, -6, 10):
        p = QPoint(517, 333)
        under = view.mapToScene(p)
        mouse.drag(view, p, p + QPoint(40, 25), mouse.RIGHT)
        mouse.wheel(view, p + QPoint(40, 25), notches)
        assert _near(view.mapFromScene(under), p + QPoint(40, 25), 2)
    for _ in range(80):
        mouse.wheel(view, a, -1)
    assert view.mapToScene(view.viewport().rect()).boundingRect().width() <= view.sceneRect().width() * 1.01
    win.canvas.fit()
    assert view.viewport().rect().contains(_bus_px(win, "671"))


def test_drawing_stays_still(qtbot, window, tmp_path):
    """New circuit without coordinates: adding lines must not move what is already drawn."""
    win = window
    with qtbot.waitSignal(win.ctl.project_loaded, timeout=T):
        win.ctl.new_project(tmp_path / "new.dss")
    src = _bus_px(win, "sourcebus")
    for k, off in enumerate((QPoint(200, 0), QPoint(200, 120), QPoint(200, -120))):
        before = _all_px(win)
        win.start_drawing("Line")
        mouse.click(win.canvas, src)
        with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
            mouse.click(win.canvas, src + off)
        after = _all_px(win)
        assert len(after) == len(before) + 1
        assert {b: after[b] for b in before} == before
    # a bus created by the script goes next to its neighbour and moves nothing either
    before = _all_px(win)
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.ctl.console("New Line.byconsole bus1=sourcebus bus2=far", lambda *_: None)
    after = _all_px(win)
    assert {b: after[b] for b in before} == before and "far" in after

    # one undo entry per edit, and the stored positions survive save and reopen
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.ctl.undo()
    assert _all_px(win) == before and "far" not in win.project.layout
    shown = {b: (win.scene.px[j], win.scene.py[j]) for b, j in win.project.model.bus_index.items()}
    win.ctl.save().result(timeout=60)
    _open(qtbot, win, tmp_path / "new.dss")
    for b, j in win.project.model.bus_index.items():
        assert (win.scene.px[j], win.scene.py[j]) == pytest.approx(shown[b], abs=1e-5)


def test_moving_keeps_results(qtbot, window, case_copy):
    win = window
    _open(qtbot, win, case_copy("ieee13"))
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.ctl.solve()
    assert win.color_mode.currentIndex() == COLOR_VOLTAGE
    engine = win.ctl.study
    p = _bus_px(win, "675")
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        mouse.drag(win.canvas, p, p + QPoint(60, 40))
    assert _near(_bus_px(win, "675"), p + QPoint(60, 40))
    assert win.color_mode.currentIndex() == COLOR_VOLTAGE and win.vmin is not None and win.ctl.results
    assert win.scene.net.overlay is not None
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.ctl.solve()
    assert win.ctl.study is engine                               # the study engine is still current
