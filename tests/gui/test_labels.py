"""Names and values beside the buses and elements, and finding an element from the Explorer."""

from __future__ import annotations

import numpy as np
import pytest
from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt

import mouse
from dssdraw.project.planner import SetProperty
from dssdraw.ui.main_window import LABELS, MainWindow
from dssdraw.viz.labels import BUS, SEGMENT, power
from test_drawing import _settle
from test_navigation import T, _bus_px, _open, window  # noqa: F401
from test_repaint import _around, _wrong
from test_symbols import _change, _elem, _sym_px


def _show(win, mode):
    win.label_mode.setCurrentIndex(LABELS.index(mode))


def _labels(win):
    """The texts in the window, each with its box in pixels."""
    view, out = win.canvas, []
    seen = QRectF(view.viewport().rect())
    for lb in win.scene.net.detail(view.view_rect(), view.pixel()).labels:
        p = view.viewportTransform().map(QPointF(lb.x, lb.y))
        box = QRectF(p.x() + lb.dx, p.y() + lb.dy, lb.w, lb.h)
        if seen.contains(box):
            out.append((lb, box))
    return out


def _texts(win) -> list[str]:
    return [lb.text for lb, _box in _labels(win)]


def _of(win, name) -> str:
    """The text of a bus ("671") or an element ("Load.671")."""
    text, = [t for n, t in _named(win) if n == name.lower()]
    return text


def _named(win) -> list[tuple[str, str]]:
    m, net = win.project.model, win.scene.net
    return [((m.bus_names[lb.of] if lb.kind == BUS else m.elem_names[net.seg_elem[lb.of] if lb.kind == SEGMENT else lb.of]).lower(),
             lb.text) for lb, _box in _labels(win)]


def _solve(qtbot, win) -> dict:
    with qtbot.waitSignal(win.ctl.solved, timeout=T) as got:
        win.ctl.solve()
    return got.args[0]


def test_names(qtbot, window, case_copy):  # noqa: F811
    win = window
    _open(qtbot, win, case_copy("ieee13"))
    assert LABELS[win.label_mode.currentIndex()] == "names"                  # from the start
    assert _of(win, "671") == "671" and _of(win, "652") == "652"
    assert _of(win, "Load.646") == "646 (BC)" and _of(win, "Line.684611") == "684611 (C)"
    assert _of(win, "Line.632633") == "632633" and _of(win, "Transformer.Sub") == "sub"
    assert len([1 for lb, _ in _labels(win) if lb.kind == BUS]) >= 13        # of 16

    _show(win, "phases")
    assert sorted(set(_texts(win))) == ["A", "AC", "B", "BC", "C"]
    _show(win, "none")
    assert _texts(win) == []
    _show(win, "names")
    assert _of(win, "671") == "671"

    # what is drawn afterwards has its name too
    win.start_place("Load")
    win.place_name.setText("fresh")
    mouse.click(win.canvas, _bus_px(win, "680"))
    _settle(qtbot, win)
    win._cancel_place()
    assert _of(win, "Load.fresh") == "fresh"


def test_the_choice_is_kept(qtbot, window):  # noqa: F811
    _show(window, "values")
    again = MainWindow()
    qtbot.addWidget(again)
    assert LABELS[again.label_mode.currentIndex()] == "values"


@pytest.mark.parametrize("case", ["ieee13", "ieee123"])
def test_texts_cover_nothing_and_leave_when_they_do_not_fit(qtbot, window, case_copy, case):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy(case))
    net, count = win.scene.net, []
    for step in range(5):
        found, px = _labels(win), view.pixel()
        boxes = [b.adjusted(2, 2, -2, -2) for _lb, b in found]
        for k, a in enumerate(boxes):
            assert not any(a.intersects(b) for b in boxes[k + 1:]), found[k][0].text
            for j in range(len(net.bus_x)):
                p = view.viewportTransform().map(QPointF(net.bus_x[j], net.bus_y[j]))
                assert not a.contains(p), (found[k][0].text, "on a bus")
            for e in np.flatnonzero(net.detail(view.view_rect(), px).shown).tolist():
                p = view.viewportTransform().map(QPointF(net.sym_x[e], net.sym_y[e]))
                assert not a.contains(p), (found[k][0].text, "on a symbol")
        count.append(len(found))
        view.zoom_at(_bus_px(win, win.project.model.bus_names[0].lower()), 0.6)
    assert count[0] > 15 and count[-1] < 0.7 * count[0], count               # farther: fewer


def test_values_after_a_solution(qtbot, window, case_copy):  # noqa: F811
    win = window
    _open(qtbot, win, case_copy("ieee13"))
    _show(win, "values")
    assert set(_texts(win)) <= {"A", "B", "C", "AC", "BC"}                   # none before it
    res = _solve(qtbot, win)
    qtbot.waitUntil(lambda: bool(win.powers), timeout=T)

    j = win.project.model.bus_index["652"]
    assert _of(win, "652") == f"{win.vmin[j]:.3f} pu"
    shown = dict(_named(win))
    expected = {n.lower(): f"{power(p)}, {pct:.0f}%" for n, p, pct in zip(res["pd_names"], res["pd_p1"], res["pd_loading"])
                if n.lower().startswith(("line.", "transformer."))}
    beside = {n: t for n, t in shown.items() if n in expected}
    assert len(beside) >= 8 and beside == {n: expected[n] for n in beside}
    assert _of(win, "Load.671") == power(win.powers[next(n for n in win.powers if n.lower() == "load.671")])
    assert 1.0 < float(_of(win, "Load.671").split()[0]) < 1.3 and _of(win, "Load.671").endswith(" MW")
    # what the source gives is what the circuit takes
    source = next(p for n, p in win.powers.items() if n.lower() == "vsource.source")
    assert source == pytest.approx(abs(res["total_power"][0]), rel=1e-6) and source > 0
    assert _of(win, "Capacitor.Cap1").endswith("kvar") and 500 < float(_of(win, "Capacitor.Cap1").split()[0]) < 700

    # moving something keeps them, changing the circuit drops them
    p = _sym_px(win, "Load.671")
    _change(qtbot, win, lambda: mouse.drag(win.canvas, p, p + QPoint(30, 40)))
    assert _of(win, "652") == f"{win.vmin[j]:.3f} pu"
    _change(qtbot, win, lambda: win.ctl.apply(SetProperty("Load", "671", "kw", "900")))
    assert set(_texts(win)) <= {"A", "B", "C", "AC", "BC"}
    _solve(qtbot, win)
    qtbot.waitUntil(lambda: bool(win.powers), timeout=T)
    assert _of(win, "Load.671").endswith(" kW") and 850 < float(_of(win, "Load.671").split()[0]) < 950


def test_power_has_three_digits():
    assert [power(x) for x in (3567.2, 170.04, 66.04, 17.02, 1.254, 0.0321, 0.0, -0.001, 999.6, -1250.0, 85423.0)] == [
        "3.57 MW", "170 kW", "66.0 kW", "17.0 kW", "1.25 kW", "0.03 kW", "0 kW", "0 kW", "1.00 MW", "-1.25 MW", "85.4 MW"]
    assert power(612.4, "var") == "612 kvar" and power(1200, "var") == "1.20 Mvar"


def test_texts_go_along_with_a_drag(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    net = win.scene.net

    def places():
        return {(lb.kind, lb.of): (box.x(), box.y()) for lb, box in _labels(win)}

    before, serial, start = places(), net.labels.serial, _bus_px(win, "652")
    mouse.press(view, start)
    for d in (5, 20, 40):
        mouse.move(view, start + QPoint(d, d), mouse.LEFT)
    now, j = places(), win.project.model.bus_index["652"]
    assert net.labels.serial == serial                                       # nothing jumps meanwhile
    assert np.hypot(now[BUS, j][0] - before[BUS, j][0], now[BUS, j][1] - before[BUS, j][1]) == pytest.approx(40 * 2 ** 0.5, abs=2)
    changed = {k for k in before if k in now and np.abs(np.subtract(now[k], before[k])).max() > 0.5}
    assert 1 <= len(changed) <= 3                                            # the bus, its line, what is at it
    _change(qtbot, win, lambda: mouse.release(view, start + QPoint(40, 40)))
    assert places() and net.labels.serial > serial                           # and now each has the best place


def test_a_repainted_part_has_the_same_texts(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee123"))
    rng = np.random.default_rng(2)
    for mode in ("names", "values"):
        _show(win, mode)
        if mode == "values":
            _solve(qtbot, win)
            qtbot.waitUntil(lambda: bool(win.powers), timeout=T)
        view.fit()
        for _ in range(4):
            found = _labels(win)
            assert len(found) > 5
            some = [found[k][1] for k in rng.permutation(len(found))[:12].tolist()]
            points = [QPointF(b.x() + b.width() * f, b.center().y()).toPoint() for b in some for f in (0.1, 0.6)]
            assert max(_wrong(view, _around(view, points, 9))) == 0, (mode, view.pixel())
            mouse.wheel(view, some[0].center().toPoint(), 4)


def test_choosing_in_the_explorer_shows_the_element(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee8500"))
    m, seen = win.project.model, view.viewport().rect()

    def choose(cls, name):
        win.explorer.filter.setText(name)
        win.explorer.reveal(cls, name)                                       # (silent: opens the branch)
        item = win.explorer.tree.currentItem()
        win.explorer.tree.setCurrentItem(None)
        win.explorer.tree.setCurrentItem(item)
        assert win.selected is not None and win.selected[1].lower() == name.lower()

    # a load that at full view is too small to be drawn
    loads = [n for n, c in zip(m.elem_names, m.elem_class) if c.lower() == "load"]
    first, last = loads[0].partition(".")[2], loads[-1].partition(".")[2]
    e = m.elem_index[f"load.{first}".lower()]
    assert not win.scene.net.detail(view.view_rect(), view.pixel()).shown[e]
    choose("Load", first)
    assert win.scene.net.detail(view.view_rect(), view.pixel()).shown[e]
    assert (_sym_px(win, f"Load.{first}") - seen.center()).manhattanLength() <= 4
    # another one far away: the same zoom is good for it
    px = view.pixel()
    choose("Load", last)
    assert view.pixel() == pytest.approx(px, rel=0.8) and seen.contains(_sym_px(win, f"Load.{last}"))
    # already there: the view stays
    at = view.view_rect()
    choose("Load", first)
    choose("Load", last)
    here = view.view_rect()
    choose("Load", last)
    assert view.view_rect() == here and here.size().width() == pytest.approx(at.size().width(), rel=0.8)
    # a click in the diagram does not move it either
    view.fit()
    whole = view.view_rect()
    win._on_pick("element", e)
    assert view.view_rect() == whole
    # data has no place in the diagram
    code = win.project.objects["LineCode"][0]
    choose("LineCode", code)
    assert view.view_rect() == whole


def test_tool_icons_follow_the_theme(qapp, window):  # noqa: F811
    def ink(action) -> set[bool]:
        """Whether the pixels of the icon are light or dark."""
        img = action.icon().pixmap(26, 26).toImage()
        return {img.pixelColor(x, y).lightness() > 128 for x in range(img.width()) for y in range(img.height())
                if img.pixelColor(x, y).alpha() > 120}

    hints = qapp.styleHints()
    try:
        for scheme, light in ((Qt.ColorScheme.Dark, True), (Qt.ColorScheme.Light, False), (Qt.ColorScheme.Dark, True)):
            hints.setColorScheme(scheme)
            qapp.processEvents()
            for a in (window.act_select, window.act_pan, window.draw_actions["Line"], window.draw_actions["Transformer"]):
                assert ink(a) == {light}, (scheme, a.text())
    finally:
        hints.setColorScheme(Qt.ColorScheme.Unknown)                          # the one of Windows
