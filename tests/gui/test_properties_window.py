"""The properties window: opened with a double click or from the right-click menu,
floating by default, docked at the right side by choice."""

from __future__ import annotations

import threading

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLineEdit

import mouse
from dssdraw.ui.main_window import MainWindow
from dssdraw.ui.property_panel import COL_DEFAULT, COL_DEFINED, COL_OPERATING
from test_navigation import T, _bus_px, _near, _open, window  # noqa: F401
from test_symbols import _sym_px


def _double_click(view, pos):
    """What Windows sends: press, release, double click, release."""
    mouse.click(view, pos)
    vp = view.viewport()
    QApplication.sendEvent(vp, QMouseEvent(QEvent.Type.MouseButtonDblClick, QPointF(pos), QPointF(vp.mapToGlobal(pos)),
                                           mouse.LEFT, mouse.LEFT, mouse.NOMOD))
    mouse.release(view, pos)


def _title_bar(dock, kind, button=mouse.LEFT):
    p = QPoint(60, -12)
    QApplication.sendEvent(dock, QMouseEvent(kind, QPointF(p), QPointF(dock.mapToGlobal(p)), button, mouse.LEFT,
                                             mouse.NOMOD))


def _drop_at_side(qtbot, win, dock) -> bool:
    """Drag the window by its title bar to the right edge of the main window and drop it there."""
    _title_bar(dock, QEvent.Type.NonClientAreaMouseButtonPress)
    side = win.center.mapToGlobal(QPoint(win.center.width() - 6, win.center.height() // 2))
    for k in (60, 30, 0):
        dock.move(side - QPoint(60 + k, 0))
        qtbot.wait(30)
    _title_bar(dock, QEvent.Type.NonClientAreaMouseMove, Qt.MouseButton.NoButton)
    qtbot.wait(400)
    return not dock.isFloating()


def _shows(qtbot, win, cls, name):
    qtbot.waitUntil(lambda: win.props.current is not None and win.props.table.rowCount() > 0 and
                    (win.props.current[0].lower(), win.props.current[1].lower()) == (cls.lower(), name.lower()), timeout=T)


def _line_px(win, bus1, bus2):
    return _bus_px(win, bus1) * 0.35 + _bus_px(win, bus2) * 0.65


def _row(win, prop):
    t = win.props.table
    return next(r for r in range(t.rowCount()) if t.item(r, 0).text().split()[0].lower() == prop.lower())


def _menu(win) -> list[str]:
    return [a.text() for a in win.menu.actions() if not a.isSeparator()]


def test_double_click_opens_one_window(qtbot, window, case_copy):  # noqa: F811
    win, view, dock = window, window.canvas, window.props_dock
    _open(qtbot, win, case_copy("ieee13"))
    assert dock.isFloating() and not dock.isVisible()              # the default: out of the way

    # one click only selects
    mouse.click(view, _sym_px(win, "Load.671"))
    _shows(qtbot, win, "Load", "671")
    assert win.selected == ("Load", "671") and not dock.isVisible()

    # a double click opens it, also on what was selected already (a click there takes the next thing)
    for _ in range(2):
        _double_click(view, _sym_px(win, "Load.671"))
        assert dock.isVisible() and dock.isFloating() and win.selected == ("Load", "671")
    _shows(qtbot, win, "Load", "671")
    place = dock.geometry()

    # one click on another element shows it in the same window, in the same place
    mouse.click(view, _sym_px(win, "Transformer.sub"))
    _shows(qtbot, win, "Transformer", "sub")
    _double_click(view, _line_px(win, "632", "645"))
    _shows(qtbot, win, "Line", "632645")
    assert dock.geometry() == place

    # a bus has lines under it: selected or not, the double click is for the bus
    for _ in range(2):
        _double_click(view, _bus_px(win, "671"))
        assert win.selected is None and win.selected_bus.lower() == "671"
        assert win.props.title.text().lower() == "bus 671" and "kV base" in win.props.where.text()

    # nothing there: nothing selected, nothing to delete
    _double_click(view, QPoint(15, 15))
    assert win.selected is None and win.selected_bus is None and win.props.current is None
    lines = win.project.objects["Line"]
    win.delete_selected()
    assert win.project.objects["Line"] == lines

    # neither a double click on its title bar nor dropping it at a side docks it
    _title_bar(dock, QEvent.Type.NonClientAreaMouseButtonDblClick)
    assert dock.isFloating()
    assert not _drop_at_side(qtbot, win, dock)
    dock.setAllowedAreas(Qt.DockWidgetArea.AllDockWidgetAreas)
    assert _drop_at_side(qtbot, win, dock)                         # (Qt's own behaviour: the drop above was a real one)
    win.props.dock_button.click()
    assert dock.isFloating() and dock.allowedAreas() == Qt.DockWidgetArea.NoDockWidgetArea

    # Esc closes; it opens again where it was left
    dock.setGeometry(QRect(place.x() - 60, place.y() + 25, 400, 380))
    left = dock.geometry()
    QTest.keyClick(win.props.table, Qt.Key.Key_Escape)
    assert not dock.isVisible()
    _double_click(view, _sym_px(win, "Load.671"))
    assert dock.isVisible() and dock.geometry() == left


def test_right_click_menu(qtbot, window, case_copy):  # noqa: F811
    win, view, dock = window, window.canvas, window.props_dock
    _open(qtbot, win, case_copy("ieee13"))
    mouse.click(view, _sym_px(win, "Load.671"), mouse.RIGHT)
    assert _menu(win) == ["Properties", "Copy", "Delete"] and win.selected == ("Load", "671")
    assert not dock.isVisible()
    win.menu.actions()[0].trigger()
    win.menu.close()
    assert dock.isVisible()
    _shows(qtbot, win, "Load", "671")
    mouse.click(view, _line_px(win, "632", "645"), mouse.RIGHT)
    assert _menu(win) == ["Properties", "Copy", "Delete", "Split line"]
    win.menu.close()
    mouse.click(view, _bus_px(win, "645"), mouse.RIGHT)
    assert _menu(win) == ["Properties"] and win.selected_bus == "645"
    win.menu.close()
    win.menu = None

    # dragging with the right button pans, even when it comes back to where it started
    p = _sym_px(win, "Load.671")
    mouse.drag(view, p, p + QPoint(60, 20), mouse.RIGHT)
    assert win.menu is None and _near(_sym_px(win, "Load.671"), p + QPoint(60, 20))
    p = _sym_px(win, "Load.671")
    mouse.press(view, p, mouse.RIGHT)
    for q in (p + QPoint(40, 0), p):
        mouse.move(view, q, mouse.RIGHT)
    mouse.release(view, p, mouse.RIGHT)
    assert win.menu is None
    mouse.click(view, QPoint(15, 15), mouse.RIGHT)                 # empty space
    assert win.menu is None

    # while drawing it still ends the sequence, and quick clicks still draw
    dock.close()
    win.draw_actions["Line"].trigger()
    _double_click(view, _bus_px(win, "652"))
    assert win.tool.first is not None and not dock.isVisible()
    mouse.click(view, _bus_px(win, "680"), mouse.RIGHT)
    assert win.tool.first is None and win.menu is None
    win._use_mode("select")

    # a new element does not open the window
    win.draw_actions["Load"].trigger()
    mouse.click(view, _bus_px(win, "680"))
    qtbot.waitUntil(lambda: not win.tool.pending, timeout=T)
    assert win.selected == ("Load", "load1") and not dock.isVisible()


def test_explorer_opens_definitions(qtbot, window, case_copy):  # noqa: F811
    win, tree = window, window.explorer.tree
    _open(qtbot, win, case_copy("ieee13"))
    win.explorer.reveal("LineCode", "mtx601")
    rect = tree.visualItemRect(tree.currentItem())
    QTest.mouseClick(tree.viewport(), mouse.LEFT, pos=rect.center())            # the first of the two clicks
    assert not win.props_dock.isVisible()
    QTest.mouseDClick(tree.viewport(), mouse.LEFT, pos=rect.center())
    assert win.props_dock.isVisible()
    _shows(qtbot, win, "LineCode", "mtx601")
    tree.customContextMenuRequested.emit(rect.center())
    assert _menu(win) == ["Properties", "Copy", "Delete"]
    win.menu.close()


def test_delete_takes_what_was_clicked(qtbot, window, case_copy):  # noqa: F811
    """The menu acts on the clicked element even if the engine has not answered yet."""
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    mouse.click(view, _sym_px(win, "Load.692"))
    _shows(qtbot, win, "Load", "692")
    gate = threading.Event()
    win.ctl.session_exec.submit(gate.wait, 20)                     # the engine thread is busy
    mouse.click(view, _sym_px(win, "Load.671"), mouse.RIGHT)
    assert win.props.current == ("Load", "692")                    # the panel is still behind
    next(a for a in win.menu.actions() if a.text() == "Delete").trigger()
    win.menu.close()
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        gate.set()
    left = [n.lower() for n in win.project.objects["Load"]]
    assert "671" not in left and "692" in left
    assert win.selected is None and win.props.current is None

    # a late answer does not cover what was selected after it
    gate = threading.Event()
    win.ctl.session_exec.submit(gate.wait, 20)
    mouse.click(view, _sym_px(win, "Load.692"))
    mouse.click(view, _bus_px(win, "645"))
    gate.set()
    win.ctl.session_exec.submit(lambda: None).result(timeout=20)
    qtbot.wait(100)
    assert win.props.title.text() == "Bus 645" and win.props.current is None


def test_edit_in_the_window(qtbot, window, case_copy):  # noqa: F811
    win, view, dock = window, window.canvas, window.props_dock
    _open(qtbot, win, case_copy("ieee13"))
    _double_click(view, _sym_px(win, "Load.671"))
    _shows(qtbot, win, "Load", "671")
    t = win.props.table
    # the default column stands back, in the theme's secondary colour
    row = _row(win, "kW")
    default, defined = t.item(row, COL_DEFAULT), t.item(row, COL_DEFINED)
    assert default.foreground().color() == win.palette().color(win.palette().ColorRole.PlaceholderText)
    assert default.foreground().color() != t.palette().color(t.palette().ColorRole.Text)
    assert defined.foreground().style() == Qt.BrushStyle.NoBrush                     # the normal text colour

    old = defined.text()
    t.setCurrentCell(row, COL_DEFINED)
    t.editItem(defined)
    editor = t.findChild(QLineEdit)
    QTest.keyClick(editor, Qt.Key.Key_Escape)                      # leaves the cell, not the window
    assert dock.isVisible()
    t.editItem(t.item(row, COL_DEFINED))
    editor = [e for e in t.findChildren(QLineEdit) if e.isVisible()][-1]
    editor.setText("1200")
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        QTest.keyClick(editor, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: t.rowCount() > 0 and t.item(_row(win, "kW"), COL_DEFINED).text() == "1200", timeout=T)
    assert dock.isVisible() and win.selected == ("Load", "671")

    # the shortcuts work from the window (Qt delivers them only to the window in front)
    def press(key, mods, action, signal):
        dock.activateWindow()
        t.setFocus()
        in_front = QTest.qWaitForWindowActive(dock, 1000)
        with qtbot.waitSignal(signal, timeout=T):
            QTest.keyClick(t, key, mods) if in_front else action.trigger()

    press(Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier, win.act_undo, win.ctl.model_changed)
    qtbot.waitUntil(lambda: t.rowCount() > 0 and t.item(_row(win, "kW"), COL_DEFINED).text() == old, timeout=T)
    assert t.isColumnHidden(COL_OPERATING)
    press(Qt.Key.Key_F5, Qt.KeyboardModifier.NoModifier, win.act_solve, win.ctl.solved)
    qtbot.waitUntil(lambda: not t.isColumnHidden(COL_OPERATING), timeout=T)          # operating values at once


def test_docking_keeps_the_circuit_in_view(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    rightmost = max(win.project.model.bus_names, key=lambda b: _bus_px(win, b.lower()).x()).lower()
    win.open_properties()
    win.props.dock_button.click()
    width = view.width()
    qtbot.waitUntil(lambda: view.width() == view.viewport().width() + 2 * view.frameWidth()
                    and 0 < _bus_px(win, rightmost).x() < view.viewport().width(), timeout=T)
    assert view.width() <= width
    # but a view the user chose does not change
    win.props.dock_button.click()
    qtbot.wait(400)
    view.pan_by(40, 25)
    zoom, at = view.pixel(), view.mapToScene(QPoint(0, 0))
    win.props.dock_button.click()
    qtbot.wait(400)
    assert view.pixel() == zoom
    now = view.mapToScene(QPoint(0, 0))
    assert abs(now.x() - at.x()) <= 2 * zoom and abs(now.y() - at.y()) <= 2 * zoom


def test_dock_choice_is_remembered(qtbot, case_copy):
    def start() -> MainWindow:
        w = MainWindow()
        qtbot.addWidget(w)
        w.resize(1400, 900)
        w.show()
        qtbot.waitExposed(w)
        return w

    win = start()
    dock, right = win.props_dock, Qt.DockWidgetArea.RightDockWidgetArea
    free = win.center.width()
    win.open_properties()
    screen = win.screen().availableGeometry()
    assert screen.intersects(dock.geometry()) and dock.geometry().center().x() > win.geometry().center().x()
    place = QRect(screen.x() + 140, screen.y() + 120, 420, 400)
    dock.setGeometry(place)
    win.props.dock_button.click()
    assert not dock.isFloating() and dock.isVisible() and win.dockWidgetArea(dock) == right
    assert win.props.dock_button.text() == "Float"
    qtbot.waitUntil(lambda: win.center.width() < free - 300, timeout=T)              # it takes its side again
    QTest.keyClick(win.props.table, Qt.Key.Key_Escape)
    assert dock.isVisible()
    win.close()

    win = start()                                                  # docked, as it was left
    dock = win.props_dock
    assert not dock.isFloating() and dock.isVisible() and win.dockWidgetArea(dock) == right
    win.props.dock_button.click()
    assert dock.isFloating() and dock.isVisible() and dock.geometry() == place
    assert win.props.dock_button.text() == "Dock on the right"
    moved = place.translated(35, 20)
    dock.setGeometry(moved)
    win.close()

    win = start()
    dock = win.props_dock
    assert dock.isFloating() and not dock.isVisible()
    win.open_properties()
    assert dock.geometry() == moved
    win.close()

    # a place on a screen that is gone: back to the first place
    from dssdraw.ui import settings

    settings.store().setValue("properties/geometry", QRect(90_000, 90_000, 400, 400))
    win = start()
    win.open_properties()
    assert screen.intersects(win.props_dock.geometry())
    win.close()
