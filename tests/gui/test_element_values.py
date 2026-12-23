"""The Elements tab of the results, used with the mouse and the keyboard."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QLocale, QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

import mouse
from conftest import DAILY
from dssdraw.project.planner import SetProperty
from dssdraw.ui import table_dialog
from test_gestures import EMPTY, _key
from test_navigation import T, _bus_px, _open, window  # noqa: F401
from test_real_use import _middle
from test_symbols import _change, _sym_px
from test_table_dialog import clip  # noqa: F401

LEFT, NONE = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
ALL = "(all)"


@pytest.fixture
def panel(qtbot, window, case_copy):  # noqa: F811
    """The results of the IEEE 13 in their window, which was opened with nothing selected."""
    _open(qtbot, window, case_copy("ieee13"))
    _results(qtbot, window)
    return window.results.elements


def _results(qtbot, win) -> None:
    win.act_results.trigger()
    qtbot.waitUntil(lambda: win.results_dock.isVisible() and win.results.elements.values is not None, timeout=T)
    _tab(win)


def _tab(win):
    """A click on its tab."""
    tabs, e = win.results.tabs, win.results.elements
    QTest.mouseClick(tabs.tabBar(), LEFT, NONE, tabs.tabBar().tabRect(tabs.indexOf(e)).center())
    assert e.isVisible()
    return e


def _turn(box, text: str) -> None:
    """Choose in a closed combobox, with the arrows."""
    box.setFocus()
    QTest.keyClick(box, Qt.Key.Key_Home)
    for _k in range(box.count()):
        if box.currentText() == text:
            return
        QTest.keyClick(box, Qt.Key.Key_Down)
    raise AssertionError(f"{text}: only {[box.itemText(k) for k in range(box.count())]}")


def _click(e, name: str) -> None:
    """On the list."""
    index = e.names.index(e.names.stringList().index(name))
    e.list.scrollTo(index)
    QTest.mouseClick(e.list.viewport(), LEFT, NONE, e.list.visualRect(index).center())


def _title(e, title: str) -> None:
    """A click on the title of a column."""
    h, c = e.table.horizontalHeader(), _titles(e).index(title)
    QTest.mouseClick(h.viewport(), LEFT, NONE, QPoint(h.sectionViewportPosition(c) + 8, h.height() // 2))


def _titles(e) -> list[str]:
    m = e.table.model()
    return [m.headerData(c, Qt.Orientation.Horizontal) for c in range(m.columnCount())]


def _cells(e) -> list[list[str]]:
    m = e.table.model()
    return [[m.index(r, c).data() for c in range(m.columnCount())] for r in range(m.rowCount())]


def _shown(e) -> tuple[str, str, str, str]:
    """Class, element, quantity and terminal."""
    return (e.classes.currentText(), e.list.currentIndex().data(), e.quantity.currentText(),
            e.terminal.currentText() if e.terminal.isVisible() else "")


def test_a_class_an_element_a_quantity(qtbot, panel):
    e = panel
    # nothing was selected: what OpenDSS gives of all the elements, in one table
    assert _shown(e) == ("(all classes)", ALL, "Summary", "")
    assert _titles(e) == ["Element", "P (kW)", "Q (kvar)", "Losses (kW)", "|I| max (A)", "Loading (%)", "I2/I1 (%)"]
    rows = {r[0]: r[1:] for r in _cells(e)}
    assert len(rows) == 35 and rows["Line.650632"][3] == "591.7" and rows["Load.671"][0] == "1155.0" and rows["Load.671"][2] == ""
    assert [e.classes.itemText(k) for k in range(e.classes.count())] == [
        "(all classes)", "Bus", "Capacitor", "Line", "Load", "Transformer", "Vsource"]

    _turn(e.classes, "Line")
    assert _shown(e) == ("Line", ALL, "Summary", "") and e.names.stringList()[:3] == [ALL, "632633", "632645"]
    assert _titles(e)[0] == "Element" and [r[0] for r in _cells(e)] == e.names.stringList()[1:]
    _click(e, "650632")
    assert _shown(e) == ("Line", "650632", "Summary", "") and _titles(e)[0] == "P (kW)" and len(_cells(e)) == 1

    # the quantities, in groups: a click on the title of a group chooses nothing
    box, view = e.quantity, e.quantity.view()
    QTest.mouseClick(box, LEFT)
    QTest.qWait(QApplication.doubleClickInterval() + 50)
    at = lambda text: view.visualRect(box.model().index(box.findText(text), 0)).center()
    assert view.isVisible() and view.viewport().rect().contains(at("Losses (%)")) and view.viewport().rect().contains(at("Summary"))
    QTest.mouseMove(view.viewport(), at("Phase Voltage (kV)"))
    QTest.mouseMove(view.viewport(), at("Voltage"))
    QTest.mouseClick(view.viewport(), LEFT, NONE, at("Voltage"))
    assert view.isVisible() and _shown(e)[2] == "Summary"
    QTest.mouseMove(view.viewport(), at("Phase Voltage (pu)"))
    QTest.mouseClick(view.viewport(), LEFT, NONE, at("Phase Voltage (pu)"))
    assert not view.isVisible() and _shown(e) == ("Line", "650632", "Phase Voltage (pu)", "1: rg60")
    assert _titles(e) == ["VA", "VB", "VC", "VA (°)", "VB (°)", "VC (°)"]
    first, = _cells(e)
    assert first == ["1.0560", "1.0374", "1.0560", "0.0", "-120.0", "120.0"]

    # the other terminal, also for another quantity; not for the next element
    e.terminal.setFocus()
    QTest.keyClick(e.terminal, Qt.Key.Key_Down)
    assert _shown(e)[3] == "2: 632" and _cells(e)[0] != first
    _turn(e.quantity, "Active Power (kW)")
    assert _shown(e) == ("Line", "650632", "Active Power (kW)", "2: 632")
    assert _titles(e) == ["PA", "PB", "PC", "P total"] and _cells(e)[0][3].startswith("-")
    e.list.setFocus()
    QTest.keyClick(e.list, Qt.Key.Key_Down)
    assert _shown(e) == ("Line", "670671", "Active Power (kW)", "1: 670")
    # a line of one phase has no total, and losses have no terminal
    _click(e, "684611")
    assert _titles(e) == ["PC"]
    _turn(e.quantity, "Active Losses (kW)")
    assert _shown(e) == ("Line", "684611", "Active Losses (kW)", "") and _titles(e) == ["Total"]
    _click(e, "692675")
    assert _titles(e) == ["A", "B", "C", "Total"] and _cells(e)[0][3] == "4.162"


def test_what_was_chosen_stays(qtbot, window, panel):  # noqa: F811
    """The quantity wherever it exists, the element of each class, and everything after another solution."""
    win, e = window, panel
    _turn(e.classes, "Line")
    _click(e, "692675")
    _turn(e.quantity, "Losses (%)")
    _turn(e.classes, "Load")
    assert _shown(e) == ("Load", ALL, "Summary", "")                          # a load has no losses
    _click(e, "671")
    assert _shown(e) == ("Load", "671", "Phase Voltage (kV)", "")
    _turn(e.classes, "Bus")
    assert _shown(e) == ("Bus", ALL, "Phase Voltage (kV)", "") and _titles(e)[0] == "Bus" and len(_cells(e)) == 16
    _turn(e.classes, "Line")
    assert _shown(e) == ("Line", "692675", "Losses (%)", "")
    _turn(e.classes, "Load")
    assert _shown(e) == ("Load", "671", "Phase Voltage (kV)", "")
    _turn(e.quantity, "Active Power (kW)")
    assert _cells(e)[0][3] == "1155.0"
    # solved again with other values
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win._apply_edits("kW", [SetProperty("Load", "671", "kW", "900")], lambda ok, error: None)
        win.act_solve.trigger()
    qtbot.waitUntil(lambda: _cells(e)[0][3] == "900.0", timeout=T)
    assert _shown(e) == ("Load", "671", "Active Power (kW)", "")
    # it is gone: all of its class
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win._apply_edits("off", [SetProperty("Load", "671", "enabled", "no")], lambda ok, error: None)
        win.act_solve.trigger()
    qtbot.waitUntil(lambda: _shown(e) == ("Load", ALL, "Active Power (kW)", ""), timeout=T)
    assert "671" not in e.names.stringList()


def test_it_follows_the_drawing(qtbot, window, panel):  # noqa: F811
    win, e, view = window, panel, window.canvas
    win.results_dock.move(win.mapToGlobal(QPoint(700, 420)))
    _turn(e.quantity, "Phase Voltage (kV)")
    # (all classes) stays: only the element changes
    mouse.click(view, _middle(win, "Line.650632"))
    assert _shown(e) == ("(all classes)", "Line.650632", "Phase Voltage (kV)", "1: rg60")
    assert win.results.tabs.currentWidget() is e
    # a bus, and then the element of another class
    mouse.click(view, _bus_px(win, "671"))
    assert _shown(e) == ("Bus", "671", "Phase Voltage (kV)", "") and _titles(e)[:3] == ["VA", "VB", "VC"]
    mouse.click(view, _sym_px(win, "Load.671"))
    assert _shown(e) == ("Load", "671", "Phase Voltage (kV)", "")
    # several, and nothing: the last one stays
    mouse.click(view, _bus_px(win, "680"), mods=Qt.KeyboardModifier.ShiftModifier)
    assert _shown(e)[:2] == ("Load", "671")
    mouse.click(view, EMPTY)
    assert not win.canvas.selected_elems and _shown(e)[:2] == ("Load", "671")
    # closed, it shows the last one when it is opened again; with nothing selected, what it had
    win.results_dock.close()
    mouse.click(view, _middle(win, "Line.670671"))
    assert e.list.currentIndex().data() == "671"
    win.act_results.trigger()
    qtbot.waitUntil(lambda: _shown(e) == ("Line", "670671", "Phase Voltage (kV)", "1: 670"), timeout=T)
    win.results_dock.close()
    mouse.click(view, _bus_px(win, "680"))
    mouse.click(view, EMPTY)
    win.act_results.trigger()
    qtbot.waitUntil(lambda: win.results_dock.isVisible(), timeout=T)
    assert _shown(e)[:2] == ("Line", "670671")
    # an element without results changes nothing
    win._select_object("RegControl", "reg1")
    assert _shown(e)[:2] == ("Line", "670671")


def test_a_click_on_a_title_sorts(panel):
    e = panel
    _turn(e.classes, "Line")
    names = [r[0] for r in _cells(e)]
    h = e.table.horizontalHeader()
    assert h.sortIndicatorSection() == -1                                    # not by a column yet: by name
    column = lambda c: [r[c] for r in _cells(e)]
    _title(e, "I2/I1 (%)")
    up = column(6)
    values = [float(x) for x in up if x]
    assert values == sorted(values) and up[-1] == "" and "" not in up[:len(values)]                  # what has no value, last
    _title(e, "I2/I1 (%)")
    down = column(6)
    assert [float(x) for x in down if x] == values[::-1] and down[-1] == ""
    # the row of each element is whole, and the same columns stay sorted
    assert dict((r[0], r[1:]) for r in _cells(e))["650632"][3] == "591.7"
    order = column(0)
    e.show_values(e.values)
    assert column(0) == order != names
    # other columns: by name again
    _turn(e.quantity, "Current (A)")
    assert column(0) == names
    _title(e, "Element")
    _title(e, "Element")
    assert column(0) == names[::-1]


def test_copy(qtbot, window, panel, clip, monkeypatch):  # noqa: F811
    """As a spreadsheet of this Windows reads it: tabs, its decimal sign, and no commas between the thousands."""
    win, e = window, panel
    monkeypatch.setattr(table_dialog.QLocale, "system", staticmethod(lambda: QLocale(QLocale.Language.Portuguese, QLocale.Country.Brazil)))
    _turn(e.classes, "Line")
    _turn(e.quantity, "Phase Voltage (pu)")
    t, m = e.table, e.table.model()
    at = lambda r, c: t.visualRect(m.index(r, c)).center()
    QTest.mouseClick(t.viewport(), LEFT, NONE, at(0, 0))
    QTest.mouseClick(t.viewport(), LEFT, Qt.KeyboardModifier.ShiftModifier, at(1, 4))
    _key(win, Qt.Key.Key_C, at=t)
    assert clip.text() == "632633\t1,0143\t1,0289\t1,0042\t-2,5\n632645\t\t1,0289\t1,0042\t"
    # the right button, with the titles
    menu = t.copying.menu
    t.customContextMenuRequested.emit(at(0, 0))
    assert menu.isVisible() and [a.isEnabled() for a in menu.actions()] == [True, True]
    QTest.mouseClick(menu, LEFT, NONE, menu.actionGeometry(menu.actions()[1]).center())
    assert clip.text().splitlines()[0] == "Element\tVA\tVB\tVC\tVA (°)" and len(clip.text().splitlines()) == 3
    # all of it, and nothing
    _key(win, Qt.Key.Key_A, at=t)
    _key(win, Qt.Key.Key_C, at=t)
    assert len(clip.text().splitlines()) == m.rowCount() and "." not in clip.text()
    clip.setText("mine")
    t.clearSelection()
    _key(win, Qt.Key.Key_C, at=t)
    assert clip.text() == "mine"
    # the other tables of the window too: 1,234 is a number, and "1, 2" is not
    f = win.results.faults
    win.results.tabs.setCurrentWidget(f)
    from dssdraw.ui.results_panel import _fill, _Num

    _fill(f, [["b.2", _Num(12345.6, "{:,.1f}"), "1,234, 987"]])
    f.selectAll()
    _key(win, Qt.Key.Key_C, at=f)
    assert clip.text() == "b.2\t12345,6\t1,234, 987"


def test_docked_the_keys_are_those_of_the_table(qtbot, window, panel, clip):  # noqa: F811
    """Ctrl+C on the table does not copy what is selected on the drawing."""
    win, e = window, panel
    win.results_dock.set_docked(True)
    mouse.click(win.canvas, _sym_px(win, "Load.671"))
    assert _shown(e)[:2] == ("(all classes)", "Load.671")
    e.table.selectAll()
    _key(win, Qt.Key.Key_C, at=e.table)
    assert clip.text().startswith("1155") and win.act_copy.isEnabled()


def test_another_circuit(qtbot, window, panel, tmp_path):  # noqa: F811
    win, e = window, panel
    _turn(e.classes, "Line")
    _click(e, "650632")
    (tmp_path / "d.dss").write_bytes(DAILY)
    _open(qtbot, win, tmp_path / "d.dss")
    assert e.values is None and _cells(e) == [] and e.names.stringList() == []
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.act_solve.trigger()
    qtbot.waitUntil(lambda: e.values is not None, timeout=T)
    assert _shown(e) == ("(all classes)", ALL, "Summary", "") and e.names.stringList() == [ALL, "Line.l1", "Load.l", "Vsource.source"]
