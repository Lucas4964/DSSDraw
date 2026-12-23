"""Another name typed in the window of an element or of a bus."""

from __future__ import annotations

import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest

import mouse
from test_navigation import T, _bus_px, _open, window  # noqa: F401
from test_properties_window import _double_click, _file, _type
from test_symbols import _elem, _sym_px


def _type_name(field, text, enter=True):
    """Over the name that is there."""
    field.setFocus()
    field.selectAll()
    QTest.keyClicks(field, text)
    if enter:
        QTest.keyClick(field, Qt.Key.Key_Return)


def _shown(qtbot, win, cls, name):
    qtbot.waitUntil(lambda: win.props.current == (cls, name), timeout=T)
    assert win.props_dock.windowTitle() == (f"Component: {cls}.{name}" if cls else f"Node: {name}")


def _places(win) -> dict[str, tuple[float, float]]:
    """Where everything is on the drawing: buses, elements."""
    s, m = win.scene, win.project.model
    at = {b: (s.px[j], s.py[j]) for j, b in enumerate(m.bus_names)} | {n: s.symbol_pos(i) for i, n in enumerate(m.elem_names)}
    return {n.lower(): (round(float(x), 6), round(float(y), 6)) for n, (x, y) in at.items() if not np.isnan(x)}


def _tree(win) -> str:
    it = win.explorer.tree.currentItem()
    return it.text(0) if it else ""


def _done(qtbot, win, action):
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        action()


def test_another_name_for_an_element(qtbot, window, case_copy):  # noqa: F811
    win, view, props = window, window.canvas, window.props
    _open(qtbot, win, case_copy("ieee13"))
    before, places = _file(win), _places(win)
    _double_click(view, _sym_px(win, "Load.671"))
    _shown(qtbot, win, "Load", "671")
    assert props.name.text() == "671" and "IEEE13Nodeckt.dss:" in props.name.toolTip() and not props.name.isReadOnly()

    # it waits for OK, together with the values: one step
    _type(win, "kW", "1000")
    _type_name(props.name, "Big_one", enter=False)
    assert props.pending == [("kW", "1000", None), ("", "Big_one", None)] and _file(win) == before
    _done(qtbot, win, lambda: QTest.keyClick(props.name, Qt.Key.Key_Return))
    assert not win.props_dock.isVisible()
    text = _file(win)
    assert b"New Load.Big_one Bus1=671.1.2.3" in text and b"kW=1000" in text and b"Load.671 " not in text
    assert win.selected == ("Load", "big_one") and view.selected_elems == [_elem(win, "Load.big_one")] and _tree(win) == "big_one"
    now = _places(win)
    assert now.pop("load.big_one") == places.pop("load.671") and now == places
    qtbot.waitUntil(lambda: props.current == ("Load", "big_one") and props.name.text() == "big_one", timeout=T)

    # undo and redo take the selection along
    _done(qtbot, win, win.undo)
    assert _file(win) == before and win.selected == ("Load", "671") and _tree(win) == "671"
    assert view.selected_elems == [_elem(win, "Load.671")]
    _done(qtbot, win, win.act_redo.trigger)
    assert _file(win) == text and win.selected == ("Load", "big_one")


def test_another_name_for_a_bus(qtbot, window, case_copy):  # noqa: F811
    """The file of coordinates keeps the old name: the bus stays where it is all the same."""
    win, view, node = window, window.canvas, window.props.node
    _open(qtbot, win, case_copy("ieee13"))
    before, places, m = _file(win), _places(win), win.project.model
    ends = [[m.bus_names[j].lower() for j in e] for e in m.elem_ends]
    _double_click(view, _bus_px(win, "671"))
    _shown(qtbot, win, "", "671")
    qtbot.waitUntil(lambda: node.name.hasFocus() and node.name.selectedText() == "671", timeout=T)      # type, Enter: done
    QTest.keyClicks(node.name, "Main")
    _done(qtbot, win, lambda: QTest.keyClick(node.name, Qt.Key.Key_Return))
    assert not win.props_dock.isVisible() and win.selected_bus == "main"
    assert view.selected_buses == [win.project.model.bus_index["main"]]
    text = _file(win)
    assert b"671.1" not in text and b"Bus1=Main.1.2.3" in text and b"New Load.671 " in text and b"Line.671680" in text
    m, now = win.project.model, _places(win)
    assert [[m.bus_names[j].lower().replace("main", "671") for j in e] for e in m.elem_ends] == ends
    assert now.pop("main") == places["671"] and now == {k: v for k, v in places.items() if k != "671"}
    assert set(win.project.layout) == {"main"}                                              # only this one needs a place

    # it goes to the files, and comes back from them
    win.save()
    win.ctl.wait_for_edits()
    qtbot.waitUntil(lambda: not win.dirty, timeout=T)
    _open(qtbot, win, win.project.master)
    assert _places(win)["main"] == places["671"]
    assert b"\n671," in (win.project.master.parent / "IEEE13Node_BusXY.csv").read_bytes().replace(b" ", b"")


def test_undo_gives_a_bus_its_name_back(qtbot, window, case_copy):  # noqa: F811
    win, view, props = window, window.canvas, window.props
    _open(qtbot, win, case_copy("ieee13"))
    before, places = _file(win), _places(win)
    win.props_dock.set_docked(True)
    mouse.click(view, _bus_px(win, "680"))
    win.open_properties()
    _type_name(props.node.name, "end")
    _shown(qtbot, win, "", "end")
    assert win.props_dock.isVisible() and props.node.name.text() == "end" and not props.pending       # docked, it stays
    _done(qtbot, win, win.undo)
    assert _file(win) == before and _places(win) == places and not win.project.layout
    assert win.selected_bus == "680" and win.props_dock.windowTitle() == "Node: 680" and props.node.name.text() == "680"


def test_a_name_that_is_refused(qtbot, window, case_copy):  # noqa: F811
    win, view, props = window, window.canvas, window.props
    _open(qtbot, win, case_copy("ieee13"))
    before = _file(win)
    _double_click(view, _bus_px(win, "645"))
    _type_name(props.node.name, "646")
    qtbot.waitUntil(lambda: not props.status.isHidden(), timeout=T)
    assert "bus 646 already exists" in props.status.text() and win.props_dock.isVisible() and _file(win) == before
    assert props.node.name.text() == "646" and props.pending == [("", "646", None)] and props.node.name.hasFocus()

    # refused after the window went on: it comes back to this bus
    mouse.click(view, _sym_px(win, "Load.692"))
    assert win.selected == ("Load", "692")
    qtbot.waitUntil(lambda: win.selected_bus == "645", timeout=T)
    assert props.current == ("", "645") and props.pending == [("", "646", None)]
    assert props.node.name.text() == "646" and not props.status.isHidden()

    # Ctrl+Z in the drawing and Esc give up what was typed
    win.undo()
    assert not props.pending and props.node.name.text() == "645" and _file(win) == before
    _type_name(props.node.name, "x y", enter=False)
    QTest.keyClick(props.node.name, Qt.Key.Key_Escape)
    assert not win.props_dock.isVisible() and not props.pending and _file(win) == before

    # typed, and then a click on something else: the name goes in, and the window goes on
    _double_click(view, _sym_px(win, "Load.692"))
    _shown(qtbot, win, "Load", "692")
    _type_name(props.name, "small", enter=False)
    _done(qtbot, win, lambda: mouse.click(view, _bus_px(win, "645")))
    assert b"Load.small" in _file(win) and win.selected_bus == "645" and win.props_dock.windowTitle() == "Node: 645"
    assert not props.pending and props.status.isHidden()


def test_names_that_do_not_change(qtbot, window, case_copy):  # noqa: F811
    win, props = window, window.props
    _open(qtbot, win, case_copy("ieee13"))
    win.show_created("Vsource", "source")
    win.open_properties()
    _shown(qtbot, win, "Vsource", "source")
    assert props.name.isReadOnly() and "New Circuit" in props.name.toolTip()
    win.show_created("LoadShape", "default")
    _shown(qtbot, win, "LoadShape", "default")
    assert props.name.isReadOnly() and "comes with OpenDSS" in props.name.toolTip()

    # nor while the script has something that is not in the circuit yet
    win.show_created("Load", "671")
    _shown(qtbot, win, "Load", "671")
    assert not props.name.isReadOnly()
    props.set_read_only(True, "script")
    assert props.name.isReadOnly()
    props.set_read_only(False)
    assert not props.name.isReadOnly()


def test_a_name_that_would_change_the_circuit(qtbot, window, tmp_path):  # noqa: F811
    win, props = window, window.props
    master = tmp_path / "Master.dss"
    master.write_text("Clear\nNew Circuit.x\nNew Load.a1 bus1=sourcebus kW=5\nNew Load.b1 bus1=sourcebus kW=5\nBatchEdit Load.^a kW=7\n")
    _open(qtbot, win, master)
    before = _file(win)
    win.show_created("Load", "a1")
    win.open_properties()
    _shown(qtbot, win, "Load", "a1")
    _type_name(props.name, "z1")
    qtbot.waitUntil(lambda: not props.status.isHidden(), timeout=T)
    assert "Master.dss:5 chooses elements by their name: BatchEdit Load.^a" in props.status.text()
    assert _file(win) == before and win.selected == ("Load", "a1") and props.name.text() == "z1"
    _type_name(props.name, "a2")                                                            # the pattern finds this one too
    qtbot.waitUntil(lambda: win.selected == ("Load", "a2"), timeout=T)
    assert not win.props_dock.isVisible() and b"New Load.a2 " in _file(win)
