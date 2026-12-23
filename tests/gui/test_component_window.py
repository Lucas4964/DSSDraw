"""The component window for more than one element: a group (Open Group of ATPDraw), a bus, and the
curve of an object."""

from __future__ import annotations

from itertools import permutations

import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QDialog, QTextBrowser

import mouse
from dssdraw.ui import theme
from dssdraw.ui.property_grid import HINT
from dssdraw.ui.property_panel import CHARACTERISTIC, Mixed, in_common
from dssdraw.ui.table_dialog import TableDialog
from test_navigation import T, _bus_px, _open, window  # noqa: F401
from test_properties_window import _cell, _choose, _double_click, _file, _shows, _tab, _tabs, _type, _visible
from test_symbols import _sym_px

SHIFT = Qt.KeyboardModifier.ShiftModifier


def _pick(win, *names):
    """Click the first, and the others with Shift."""
    for k, n in enumerate(names):
        mouse.click(win.canvas, _sym_px(win, n), mods=SHIFT if k else mouse.NOMOD)


def _group(qtbot, win, cls, *names):
    qtbot.waitUntil(lambda: win.props.current == (cls, names), timeout=T)


def _values(win, prop, *loads) -> list[str]:
    s = win.ctl.session
    return [win.ctl.session_exec.submit(s.property_value, "Load", n, prop).result(30) for n in loads]


def _ok(qtbot, win):
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        QTest.mouseClick(win.props.ok_button, mouse.LEFT)


def test_a_group_takes_common_values(qtbot, window, case_copy):  # noqa: F811
    win, view, props, t = window, window.canvas, window.props, window.props.table
    _open(qtbot, win, case_copy("ieee13"))
    names = ("634a", "634b", "634c")
    _pick(win, *("Load." + n for n in names))
    assert win.group == ("Load", names) and props.current is None                 # not read while nobody looks

    # a double click on any of them opens the group, and it stays selected
    _double_click(view, _sym_px(win, "Load.634b"))
    _group(qtbot, win, "Load", *names)
    assert win.props_dock.isVisible() and win.props_dock.windowTitle() == "Group: 3 elements"
    assert len(view.selected_elems) == 3 and win.selected is None
    assert _tabs(win) == ["Attributes", "All properties"] and props.classes.currentText() == "Load (3)"
    assert [props.members.item(k).text() for k in range(props.members.count())] == list(names)
    assert not props.terminals.isVisible() and not props.name.isVisible() and not props.connection_button.isVisible()

    # what they have in common, and in grey what they do not
    row, col = _cell(win, "kW")[1:]
    assert t.item(row, col).text() == "" and t.item(row, col).data(HINT) == "160, 120"
    assert props.value("phases") == "1" and props.value("kV") == "0.277" and "bus1" not in _visible(win)

    # a value goes to all of them, in one step
    before, old = _file(win), _values(win, "kW", *names)
    _type(win, "kW", "100")
    _type(win, "model", "2")
    _ok(qtbot, win)
    assert not win.props_dock.isVisible() and _values(win, "kW", *names) == ["100"] * 3
    assert _values(win, "model", *names) == ["2"] * 3 and len(view.selected_elems) == 3
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.act_undo.trigger()
    assert _values(win, "kW", *names) == old and _file(win) == before

    # one click takes only the element under it
    mouse.click(view, _sym_px(win, "Load.634b"))
    assert win.selected == ("Load", "634b") and win.group is None


def test_a_group_of_several_classes(qtbot, window, case_copy):  # noqa: F811
    win, view, props = window, window.canvas, window.props
    _open(qtbot, win, case_copy("ieee13"))
    _pick(win, "Load.675a", "Capacitor.cap1", "Load.675b", "Load.671")
    mouse.click(view, _sym_px(win, "Load.671"), mouse.RIGHT)
    win.menu.actions()[0].trigger()                                              # Open
    win.menu.close()
    _group(qtbot, win, "Load", "675a", "675b", "671")                            # the class with more of them
    assert [props.classes.itemText(k) for k in range(props.classes.count())] == ["Load (3)", "Capacitor (1)"]
    assert win.props_dock.windowTitle() == "Group: 4 elements"

    # going to the other class takes what was typed; the window stays with the class that was chosen
    _type(win, "kW", "200", key=None)
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        props.class_chosen.emit("Capacitor")
    _group(qtbot, win, "Capacitor", "cap1")
    assert _values(win, "kW", "675a", "675b", "671") == ["200"] * 3
    assert props.value("kvar").strip("[ ]") == "600" and props.classes.currentText() == "Capacitor (1)"

    # Enabled: some of them
    win.ctl.console("Disable Load.671", lambda _r: None)
    qtbot.waitUntil(lambda: not win.project.model.elem_enabled.all(), timeout=T)
    props.class_chosen.emit("Load")
    _group(qtbot, win, "Load", "675a", "675b", "671")
    assert props.enabled.checkState() == Qt.CheckState.PartiallyChecked
    QTest.mouseClick(props.enabled, mouse.LEFT, pos=QPoint(6, props.enabled.height() // 2))
    assert props.pending == [("enabled", "Yes", None)]
    _ok(qtbot, win)
    assert win.project.model.elem_enabled.all()

    # only buses: nothing to fill in
    view.select_group([0, 1], [])
    win.open_properties()
    assert props.current is None and "Only buses" in props.empty.text() and _tabs(win) == ["Attributes"]


def test_a_group_refuses_wrong_values(qtbot, window, case_copy):  # noqa: F811
    win, view, props = window, window.canvas, window.props
    _open(qtbot, win, case_copy("ieee13"))
    names = ("634a", "634b")
    _pick(win, "Load.634a", "Load.634b")
    _double_click(view, _sym_px(win, "Load.634a"))
    _group(qtbot, win, "Load", *names)
    before = _file(win)
    _type(win, "phases", "x")
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T):
        props.ok()
    qtbot.waitUntil(lambda: not props.status.isHidden(), timeout=T)
    assert win.props_dock.isVisible() and _file(win) == before and props.pending == [("phases", "x", None)]

    # refused after another element was clicked: the group comes back with the value
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T):
        mouse.click(view, _sym_px(win, "Load.692"))
    qtbot.waitUntil(lambda: props.current == ("Load", names) and len(props.pending) == 1, timeout=T)
    assert len(view.selected_elems) == 2 and not props.status.isHidden() and _file(win) == before
    props.cancel()

    # deleting one of them leaves the other, alone
    win._apply_edits("x", [], lambda *_: None)
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        win.ctl.edit("delete", lambda ops: (ops.delete(["Load.634a"]), None, None))
    qtbot.waitUntil(lambda: win.selected == ("Load", "634b") and win.group is None, timeout=T)


def test_a_large_group(qtbot, window, case_copy):  # noqa: F811
    """Hundreds of elements: more than the pipe to the engine holds at once."""
    win, props = window, window.props
    _open(qtbot, win, case_copy("ieee123"))
    win.act_select_all.trigger()
    win.open_properties()
    qtbot.waitUntil(lambda: win.group is not None and props.current == win.group, timeout=T)
    assert win.group[0] == "Line" and len(win.group[1]) > 100 and props.members.count() == len(win.group[1])
    # typed values of what is deleted are not sent
    props.set_value("units", "km")
    asked = []
    win.ctl.delete_objects = lambda objects, *_a: asked.append(len(objects))
    win.editing.delete()
    assert not props.pending and asked == [len(win.canvas.selected_elems)] and win.ctl.edits_running == 0


def test_what_a_group_has_in_common():
    def obj(kv, kw, *taps):
        return {"names": ["kV", "kW"], "values": [kv, kw], "windings": {"tap": list(taps)}}

    got = in_common([obj("4.16", "10", "1", "1.05"), obj("4.16", "20", "1", "1"), obj("4.16", "10", "1", "1", "1")])
    assert got["names"] == ["kV", "kW"] and got["values"] == ["4.16", ""]
    assert isinstance(got["values"][1], Mixed) and got["values"][1].seen == ("10", "20")
    assert got["windings"]["tap"][0] == "1" and got["windings"]["tap"][1].seen == ("1.05", "1") and len(got["windings"]["tap"]) == 2


def test_no_is_a_change_where_they_differ(qtbot, window, case_copy):  # noqa: F811
    """"No" for a group of a switch and a line is not the same as leaving it."""
    win, props = window, window.props
    _open(qtbot, win, case_copy("ieee13"))
    m = win.project.model
    win.canvas.select_group([], [m.elem_index["line.671692"], m.elem_index["line.650632"]])
    win.open_properties()
    _group(qtbot, win, "Line", "671692", "650632")
    t, r, c = _cell(win, "Switch")
    assert t.item(r, c).text() == ""
    props.set_value("Switch", "")
    assert not props.pending
    props.set_value("Switch", "No")
    assert props.pending == [("Switch", "No", None)] and t.item(r, c).text() == "No"
    props.cancel()


def test_the_window_of_a_bus(qtbot, window, case_copy):  # noqa: F811
    win, view, node = window, window.canvas, window.props.node
    _open(qtbot, win, case_copy("ieee13"))
    _double_click(view, _bus_px(win, "684"))
    assert win.props_dock.windowTitle() == "Node: 684" and node.isVisible() and win.selected_bus == "684"
    assert node.name.text() == "684" and node.base.text() == "4.16 kV between lines"

    def rows(t):
        return [[t.item(r, c).text() for c in range(t.columnCount())] for r in range(t.rowCount())]

    assert rows(node.volts) == [["1", "A", "", ""], ["3", "C", "", ""]]
    assert rows(node.elements) == [["Line.671684", "2", "A C"], ["Line.684611", "1", "C"], ["Line.684652", "1", "A"]]

    # after Solve, the voltage of each node
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.act_solve.trigger()
    j = win.project.model.bus_index["684"]
    pu = [float(r[2]) for r in rows(node.volts)]
    assert min(pu) == pytest.approx(win.vmin[j], abs=1e-4) and max(pu) == pytest.approx(win.vmax[j], abs=1e-4)
    assert [float(r[3]) for r in rows(node.volts)] == pytest.approx([v * 4.16 / 3 ** 0.5 for v in pu], rel=1e-3)

    # an element of the list opens in the same window
    at = node.elements.visualItemRect(node.elements.item(0, 0)).center()
    QTest.mouseClick(node.elements.viewport(), mouse.LEFT, pos=at)
    QTest.mouseDClick(node.elements.viewport(), mouse.LEFT, pos=at)
    assert win.selected == ("Line", "671684")
    qtbot.waitUntil(lambda: win.props_dock.windowTitle() == "Component: Line.671684", timeout=T)


def test_the_curve_of_an_object(qtbot, window, tmp_path):  # noqa: F811
    win, props = window, window.props
    master = tmp_path / "Master.dss"
    master.write_text("Clear\nNew Circuit.x\nNew LoadShape.day npts=3 interval=1 mult=(0.5 1 0.7)\n"
                      "New LineCode.c nphases=2 rmatrix=(1 | 0.2 1) xmatrix=(2 | 0.5 2)\nNew Load.l bus1=sourcebus\n")
    _open(qtbot, win, master)
    _choose(qtbot, win, "LoadShape", "day")
    win.open_properties()
    assert _tabs(win) == ["Attributes", "All properties", "Characteristic"] and props.curve.table is None
    _tab(win, CHARACTERISTIC)
    qtbot.waitUntil(lambda: props.curve.table is not None, timeout=T)
    view, = props.curve.views
    assert view.grid.rowCount() == 3 and view.grid.text(1, 1) == "1" and list(props.curve.plot.ys[0]) == [0.5, 1, 0.7]
    view.doubleClicked.emit(view.grid.index(0, 1))                                # to edit it
    qtbot.waitUntil(lambda: bool(win.findChildren(TableDialog)), timeout=T)
    d, = win.findChildren(TableDialog)
    d.view.grid.setData(d.view.grid.index(0, 1), "0.6")
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        d.save()
    qtbot.waitUntil(lambda: props.curve.views[0].grid.text(0, 1) == "0.6", timeout=T)      # shown here at once

    # the tab stays for the next one that has a curve; one without it shows its data
    _choose(qtbot, win, "Load", "l")
    assert _tabs(win) == ["Attributes", "All properties"]
    _choose(qtbot, win, "LineCode", "c")
    qtbot.waitUntil(lambda: len(props.curve.views) >= 2, timeout=T)
    assert props.tabs.currentIndex() == CHARACTERISTIC and props.curve.views[0].grid.text(0, 1) == "0.2"


def _whole(win) -> bool:
    """The tabs as they are drawn: a line at both ends of each one, and nothing over them."""
    tabs, bar = win.props.tabs, win.props.tabs.tabBar()
    rects = [bar.tabRect(k) for k in range(bar.count()) if bar.isTabVisible(k)]
    img, y = tabs.grab().toImage(), bar.y() + bar.height() // 2
    return all(img.pixelColor(bar.x() + x, y) == QColor(theme.LINE) for x in [rects[0].left()] + [r.right() for r in rects])


def test_no_tab_is_cut(qtbot, window, case_copy):  # noqa: F811
    """What is clicked fills the window also while it is closed, and each thing has its own tabs."""
    win, view, props, dock = window, window.canvas, window.props, window.props_dock
    _open(qtbot, win, case_copy("ieee13"))
    load = _sym_px(win, "Load.671")
    _double_click(view, load)
    _shows(qtbot, win, "Load", "671")
    assert _tabs(win) == ["Attributes", "All properties"] and _whole(win)

    # OK, a click on a bus, one on the load, and later the double click that opens it
    QTest.mouseClick(props.ok_button, mouse.LEFT)
    mouse.click(view, _bus_px(win, "632"))
    assert props.is_node and not dock.isVisible()
    mouse.click(view, load)
    _shows(qtbot, win, "Load", "671")
    _double_click(view, load)
    assert dock.isVisible() and _tabs(win) == ["Attributes", "All properties"] and _whole(win)

    # whatever was clicked before it: two tabs, three, or only one
    kinds = [("Load", "671"), ("LineCode", "mtx601"), ("GrowthShape", "default"), ("bus", 3), ("", -1)]

    def select(kind, which):
        win._on_pick(kind, which) if isinstance(which, int) else _choose(qtbot, win, kind, which)

    for before, now in permutations(kinds, 2):
        for steps in ((now,), (before, now)):
            dock.close()
            for what in steps:
                select(*what)
            win.open_properties()
            assert _whole(win), (before, now)


def test_help(qtbot, window, case_copy):  # noqa: F811
    win = window
    _open(qtbot, win, case_copy("ieee13"))

    def text(button) -> tuple[str, str]:
        QTest.mouseClick(button, mouse.LEFT)
        d = next(w for w in win.findChildren(QDialog) if w.isVisible() and w.windowTitle().startswith("Help"))
        got = d.windowTitle(), d.findChild(QTextBrowser).toPlainText()
        d.close()
        return got

    _choose(qtbot, win, "Load", "671")
    win.open_properties()
    title, body = text(win.props.help_button)
    assert title == "Help: Load" and body.count("\n") > 60 and "kvar:" in body
    win._on_pick("bus", 2)
    assert text(win.props.help_button)[0] == "Help: Node"
    win._on_pick("", -1)
    assert text(win.props.help_button)[0] == "Help: Component"
