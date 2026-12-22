"""Drawing with the pointer: preview, magnet, lines in sequence, no waiting for the engine."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest

import mouse
from test_navigation import T, _all_px, _bus_px, _near, _open, window  # noqa: F401
from test_symbols import _sym_px


def _key(win, key):
    """Press a drawing shortcut.  Qt delivers shortcuts only to the window in front; if
    another program holds the front, trigger the action the key is bound to."""
    win.activateWindow()
    win.canvas.setFocus()
    if QTest.qWaitForWindowActive(win, 1000):
        QTest.keyClick(win.canvas, key)
    if win.canvas.mode != "place" or win.draw_actions[win.placing].shortcut() != QKeySequence(key):
        action, = [a for a in win.canvas.actions() if a.shortcut() == QKeySequence(key)]
        action.trigger()
    assert win.canvas.mode == "place" and win.draw_actions[win.placing].isChecked()


def _settle(qtbot, win):
    qtbot.waitUntil(lambda: not win.tool.pending, timeout=T)


def _buses_of(win, name) -> tuple[str, ...]:
    m = win.project.model
    e = m.elem_index[name.lower()]
    return tuple(m.bus_names[j].lower() for j in m.elem_ends[e][:2])


def _ghost(win):
    return win.scene.ghost.shapes[0] if win.scene.ghost.shapes else None


def test_lines_in_sequence_without_waiting(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    n_lines = len(win.project.objects["Line"])
    before = _all_px(win)
    _key(win, Qt.Key.Key_L)
    assert win.placing == "Line" and view.mode == "place" and win.draw_actions["Line"].isChecked()

    # the magnet: 10 px away from the bus is on the bus
    start = _bus_px(win, "652")
    mouse.move(view, start + QPoint(-6, 8))
    assert _ghost(win).ring is not None and "652" in _ghost(win).label[0]
    mouse.click(view, start + QPoint(-6, 8))
    assert win.tool.first.bus == "652"

    # the line follows the pointer, from the bus itself
    points = [start + QPoint(60, 30), start + QPoint(130, 20), start + QPoint(200, 40)]
    mouse.move(view, points[0])
    (x1, y1, x2, y2), = _ghost(win).wires
    assert _near(view.mapFromScene(QPointF(x1, y1)), start) and _near(view.mapFromScene(QPointF(x2, y2)), points[0])
    assert _ghost(win).label[0] == "new bus" and len(_ghost(win).dots) == 1

    # three lines, each from the end of the previous one, before the engine answers any
    for p in points:
        mouse.click(view, p)
    assert len(win.tool.pending) == 3 == len(win.scene.provisional.shapes)
    assert len(win.project.objects["Line"]) == n_lines
    mouse.click(view, points[-1])                                 # a double click adds nothing
    assert len(win.tool.pending) == 3
    _settle(qtbot, win)
    assert not win.scene.provisional.shapes
    assert len(win.project.objects["Line"]) == n_lines + 3
    chain = [_buses_of(win, f"Line.line{k}") for k in (1, 2, 3)]
    assert chain[0][0] == "652" and [a[1] for a in chain[:2]] == [b[0] for b in chain[1:]]
    for (_a, b), p in zip(chain, points):
        assert _near(_bus_px(win, b), p)
    assert {b: q for b, q in _all_px(win).items() if b in before} == before     # nothing else moved

    # go on from the last bus, which exists now, to an existing one
    assert win.tool.first.bus == chain[2][1]
    mouse.click(view, _bus_px(win, "675") + QPoint(5, -5))
    _settle(qtbot, win)
    assert _buses_of(win, "Line.line4") == (chain[2][1], "675")

    # right click ends the sequence, once more leaves the tool; dragging with it only pans
    mouse.drag(view, QPoint(300, 200), QPoint(340, 220), mouse.RIGHT)
    assert win.tool.first is not None
    mouse.click(view, QPoint(300, 200), mouse.RIGHT)
    assert win.tool.first is None and win.placing == "Line"
    mouse.click(view, QPoint(300, 200), mouse.RIGHT)
    assert win.placing is None and view.mode == "select" and win.act_select.isChecked() and _ghost(win) is None
    # one undo per line
    for _ in range(4):
        with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
            win.ctl.undo()
    assert len(win.project.objects["Line"]) == n_lines and not win.project.layout


def test_drag_from_bus_to_bus(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    _key(win, Qt.Key.Key_L)
    a, b = _bus_px(win, "652"), _bus_px(win, "680")
    mouse.drag(view, a + QPoint(3, 3), b + QPoint(-4, 6))
    _settle(qtbot, win)
    assert _buses_of(win, "Line.line1") == ("652", "680")
    # in the middle of a sequence, dragging away from another bus starts there
    mouse.drag(view, _bus_px(win, "646"), _bus_px(win, "611"))
    _settle(qtbot, win)
    assert _buses_of(win, "Line.line2") == ("646", "611")
    QTest.keyClick(view, Qt.Key.Key_Return)
    assert win.tool.first is None and win.placing == "Line"

    # a transformer between two buses: the symbol is previewed in the middle; no sequence after it
    _key(win, Qt.Key.Key_T)
    mouse.click(view, _bus_px(win, "680"))
    end = _bus_px(win, "680") + QPoint(120, 0)
    mouse.move(view, end)
    assert _ghost(win).symbol is not None
    mouse.click(view, end)
    assert win.tool.first is None
    _settle(qtbot, win)
    buses = _buses_of(win, "Transformer.transformer1")
    assert buses[0] == "680" and _near(_bus_px(win, buses[1]), end)
    QTest.keyClick(view, Qt.Key.Key_Escape)
    assert win.placing is None and view.mode == "select"


@pytest.mark.parametrize("key,cls", [(Qt.Key.Key_O, "Load"), (Qt.Key.Key_G, "Generator"), (Qt.Key.Key_C, "Capacitor"),
                                     (Qt.Key.Key_R, "Reactor")])
def test_one_terminal_elements(qtbot, window, case_copy, key, cls):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    _key(win, key)
    assert win.placing == cls and win.draw_actions[cls].isChecked()
    name = cls.lower()

    # click a bus: the element appears where the preview showed it
    mouse.move(view, _bus_px(win, "680") + QPoint(6, 6))
    _k, x, y, _r, _a = _ghost(win).symbol
    shown = view.mapFromScene(QPointF(x, y))
    mouse.click(view, _bus_px(win, "680") + QPoint(6, 6))
    _settle(qtbot, win)
    assert _buses_of(win, f"{cls}.{name}1")[0] == "680" and _near(_sym_px(win, f"{cls}.{name}1"), shown)

    # press on a bus and drag: the symbol goes where the button is released
    a = _bus_px(win, "680")
    mouse.drag(view, a, a + QPoint(90, 35))
    _settle(qtbot, win)
    assert _buses_of(win, f"{cls}.{name}2")[0] == "680" and _near(_sym_px(win, f"{cls}.{name}2"), a + QPoint(90, 35))

    # empty space: a new bus with the element beside it
    p = a + QPoint(170, -40)
    mouse.click(view, p)
    _settle(qtbot, win)
    new = _buses_of(win, f"{cls}.{name}3")[0]
    assert _near(_bus_px(win, new), p) and not _near(_sym_px(win, f"{cls}.{name}3"), p, 8)


def test_refused_edits(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    lines, buses = len(win.project.objects["Line"]), win.project.model.n_buses
    said = []
    win.ctl.message.connect(lambda level, text: said.append((level, text)))
    _key(win, Qt.Key.Key_L)
    win.place_name.setText("650632")                              # this line exists already
    start = _bus_px(win, "652")
    for p in (start, start + QPoint(70, 20), start + QPoint(140, 20)):
        mouse.click(view, p)
    assert len(win.tool.pending) == 2
    _settle(qtbot, win)
    # neither the refused line nor the one that started from its new bus is there
    assert not win.scene.provisional.shapes and win.tool.first is None and win.placing == "Line"
    assert len(win.project.objects["Line"]) == lines and win.project.model.n_buses == buses
    assert not win.project.layout and [level for level, _ in said].count("error") >= 2
    # and drawing goes on
    mouse.click(view, start)
    mouse.click(view, start + QPoint(70, 20))
    _settle(qtbot, win)
    assert len(win.project.objects["Line"]) == lines + 1

    # typing letters elsewhere does not start a tool
    QTest.keyClick(view, Qt.Key.Key_Escape)
    win.place_name.setFocus()
    QTest.keyClicks(win.place_name, "tool")
    assert win.placing is None and win.place_name.text() == "tool"
