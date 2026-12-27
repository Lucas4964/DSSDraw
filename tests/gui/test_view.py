"""How the drawing looks and how one moves over it: colours, strokes, grid, zoom in percent,
the map, and what the pointer is over."""

from __future__ import annotations

import numpy as np
import pytest
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication, QDialogButtonBox

import mouse
from dssdraw.project.planner import SetProperty
from dssdraw.ui.main_window import COLOR_BLACK, COLOR_LEVELS, COLOR_VOLTAGE, LABELS, MainWindow
from dssdraw.ui.view_options import OptionsDialog, ViewOptions
from dssdraw.viz.network import INK_RGBA, KV_COLORS, rgba
from test_navigation import T, _bus_px, _near, _open, window  # noqa: F401
from test_repaint import _around, _painted, _pixels, _wrong
from test_symbols import _change, _elem, _sym_px

CTRL, SHIFT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier


def _picture(view) -> np.ndarray:
    """(height, width, 3) with what the canvas shows."""
    vp = view.viewport()
    return _pixels(_painted(view, QImage(vp.size(), QImage.Format.Format_RGB32), vp.rect())).copy()


def _strokes(win, name: str, at: float = 0.5) -> int:
    """How many separate strokes a horizontal or vertical line has, part of the way along it."""
    m, view = win.project.model, win.canvas
    a, b = (_bus_px(win, m.bus_names[j].lower()) for j in m.elem_ends[_elem(win, name)][:2])
    p = a + (b - a) * at
    img = _picture(view).max(axis=2)
    across = img[p.y() - 6:p.y() + 7, p.x()] if abs(b.x() - a.x()) > abs(b.y() - a.y()) else img[p.y(), p.x() - 6:p.x() + 7]
    dark = across < 200
    return int(dark[0]) + int((dark[1:] & ~dark[:-1]).sum())


def _options(qtbot, win) -> OptionsDialog:
    win.act_options.trigger()
    qtbot.waitUntil(lambda: any(d.isVisible() for d in win.findChildren(OptionsDialog)), timeout=T)
    return next(d for d in win.findChildren(OptionsDialog) if d.isVisible())


def _button(d, kind) -> None:
    d.buttons.button(kind).click()


def _solve(qtbot, win) -> None:
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.act_solve.trigger()


def test_black_until_there_are_results(qtbot, window, case_copy):  # noqa: F811
    win, net = window, window.scene.net
    master = case_copy("ieee13")
    _open(qtbot, win, master)
    assert win.color_mode.currentIndex() == COLOR_BLACK
    assert {g.color for g in net._groups} == {INK_RGBA} and set(np.unique(net.sym_rgba).tolist()) == {INK_RGBA}
    def colored():
        img = _picture(win.canvas)
        return int((img.max(axis=2) - img.min(axis=2) > 60).sum())

    names = colored()                                                       # only the names have a colour
    win.label_mode.setCurrentIndex(LABELS.index("none"))
    black = colored()                                                       # (the edges of the letters "Reg")
    assert names > 1500 and black < 400
    # by voltage level: a choice that stays for the next circuit and the next time
    win.color_mode.setCurrentIndex(COLOR_LEVELS)
    assert {g.color for g in net._groups} >= {rgba(KV_COLORS[0]), rgba(KV_COLORS[1])}
    assert colored() > 1500 and ViewOptions.load().by_level
    _solve(qtbot, win)
    assert win.color_mode.currentIndex() == COLOR_LEVELS and ViewOptions.load().by_level      # they were asked for
    _open(qtbot, win, master)
    assert win.color_mode.currentIndex() == COLOR_LEVELS
    win.color_mode.setCurrentIndex(COLOR_BLACK)
    assert {g.color for g in net._groups} == {INK_RGBA} and not ViewOptions.load().by_level
    _solve(qtbot, win)
    assert win.color_mode.currentIndex() == COLOR_VOLTAGE                   # the results are coloured by themselves
    assert INK_RGBA not in {g.color for g in net._groups}


def test_a_line_has_a_stroke_for_each_phase(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    win.label_mode.setCurrentIndex(LABELS.index("none"))
    lines = {"Line.632633": 3, "Line.650632": 3, "Line.632645": 2, "Line.671684": 2, "Line.684652": 1, "Line.684611": 1}
    for zoom in (1.0, 2.0, 0.7):
        view.set_zoom(zoom)
        for name, phases in lines.items():
            assert _strokes(win, name, 0.4) == phases, (name, zoom)
    view.set_zoom(0.4)                                                     # from far: one, wider with more phases
    assert {_strokes(win, name) for name in lines} == {1}
    view.set_zoom(1.0)
    win.set_view(thick=True)
    assert {_strokes(win, name) for name in lines} == {1}
    assert ViewOptions.load().thick
    win.set_view(thick=False)
    # an open line, or one that is off, has a single dashed stroke
    _change(qtbot, win, lambda: win.ctl.apply(SetProperty("Line", "632633", "enabled", "no")))
    assert sorted({_strokes(win, "Line.632633", at) for at in np.linspace(0.3, 0.7, 41)}) == [0, 1]


def test_grid_and_snap(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    g = view.grid_step()
    assert g / view.pixel() == pytest.approx(10.0) and view.zoom() == pytest.approx(1.0)       # 100 %
    win.act_snap.trigger()
    assert view.snap and ViewOptions.load().snap

    def on_grid(v):
        return abs(v / g - round(v / g)) < 1e-6

    # what is dragged lands on the grid
    e, p = _elem(win, "Load.671"), _sym_px(win, "Load.671")
    _change(qtbot, win, lambda: mouse.drag(view, p, p + QPoint(47, 36)))
    x, y = win.scene.symbol_pos(e)
    assert on_grid(x) and on_grid(y) and _near(_sym_px(win, "Load.671"), p + QPoint(47, 36), 6)
    # moving it less than half a step is no change
    p, edits = _sym_px(win, "Load.671"), len(win.project.session.undo_stack)
    mouse.drag(view, p, p + QPoint(4, 3))
    assert win.scene.symbol_pos(e) == (x, y) and win.ctl.edits_running == 0
    assert len(win.project.session.undo_stack) == edits

    # a group keeps its shape: only what was grabbed is sure to be on the grid
    m = win.project.model
    names = ("Load.675a", "Load.675b", "Capacitor.cap1")
    group = [_elem(win, n) for n in names]
    j = m.bus_index["675"]
    view.set_selection([j], group)
    before = np.array([win.scene.symbol_pos(i) for i in group] + [(win.scene.px[j], win.scene.py[j])])
    c = _bus_px(win, "675")
    _change(qtbot, win, lambda: mouse.drag(view, c, c + QPoint(33, -58)))
    after = np.array([win.scene.symbol_pos(i) for i in group] + [(win.scene.px[j], win.scene.py[j])])
    moved = after - before
    assert np.abs(moved - moved[0]).max() < 1e-6 * abs(g) and np.abs(moved[0]).min() > 2 * g
    assert on_grid(after[-1][0]) and on_grid(after[-1][1])

    # what is drawn goes to the grid too, and with snap off everything stays where it is left
    win.act_snap.trigger()
    p = _sym_px(win, "Load.671")
    _change(qtbot, win, lambda: mouse.drag(view, p, p + QPoint(23, 17)))
    assert _near(_sym_px(win, "Load.671"), p + QPoint(23, 17))

    # the dots: one at each step, seen only if asked for
    empty = QPoint(30, view.viewport().height() - 30)
    corner = QRect(empty - QPoint(25, 25), empty + QPoint(25, 25))

    def dots():
        img = _picture(view)[corner.top():corner.bottom(), corner.left():corner.right()].max(axis=2)
        return np.argwhere(img < 250)

    assert len(dots()) == 0 and not view.grid
    win.act_grid.trigger()
    found = dots()
    assert len(found) == 25 and ViewOptions.load().grid                     # 50 px at 10 px a step, both ways
    # each one is at a multiple of the step
    a = view.mapToScene(corner.topLeft() + QPoint(int(found[0][1]), int(found[0][0])))
    assert abs(a.x() / g - round(a.x() / g)) < 0.11 and abs(a.y() / g - round(a.y() / g)) < 0.11
    view.set_zoom(0.3)                                                     # farther: one of every few, never a grey area
    assert 0 < len(dots()) <= 49
    win.act_grid.trigger()
    assert len(dots()) == 0


def test_zoom_and_node_size_in_percent(qtbot, window, case_copy):  # noqa: F811
    win, view, status = window, window.canvas, window.status
    _open(qtbot, win, case_copy("ieee13"))
    assert status.zoom.currentText() == "100 %" and status.node_size.currentText() == "100 %"
    status.zoom.setCurrentIndex(status.zoom.findText("200 %"))
    status.zoom.activated.emit(status.zoom.currentIndex())
    assert view.zoom() == pytest.approx(2.0) and view.hasFocus()
    status.zoom_out.click()
    assert view.zoom() == pytest.approx(1.6) and status.zoom.currentText() == "160 %"
    status.zoom_in.click()
    mouse.wheel(view, QPoint(300, 300), 1)
    assert status.zoom.currentText() == "250 %"
    # typed, with or without the sign; what is no number changes nothing
    edit = status.zoom.lineEdit()
    for text, zoom in (("80", 0.8), ("125 %", 1.25), ("", 1.25)):
        edit.selectAll()
        edit.setText(text)
        qtbot.keyClick(edit, Qt.Key.Key_Return)
        assert view.zoom() == pytest.approx(zoom), text
    view.set_zoom(1e9)                                                     # there is a limit, and it is shown
    assert view.zoom() < 1e8 and status.zoom.currentText() == f"{100 * view.zoom():.0f} %"

    # the whole circuit, at 100 % at most when it is opened, larger if F asks for it
    _open(qtbot, win, win.project.master)
    assert view.zoom() == pytest.approx(1.0)
    qtbot.keyClick(view, Qt.Key.Key_F)
    assert view.zoom() > 1.0

    def bus_width():
        p, img = _bus_px(win, "680"), _picture(view).max(axis=2)
        return int((img[p.y() + 1, p.x() - 20:p.x() + 20] < 128).sum())

    win.label_mode.setCurrentIndex(LABELS.index("none"))
    small = bus_width()
    status.node_size.setCurrentIndex(status.node_size.findText("200 %"))
    status.node_size.activated.emit(status.node_size.currentIndex())
    assert bus_width() >= 1.7 * small and ViewOptions.load().node_size == 2.0


def test_the_options_are_kept(qtbot, window, case_copy):  # noqa: F811
    win = window
    _open(qtbot, win, case_copy("ieee13"))
    kinds = QDialogButtonBox.StandardButton
    d = _options(qtbot, win)
    assert d.black.isChecked() and d.strokes.isChecked() and d.wheel.isChecked() and not d.grid.isChecked()
    d.by_level.click()
    d.thick.click()
    d.grid.click()
    d.scroll.click()
    d.colors[1].set_color("#112233")
    assert win.color_mode.currentIndex() == COLOR_BLACK                     # nothing yet
    _button(d, kinds.Cancel)
    assert win.view == ViewOptions.load() and not win.view.thick and not win.act_grid.isChecked()

    d = _options(qtbot, win)
    for w in (d.by_level, d.thick, d.grid, d.tips, d.scroll):
        w.click()
    d.colors[1].set_color("#112233")
    _button(d, kinds.Apply)
    assert d.isVisible() and win.color_mode.currentIndex() == COLOR_LEVELS and win.act_grid.isChecked()
    assert rgba("#112233") in {g.color for g in win.scene.net._groups} and win.scene.net.thick
    d.first_colors.click()
    _button(d, kinds.Ok)
    assert not d.isVisible() and rgba("#112233") not in {g.color for g in win.scene.net._groups}

    again = MainWindow()
    qtbot.addWidget(again)
    assert again.view == win.view and again.view.by_level and again.view.thick and again.view.tips
    assert again.canvas.grid and not again.canvas.wheel_zooms and again.color_mode.currentIndex() == COLOR_LEVELS
    # a value that makes no sense in the file is ignored
    from dssdraw.ui import settings
    settings.store().setValue("view/colors", "red nothing")
    settings.store().setValue("view/node_size", "huge")
    assert ViewOptions.load().colors == KV_COLORS and ViewOptions.load().node_size == 1.0


def _wheel(view, pos: QPoint, notches: float, mods) -> None:
    from PyQt6.QtGui import QWheelEvent

    vp = view.viewport()
    QApplication.sendEvent(vp, QWheelEvent(QPointF(pos), QPointF(vp.mapToGlobal(pos)), QPoint(), QPoint(0, int(120 * notches)),
                                           Qt.MouseButton.NoButton, mods, Qt.ScrollPhase.NoScrollPhase, False))


def test_the_wheel_can_scroll(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    at, zoom = _bus_px(win, "671"), view.zoom()
    _wheel(view, QPoint(300, 300), 1, CTRL)                                 # it zooms: with Ctrl it scrolls
    assert view.zoom() == zoom and _near(_bus_px(win, "671"), at + QPoint(0, 60))
    win.set_view(wheel_zooms=False)
    _wheel(view, QPoint(300, 300), -1, mouse.NOMOD)
    assert view.zoom() == zoom and _near(_bus_px(win, "671"), at)
    _wheel(view, QPoint(300, 300), 1, SHIFT)
    assert _near(_bus_px(win, "671"), at + QPoint(60, 0))
    _wheel(view, QPoint(300, 300), 1, CTRL)
    assert view.zoom() == pytest.approx(1.25 * zoom)
    # the scroll bars are always there
    assert view.horizontalScrollBar().isVisible() and view.verticalScrollBar().isVisible()
    x = _bus_px(win, "671").x()
    view.horizontalScrollBar().setValue(view.horizontalScrollBar().value() + 35)
    assert _bus_px(win, "671").x() == x - 35


def test_the_map(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee123"))
    assert not win.map_dock.isVisible()
    win.act_map.trigger()
    assert win.map_dock.isVisible()
    small = win.map
    qtbot.waitExposed(win.map_dock)

    # everything is in view: the frame is around the map
    assert small.frame().width() > 0.9 * small.width() - 8 or small.frame().height() > 0.9 * small.height() - 8
    view.set_zoom(1.5)
    f = small.frame()
    assert f.width() < 0.5 * small.width()
    # a click, or a drag, brings that part of the circuit to the window
    m = win.project.model
    k, x0, y0 = small._fit()
    for bus in ("150", "450"):
        j = m.bus_index[bus]
        p = QPoint(round(win.scene.px[j] * k + x0), round(win.scene.py[j] * k + y0))
        qtbot.mouseClick(small, Qt.MouseButton.LeftButton, pos=p)
        at = _bus_px(win, bus)
        assert _near(at, view.viewport().rect().center(), 1.5 * view.zoom() * 10), bus
        assert small.frame().contains(QPointF(p))
    before = _bus_px(win, "450")
    qtbot.mousePress(small, Qt.MouseButton.LeftButton, pos=p)
    from PyQt6.QtGui import QMouseEvent
    QApplication.sendEvent(small, QMouseEvent(QEvent.Type.MouseMove, QPointF(p + QPoint(-20, 0)), QPointF(small.mapToGlobal(p)),
                                              Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, mouse.NOMOD))
    qtbot.mouseRelease(small, Qt.MouseButton.LeftButton, pos=p + QPoint(-20, 0))
    assert _bus_px(win, "450").x() > before.x() + 40                        # the window went to the left
    # panning moves the frame
    f = small.frame()
    view.pan_by(-300, 0)
    assert small.frame().x() > f.x()

    # what is moved in the drawing moves in the map
    qtbot.waitUntil(lambda: small._picture is not None, timeout=T)
    old = small._picture.toImage()
    view.fit()
    p = _bus_px(win, "150")
    _change(qtbot, win, lambda: mouse.drag(view, p, p + QPoint(120, -150)))
    qtbot.waitUntil(lambda: small._picture is not None and small._picture.toImage() != old, timeout=T)
    win.act_map.trigger()
    assert not win.map_dock.isVisible()
    # without a circuit it is just white
    other = MainWindow()
    qtbot.addWidget(other)
    other.show()
    other.show_map()
    img = other.map.grab().toImage()
    assert img.pixelColor(img.width() // 2, img.height() // 2) == QColor("#ffffff")
    other.close()


def test_the_status_line_says_what_the_pointer_is_over(qtbot, window, case_copy):  # noqa: F811
    win, view, hint = window, window.canvas, window.status.hint
    _open(qtbot, win, case_copy("ieee13"))
    empty = QPoint(12, 12)
    mouse.move(view, empty)
    win.statusBar().showMessage("the last message")
    assert view.viewport().cursor().shape() == Qt.CursorShape.ArrowCursor
    mouse.move(view, _sym_px(win, "Load.671"))
    assert hint.text().lower() == "load.671: 671.1.2.3" and view.viewport().cursor().shape() == Qt.CursorShape.PointingHandCursor
    mouse.move(view, _bus_px(win, "671"))
    assert hint.text().lower() == "bus 671: 4.16 kv"
    mouse.move(view, empty)
    assert hint.text() == "the last message" and view.viewport().cursor().shape() == Qt.CursorShape.ArrowCursor
    _solve(qtbot, win)
    mouse.move(view, _sym_px(win, "Load.671"))
    mouse.move(view, empty)
    qtbot.waitUntil(lambda: win.powers is not None and "load.671" in win.powers[0], timeout=T)
    mouse.move(view, _sym_px(win, "Load.671"))
    assert hint.text() == "Load.671: 1.16 MW"
    mouse.move(view, _bus_px(win, "671"))
    assert hint.text().startswith("Bus 671: 4.16 kV, 0.9") and hint.text().endswith(" pu")
    # the pointer leaves the drawing
    QApplication.sendEvent(view, QEvent(QEvent.Type.Leave))
    assert hint.text() == win.statusBar().currentMessage()


@pytest.mark.parametrize("case", ["ieee13", "ieee123"])
def test_a_repainted_part_has_the_same_strokes_frames_and_grid(qtbot, window, case_copy, case):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy(case))
    m, rng = win.project.model, np.random.default_rng(3)
    win.act_grid.trigger()
    view.set_selection(range(0, m.n_buses, 3), range(0, len(m.elem_names), 4))
    seen = set()
    for thick in (False, True):
        win.set_view(thick=thick)
        view.fit()
        for _ in range(4):
            x, y = win.scene.px, win.scene.py
            a, b = view.mapToScene(QPoint(0, 0)), view.mapToScene(view.viewport().rect().bottomRight())
            inside = np.flatnonzero((x > a.x()) & (x < b.x()) & (y > a.y()) & (y < b.y()))
            points = [view.mapFromScene(QPointF(x[j], y[j])) + QPoint(*rng.integers(-9, 9, 2).tolist())
                      for j in rng.choice(inside, 12).tolist()]
            assert max(_wrong(view, _around(view, points, int(rng.integers(5, 25))))) == 0, (thick, view.zoom())
            seen.add(win.scene.net.detail(view.view_rect(), view.pixel()).near)
            view.zoom_at(points[0], 1.6)
            view.pan_by(3, 5)
    assert seen == ({True} if case == "ieee13" else {True, False})


TWO = b"""clear
new circuit.two basekv=13.8 phases=3
new line.a1 bus1=sourcebus bus2=a1 length=1 units=km
new load.a1 bus1=a1 kv=13.8 kw=900 pf=0.95
! the second network, with a source of its own
new vsource.north bus1=n0 basekv=34.5 phases=3
new line.n1 bus1=n0 bus2=n1 length=2 units=km
new line.n2 bus1=n1 bus2=n2 length=2 units=km
new load.n2 bus1=n2 kv=34.5 kw=1500 pf=0.9
set voltagebases=[13.8 34.5]
calcv
"""


def test_two_networks_in_one_circuit(qtbot, window, tmp_path):  # noqa: F811
    win = window
    (tmp_path / "two.dss").write_bytes(TWO)
    _open(qtbot, win, tmp_path / "two.dss")
    m, places = win.project.model, {}
    for bus in m.bus_names:
        places.setdefault(bus.lower()[0] == "n", []).append(_bus_px(win, bus.lower()))
    one, two = ([p.y() for p in places[k]] for k in (False, True))
    assert len(one) == 2 and len(two) == 3 and max(one) + 40 < min(two) or max(two) + 40 < min(one)       # apart
    vp = win.canvas.viewport().rect()
    assert all(vp.contains(p) for k in places for p in places[k])
    assert {m.elem_names[e].lower() for e in range(len(m.elem_names)) if win.scene.net.has_symbol[e]} == {
        "vsource.source", "vsource.north", "load.a1", "load.n2"}
    _solve(qtbot, win)
    volts = dict(zip((b.lower() for b in m.bus_names), win.vmin.tolist()))
    assert 0.98 < volts["a1"] < 1.0 and 0.98 < volts["n2"] < 1.0
