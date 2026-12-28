"""The properties window: opened with a double click or from the right-click menu,
floating by default, docked at the right side by choice."""

from __future__ import annotations

import threading

import pytest
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PyQt6.QtGui import QColor, QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QAbstractButton, QApplication, QComboBox, QMessageBox

import mouse
from dssdraw.ui import theme
from dssdraw.ui.main_window import MainWindow
from dssdraw.ui.property_panel import ALL, ATTRIBUTES, COL_NAME, COL_UNIT, COL_VALUE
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
    side = win.mapToGlobal(QPoint(win.width() - 6, win.height() // 2))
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


def _tab(win, k):
    """Click a tab of the window."""
    bar = win.props.tabs.tabBar()
    QTest.mouseClick(bar, mouse.LEFT, pos=bar.tabRect(k).center())
    assert win.props.tabs.currentIndex() == k


def _tabs(win) -> list[str]:
    t = win.props.tabs
    return [t.tabText(k) for k in range(t.count()) if t.isTabVisible(k)]


def _float(dock):
    """The button in the title bar of a docked window."""
    dock.findChild(QAbstractButton, "qt_dockwidget_floatbutton").click()


LOAD_MENU = ["Open", "Connection...", "Enabled", "Cut", "Copy", "Delete", "Duplicate", "Rotate R", "Rotate L", "Flip"]


def _menu(win) -> list[str]:
    return [a.text().replace("&", "") for a in win.menu.actions() if not a.isSeparator()]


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
        assert dock.windowTitle() == "Node: 671" and _tabs(win) == ["Node"]

    # nothing there: nothing selected, nothing to delete
    mouse.click(view, QPoint(15, 15))
    assert win.selected is None and win.selected_bus is None and win.props.current is None
    assert not win.act_delete.isEnabled() and not win.act_cut.isEnabled()
    win.editing.delete()
    assert win.ctl.edits_running == 0 and "bus goes away" in win.statusBar().currentMessage()

    # neither a double click on its title bar nor dropping it at a side docks it
    _title_bar(dock, QEvent.Type.NonClientAreaMouseButtonDblClick)
    assert dock.isFloating()
    assert not _drop_at_side(qtbot, win, dock)
    dock.setAllowedAreas(Qt.DockWidgetArea.AllDockWidgetAreas)
    assert _drop_at_side(qtbot, win, dock)                         # (Qt's own behaviour: the drop above was a real one)
    _float(dock)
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
    assert _menu(win) == LOAD_MENU and win.selected == ("Load", "671")
    assert not dock.isVisible()
    win.menu.actions()[0].trigger()
    win.menu.close()
    assert dock.isVisible()
    _shows(qtbot, win, "Load", "671")
    mouse.click(view, _line_px(win, "632", "645"), mouse.RIGHT)
    assert _menu(win) == LOAD_MENU + ["Split line"]
    win.menu.close()
    mouse.click(view, _bus_px(win, "645"), mouse.RIGHT)
    assert _menu(win) == ["Open", "Rotate R", "Rotate L", "Flip"] and win.selected_bus == "645"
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

    # while drawing it still ends the sequence, and quick clicks still draw
    dock.close()
    win.draw_actions["Line"].trigger()
    _double_click(view, _bus_px(win, "652"))
    assert win.tool.first is not None and not dock.isVisible()
    mouse.click(view, _bus_px(win, "680"), mouse.RIGHT)
    assert win.tool.first is None and win.menu is None
    win.use_mode("select")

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
    assert _menu(win) == ["Open", "Edit values...", "Cut", "Copy", "Delete", "Duplicate"]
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
    next(a for a in win.menu.actions() if a is win.act_delete).trigger()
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
    assert win.props_dock.windowTitle() == "Node: 645" and win.props.current == ("", "645")


def _cell(win, prop, winding=None):
    """The row and column of a value, and the table it is in."""
    for t in (win.props.table, win.props.terminals):
        for (r, c), cell in t.cells.items():
            if cell.info.name.lower() == prop.lower() and cell.winding == winding:
                return t, r, c
    raise AssertionError(f"no cell for {prop}")


def _type(win, prop, text, winding=None, key=Qt.Key.Key_Return):
    """Click the cell, type over it, and leave it with a key (None: leave the editor open)."""
    t, r, c = _cell(win, prop, winding)
    t.scrollToItem(t.item(r, c))
    QTest.mouseClick(t.viewport(), mouse.LEFT, pos=t.visualItemRect(t.item(r, c)).center())
    editor = t.editor
    if isinstance(editor, QComboBox):
        editor.setCurrentText(text)
    else:
        editor.setText("")
        QTest.keyClicks(editor, text)
    if key is not None:
        QTest.keyClick(editor, key)
        QApplication.processEvents()                                # the editor closes from the event queue


def _engine(win, prop, winding=None):
    """A value that came from the engine, not one just typed."""
    return None if win.props.pending or win.props._sent else win.props.value(prop, winding)


def _visible(win) -> list[str]:
    t = win.props.table
    return [t.item(r, COL_NAME).text() for r in range(t.rowCount()) if not t.isRowHidden(r)]


def _file(win) -> bytes:
    s = win.project.session
    return win.ctl.session_exec.submit(lambda: next(iter(s.buffers.values()))).result(timeout=20)


def _choose(qtbot, win, cls, name):
    win._select_object(cls, name)
    _shows(qtbot, win, cls, name)


def test_search_what_a_property_refers_to(qtbot, window, case_copy):  # noqa: F811
    """Any pieces of the name, and the ones that match are listed: for a line, the LineCodes that it can have."""
    win = window
    _open(qtbot, win, case_copy("ieee13"))
    _choose(qtbot, win, "Line", "650632")
    win.open_properties()
    _tab(win, ALL)
    qtbot.waitUntil(lambda: QApplication.activeWindow() is win.props_dock, timeout=T)       # (Qt says it is active before)
    t, r, c = _cell(win, "linecode")
    t.scrollToItem(t.item(r, c))
    at = t.visualItemRect(t.item(r, c)).center()
    QTest.mouseClick(t.viewport(), mouse.LEFT, pos=at)
    box = t.editor
    QTest.keyClicks(box, "60 tx")                                       # in the place of the one it had
    found = box.list.model()
    assert [found.index(k, 0).data() for k in range(found.rowCount())] == ["mtx601", "mtx602", "mtx606"]
    QTest.keyClicks(QApplication.activePopupWidget(), " 2")
    QTest.keyClick(QApplication.activePopupWidget(), Qt.Key.Key_Return)
    assert win.props.pending == [("linecode", "mtx602", None)] and t.currentRow() == r + 1 and t.editor is None     # like Enter
    QTest.mouseClick(t.viewport(), mouse.LEFT, pos=at)                  # and with the mouse
    box = t.editor
    QTest.mouseClick(box, mouse.LEFT, pos=QPoint(box.width() - 6, box.height() // 2))
    model = box.list.model()
    one = next(model.index(k, 0) for k in range(model.rowCount()) if model.index(k, 0).data() == "mtx606")
    assert box.list.currentIndex().data() == "mtx602" and model.rowCount() > 7
    box.list.scrollTo(one)
    QTest.mouseClick(box.list.viewport(), mouse.LEFT, pos=box.list.visualRect(one).center())
    assert win.props.pending == [("linecode", "mtx606", None)] and t.editor is None


def test_edit_in_the_window(qtbot, window, case_copy):  # noqa: F811
    win, view, dock = window, window.canvas, window.props_dock
    _open(qtbot, win, case_copy("ieee13"))
    _double_click(view, _sym_px(win, "Load.671"))
    _shows(qtbot, win, "Load", "671")
    props, t = win.props, win.props.table
    before = _file(win)

    # the data on the left, the connection on the right; only the values can be typed
    x = props.terminals
    assert [x.item(0, c).text() for c in range(3)] == ["1", "A B C", "671.1.2.3"]
    assert "bus1" not in [n.lower() for n in _visible(win)]
    _t, row, col = _cell(win, "kW")
    assert t.item(row, col).background().style() == Qt.BrushStyle.NoBrush
    for c in (COL_NAME, COL_UNIT):
        assert t.item(row, c).background().color() == QColor(theme.FACE)
        assert not t.item(row, c).flags() & Qt.ItemFlag.ItemIsEditable
    QTest.mouseClick(t.viewport(), mouse.LEFT, pos=t.visualItemRect(t.item(row, COL_NAME)).center())
    assert (t.currentRow(), t.currentColumn()) == (row, col) and "kW" in props.help.toPlainText()

    # Esc leaves the cell, not the window; Enter goes to the next value; nothing reaches the circuit
    _type(win, "kW", "999", key=Qt.Key.Key_Escape)
    assert dock.isVisible() and not props.pending
    old = props.value("kW")
    _type(win, "kW", "1200")
    assert props.value("kW") == "1200" and t.item(row, col).text() == "1200" and t.currentRow() == row + 1
    _type(win, "conn", "wye")
    _type(win, "kvar", "700")
    assert [e[:2] for e in props.pending] == [("kW", "1200"), ("conn", "wye"), ("kvar", "700")]
    assert _file(win) == before and win.project.revision == 0

    # Ctrl+Z takes back what was typed; typing the value it had is no change
    win.act_undo.trigger()
    assert [e[0] for e in props.pending] == ["kW", "conn"]
    _type(win, "conn", "delta")
    assert [e[0] for e in props.pending] == ["kW"]
    _type(win, "kvar", "700", key=None)                             # still open in its cell

    # OK: all of it in one step, and the window closes
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        QTest.mouseClick(props.ok_button, mouse.LEFT)
    qtbot.waitUntil(lambda: _engine(win, "kW") == "1200" and _engine(win, "kvar") == "700", timeout=T)
    assert not dock.isVisible() and win.selected == ("Load", "671")
    assert b"kW=1200 kvar=700" in _file(win)
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.act_undo.trigger()
    assert _file(win) == before
    qtbot.waitUntil(lambda: _engine(win, "kW") == old, timeout=T)

    # Cancel, Esc and the X of the window drop what was typed
    for leave in (lambda: QTest.mouseClick(props.cancel_button, mouse.LEFT),
                  lambda: QTest.keyClick(t, Qt.Key.Key_Escape), dock.close):
        win.open_properties()
        _type(win, "kW", "5")
        leave()
        assert not dock.isVisible() and not props.has_pending() and props.value("kW") == old
    assert _file(win) == before and not win.dirty

    # Enabled is a property like the others
    win.open_properties()
    assert props.enabled.isChecked()
    props.enabled.click()
    assert props.pending == [("enabled", "No", None)]
    props.enabled.click()
    assert not props.pending

    # the default column stands back, in the theme's secondary colour
    _tab(win, ALL)
    c = t.columnCount() - 1
    default = t.item(_cell(win, "kW")[1], c)
    assert t.horizontalHeaderItem(c).text() == "DEFAULT" and not t.isColumnHidden(c) and default.text() == "10"
    assert default.foreground().color() == QColor(theme.DISABLED)


def test_typed_values_are_not_lost(qtbot, window, case_copy, monkeypatch):  # noqa: F811
    """Going to another element, solving, saving and closing take the typed values first."""
    win, view, props = window, window.canvas, window.props
    master = case_copy("ieee13")
    _open(qtbot, win, master)
    _double_click(view, _sym_px(win, "Load.671"))
    _shows(qtbot, win, "Load", "671")

    # another element
    _type(win, "kW", "1111", key=None)
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        mouse.click(view, _sym_px(win, "Load.692"))
    _shows(qtbot, win, "Load", "692")
    assert b"kW=1111" in _file(win) and win.props_dock.isVisible() and not props.pending
    # a bus
    _type(win, "kW", "222")
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        mouse.click(view, _bus_px(win, "645"))
    assert b"kW=222 " in _file(win) and win.selected_bus == "645"

    # F2: the study has the typed value
    _choose(qtbot, win, "Load", "692")
    _type(win, "kW", "333")
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.act_solve.trigger()
    study = win.ctl.study
    assert float(win.ctl.study_exec.submit(study.call, "object_properties", "Load", "692").result(timeout=T)["values"][3]) == 333

    # save
    _type(win, "kW", "444")
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.act_save.trigger()
    qtbot.waitUntil(lambda: b"kW=444 " in master.read_bytes(), timeout=T)
    qtbot.waitUntil(lambda: not win.dirty, timeout=T)

    # closing asks, even when the edit has not reached the engine yet
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(1) or QMessageBox.StandardButton.Cancel)
    _type(win, "kW", "555", key=None)
    assert MainWindow._confirm_discard(win) is False and asked == [1]
    assert b"kW=555 " in _file(win) and win.dirty

    # the script editor is locked out while it has text of its own; the window says so
    assert not props.read_only


def test_refused_values_stay_in_the_window(qtbot, window, case_copy, monkeypatch):  # noqa: F811
    win, view, props = window, window.canvas, window.props
    _open(qtbot, win, case_copy("ieee13"))
    before = _file(win)
    _double_click(view, _sym_px(win, "Load.671"))
    _shows(qtbot, win, "Load", "671")
    _type(win, "kW", "1200")
    _type(win, "phases", "x")
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T):
        props.ok()
    qtbot.waitUntil(lambda: not props.status.isHidden(), timeout=T)
    assert win.props_dock.isVisible() and props.status.text() and _file(win) == before
    assert props.value("kW") == "1200" and props.value("phases") == "x" and props.table.isEnabled()

    # refused after the window went on: it comes back with the values
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T):
        mouse.click(view, _sym_px(win, "Load.692"))
    qtbot.waitUntil(lambda: props.current == ("Load", "671") and len(props.pending) == 2, timeout=T)
    assert win.selected == ("Load", "671") and not props.status.isHidden() and _file(win) == before

    # neither does the program close over them
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: pytest.fail("nothing to save"))
    assert MainWindow._confirm_discard(win) is False and len(props.pending) == 2

    # corrected, it goes in
    _type(win, "phases", "3")
    assert props.status.isHidden() and [e[0] for e in props.pending] == ["kW"]
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        props.ok()
    assert b"kW=1200" in _file(win)


def test_attributes_and_all_properties(qtbot, window, case_copy):  # noqa: F811
    win, props, t = window, window.props, window.props.table
    master = case_copy("ieee13")
    master.write_bytes(master.read_bytes().replace(b"New Load.692 ", b"New Load.692 vminpu=0.8 "))
    _open(qtbot, win, master)

    # the short list, in the order of ATPDraw; what the script sets is there even if the list does not have it
    _choose(qtbot, win, "Load", "671")
    win.open_properties()
    short = ["phases", "conn", "kV", "kW", "pf", "kvar", "model", "daily", "yearly", "status"]
    assert _tabs(win) == ["Attributes", "All properties"] and win.props_dock.windowTitle() == "Component: Load.671"
    assert _visible(win) == short and "11 of 42" in props.tabs.tabToolTip(ATTRIBUTES)
    assert [t.horizontalHeaderItem(c).text() for c in range(t.columnCount()) if not t.isColumnHidden(c)] == [
        "PROPERTY", "UNIT", "VALUE"]
    _choose(qtbot, win, "Load", "692")
    assert _visible(win) == short + ["Vminpu"] and "12 of 42" in props.tabs.tabToolTip(ATTRIBUTES)

    # all of them, and back; what was typed stays
    _type(win, "kW", "171")
    _tab(win, ALL)
    assert "42 of 42" in props.tabs.tabToolTip(ALL) and len(_visible(win)) == 41 and props.terminals.rowCount() == 1
    assert props.value("kW") == "171"
    _tab(win, ATTRIBUTES)
    assert props.value("kW") == "171" and _visible(win) == short + ["Vminpu"]
    props.discard()

    # a class without a list shows everything, with nothing to choose
    _choose(qtbot, win, "Spectrum", "defaultload")
    n = len(win.ctl.schema.cls("Spectrum").properties)
    assert len(_visible(win)) == n and _tabs(win) == ["Attributes", "Characteristic"]
    assert props.terminals.isHidden() and props.enabled.isHidden() and props.connection_button.isHidden()

    # the choice is kept
    _choose(qtbot, win, "Load", "671")
    _tab(win, ALL)
    for on in (True, False):
        w = MainWindow()
        qtbot.addWidget(w)
        assert w.props.show_all == on
        w.props.set_show_all(False)
        w.close()


TWO_WAYS = b"""clear
new circuit.w basekv=12.47
new transformer.one phases=3 windings=2 wdg=1 bus=sourcebus conn=delta kv=12.47 kva=500 wdg=2 bus=a conn=wye kv=0.48 kva=500
new transformer.two phases=3 windings=3 buses=[sourcebus b c] conns=[delta wye wye] kvs=[12.47 0.48 0.24] kvas=[500 500 500]
new load.one bus1=a.2 phases=1 kv=0.277 kw=5
new load.two bus1=b.3.1 phases=1 conn=delta kv=0.48 kw=5
new load.three bus1=c phases=1 kv=0.12 kw=5
"""


def test_windings_side_by_side(qtbot, window, tmp_path):  # noqa: F811
    win, props, t, x = window, window.props, window.props.table, window.props.terminals
    master = tmp_path / "w.dss"
    master.write_bytes(TWO_WAYS)
    _open(qtbot, win, master)

    def edit(prop, value, winding):
        win.open_properties()
        _type(win, prop, value, winding)
        with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
            props.ok()
        qtbot.waitUntil(lambda: _engine(win, prop, winding) == value, timeout=T)

    for name, n in (("one", 2), ("two", 3)):                       # written with wdg= and with lists
        _choose(qtbot, win, "Transformer", name)
        win.open_properties()
        _tab(win, ATTRIBUTES)
        assert [t.horizontalHeaderItem(COL_VALUE + k).text() for k in range(n)] == [f"WINDING {k + 1}" for k in range(n)]
        row = _cell(win, "XHL")[1]
        assert t.columnSpan(row, COL_VALUE) == n and t.columnSpan(_cell(win, "kV", 1)[1], COL_VALUE) == 1
        assert not {"wdg", "buses", "kVs", "kVAs", "conns"} & set(_visible(win))
        assert x.rowCount() == n and x.horizontalHeaderItem(0).text() == "WINDING"
        assert [props.value("kV", w) for w in (1, 2)] == ["12.47", "0.48"]
        old = [props.value("tap", w) for w in range(1, n + 1)]
        edit("tap", "1.025", 2)
        assert [props.value("tap", w) for w in range(1, n + 1)] == [old[0], "1.025", *old[2:]]
        first = props.value("bus", 1)
        edit("bus", f"new{name}.1.2.3.0", 2)
        assert props.value("bus", 1) == first and x.item(1, 1).text() == "A B C gnd"
        win.open_properties()
        _tab(win, ALL)
        assert "?" not in [props.value("Rneut", w) for w in range(1, n + 1)]
        # reading the windings one by one leaves the model as the script says
        assert win.ctl.session_exec.submit(win.project.session.check_consistency).result(timeout=T) == []

    # one winding at a time where the engine has no list
    edit("Rneut", "7", 1)
    assert props.value("Rneut", 1) == "7" and props.value("Rneut", 2) != "7"
    win.open_properties()
    _tab(win, ATTRIBUTES)
    assert "Rneut" in _visible(win)                                 # the script sets it now

    # the phases a connection uses, as written or as OpenDSS takes them
    for name, phases in (("one", "B"), ("two", "C A"), ("three", "A")):
        _choose(qtbot, win, "Load", name)
        assert x.item(0, 1).text() == phases


def test_solved_values_only_if_they_differ(qtbot, window, case_copy):  # noqa: F811
    win, dock, t = window, window.props_dock, window.props.table
    _open(qtbot, win, case_copy("ieee13"))
    _choose(qtbot, win, "Transformer", "reg1")
    win.open_properties()

    def column():
        c = next(c for c in range(t.columnCount()) if t.horizontalHeaderItem(c).text() == "SOLVED")
        return None if t.isColumnHidden(c) else c

    # the shortcuts work from the window (Qt delivers them only to the window in front)
    def press(key, mods, action, signal):
        dock.activateWindow()
        t.setFocus()
        in_front = QTest.qWaitForWindowActive(dock, 1000)
        with qtbot.waitSignal(signal, timeout=T):
            QTest.keyClick(t, key, mods) if in_front else action.trigger()

    assert column() is None
    press(Qt.Key.Key_F2, Qt.KeyboardModifier.NoModifier, win.act_solve, win.ctl.solved)
    qtbot.waitUntil(lambda: column() is not None, timeout=T)        # the regulator moved its tap
    row = _cell(win, "tap", 2)[1]
    assert t.item(row, column()).text().split(", ")[1] != win.props.value("tap", 2)
    assert t.item(_cell(win, "kV", 1)[1], column()).text() == "" and not t.horizontalScrollBar().isVisible()
    _choose(qtbot, win, "Load", "671")
    assert column() is None                                         # nothing to tell
    _type(win, "kW", "1200")
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.props.flush()
    qtbot.waitUntil(lambda: _engine(win, "kW") == "1200", timeout=T)
    press(Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier, win.act_undo, win.ctl.model_changed)
    qtbot.waitUntil(lambda: _engine(win, "kW") == "1155", timeout=T)


def test_the_columns_fit_what_they_show(qtbot, window, tmp_path):  # noqa: F811
    """Also the first time: the window gets its size as it opens, with the values already in it."""
    win, t = window, window.props.table
    f = tmp_path / "m.dss"
    f.write_text("clear\nnew circuit.x basekv=12.47\nnew load.a bus1=sourcebus kV=12.47 kW=250 pf=0.92\nsolve\n")
    _open(qtbot, win, f)
    win._select_object("Load", "a")
    qtbot.waitUntil(lambda: win.props.current == ("Load", "a") and t.rowCount() > 0, timeout=T)
    win.act_component.trigger()
    qtbot.waitUntil(win.props_dock.isVisible, timeout=T)

    def room() -> list[int]:
        """What is left in each column, beside its longest text."""
        fm = t.fontMetrics()
        return [t.columnWidth(c) - max(fm.horizontalAdvance(t.item(r, c).text()) for r in range(t.rowCount())) for c in range(3)]

    assert "kvar" in [t.item(r, 0).text() for r in range(t.rowCount())] and min(room()) > 6
    for width in (640, 500, 565):
        win.props_dock.resize(width, win.props_dock.height())
        qtbot.waitUntil(lambda: sum(t.columnWidth(c) for c in range(3)) == t.viewport().width(), timeout=T)
        assert min(room()) > 6, width


def test_docking_keeps_the_circuit_in_view(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    rightmost = max(win.project.model.bus_names, key=lambda b: _bus_px(win, b.lower()).x()).lower()
    win.open_properties()
    win.props.dock_button.click()
    width = view.width()
    qtbot.waitUntil(lambda: view.width() == view.viewport().width() + view.verticalScrollBar().width()
                    and 0 < _bus_px(win, rightmost).x() < view.viewport().width(), timeout=T)
    assert view.width() <= width
    # but a view the user chose does not change
    _float(win.props_dock)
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
    assert win.props.dock_button.isHidden()
    qtbot.waitUntil(lambda: win.center.width() < free - 300, timeout=T)              # it takes its side again
    QTest.keyClick(win.props.table, Qt.Key.Key_Escape)
    assert dock.isVisible()
    win.close()

    win = start()                                                  # docked, as it was left
    dock = win.props_dock
    assert not dock.isFloating() and dock.isVisible() and win.dockWidgetArea(dock) == right
    _float(dock)
    assert dock.isFloating() and dock.isVisible() and dock.geometry() == place
    assert win.props.dock_button.isVisible()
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

    settings.store().setValue("component/place", QRect(90_000, 90_000, 400, 400))
    win = start()
    win.open_properties()
    assert screen.intersects(win.props_dock.geometry())
    win.close()


@pytest.mark.parametrize("prop, text", [("kW", "44"), ("conn", "w")])
def test_new_values_from_the_engine_do_not_interrupt_typing(qtbot, window, case_copy, prop, text):  # noqa: F811
    """The answer to F2 arrives while a cell is being typed in: the editor goes on where it was."""
    win, props = window, window.props
    _open(qtbot, win, case_copy("ieee13"))
    _choose(qtbot, win, "Load", "671")
    _type(win, prop, text, key=None)
    old = props.table.editor
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.ctl.solve()
    qtbot.waitUntil(lambda: props._operating is not None, timeout=T)
    editor = props.table.editor
    assert editor is not None and editor is not old and props.current == ("Load", "671")
    QTest.keyClicks(editor, "4" if prop == "kW" else "ye")
    assert props.has_pending() and props.pending == [(prop, "444" if prop == "kW" else "wye", None)]
