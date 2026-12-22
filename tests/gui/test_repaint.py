"""Qt repaints parts of the diagram (under the pointer, strips while panning): a part
must look exactly as when everything is painted."""

from __future__ import annotations

import numpy as np
from PyQt6.QtCore import QEvent, QObject, QPoint, QPointF, QRect
from PyQt6.QtGui import QImage, QRegion

import mouse
from dssdraw.ui.main_window import COLOR_FLOW, COLOR_LEVELS
from test_navigation import T, _bus_px, _open, window  # noqa: F401
from test_symbols import _change, _sym_px


def _pixels(img: QImage) -> np.ndarray:
    b = img.constBits()
    b.setsize(img.sizeInBytes())
    return np.frombuffer(b, np.uint8).reshape(img.height(), img.width(), 4)[:, :, :3].astype(int)


def _painted(view, img: QImage, rect: QRect) -> QImage:
    """``img`` after the viewport repaints ``rect`` of it."""
    view.viewport().render(img, rect.topLeft(), QRegion(rect))
    return img


def _wrong(view, rects) -> list[int]:
    """Pixels that repainting each rectangle over the finished picture changes.

    Qt rounds the smooth edge of a wide line differently when it is clipped (up to 46 of
    255, a pixel here and there); something missing or added differs by 200 or so."""
    vp = view.viewport()
    whole = _painted(view, QImage(vp.size(), QImage.Format.Format_RGB32), vp.rect())
    before = _pixels(whole).copy()
    assert (before != 255).any()                                   # there is a circuit in it
    out = []
    for r in rects:
        after = _pixels(_painted(view, whole.copy(), r))
        out.append(int((np.abs(after - before).max(axis=2) > 64).sum()))
    return out


def _around(view, points, half=22) -> list[QRect]:
    vp = view.viewport().rect()
    return [r for p in points if (r := QRect(p - QPoint(half, half), p + QPoint(half, half)).intersected(vp)).isValid()]


def test_a_repainted_part_matches_the_rest(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee8500"))
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.ctl.solve()
    net, rng, seen = win.scene.net, np.random.default_rng(1), set()
    for mode in (COLOR_LEVELS, COLOR_FLOW):
        win.color_mode.setCurrentIndex(mode)
        view.fit()
        for _ in range(6):                                         # from everything in view to a few symbols
            x, y = win.scene.px, win.scene.py
            a, b = view.mapToScene(QPoint(0, 0)), view.mapToScene(view.viewport().rect().bottomRight())
            inside = np.flatnonzero((x > a.x()) & (x < b.x()) & (y > a.y()) & (y < b.y()))
            points = [view.mapFromScene(QPointF(x[j], y[j])) for j in rng.choice(inside, 12).tolist()]
            assert max(_wrong(view, _around(view, points))) == 0, (mode, view.pixel(), net.on_screen)
            seen.add(net.on_screen)
            dense = view.mapFromScene(QPointF(x[inside[0]], y[inside[0]]))
            mouse.wheel(view, dense, 5)
    # the zooms went through all of it: bus markers, symbols, arrows, left out and drawn
    for k, what in ((0, "symbols"), (2, "buses"), (3, "arrows")):
        assert {key[k] for key in seen} == {True, False}, what


def test_wires_survive_a_repaint_far_from_their_symbol(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    p, bus = _sym_px(win, "Load.671"), _bus_px(win, "671")
    _change(qtbot, win, lambda: mouse.drag(view, p, p + QPoint(170, 90)))
    middle = (_sym_px(win, "Load.671") + bus) / 2
    points = [middle, bus, _sym_px(win, "Load.671"), _sym_px(win, "Transformer.reg2"), _bus_px(win, "650")]
    assert max(_wrong(view, _around(view, points, 12))) == 0

    # and the wire is there when its symbol is out of view
    view.pan_by(view.viewport().width() - middle.x() - 5, 0)
    assert _sym_px(win, "Load.671").x() > view.viewport().width() + 40
    vp = view.viewport()
    img = _pixels(_painted(view, QImage(vp.size(), QImage.Format.Format_RGB32), vp.rect()))
    x = vp.width() - 12
    b, s = _bus_px(win, "671"), _sym_px(win, "Load.671")
    y = round(b.y() + (s.y() - b.y()) * (x - b.x()) / (s.x() - b.x()))
    assert (img[y - 2:y + 3, x] < 200).any()


class _Paints(QObject):
    def __init__(self):
        super().__init__()
        self.areas = []

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Paint:
            self.areas.append(event.rect())
        return False


def test_panning_repaints_all_when_the_detail_changes(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee8500"))
    qtbot.wait(100)
    vp, net, paints = view.viewport(), win.scene.net, _Paints()
    vp.installEventFilter(paints)
    changes = 0
    mouse.wheel(view, vp.rect().center(), 6)
    qtbot.wait(50)
    for k in range(40):
        before = net.on_screen
        paints.areas.clear()
        view.pan_by(60 if k < 20 else -60, 25 if k < 20 else -25)
        qtbot.waitUntil(lambda: bool(paints.areas), timeout=T)
        qtbot.wait(5)
        if net.on_screen != before:
            changes += 1
            assert vp.rect() in paints.areas
    assert changes >= 2
    vp.removeEventFilter(paints)
