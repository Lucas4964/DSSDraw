"""Every element is an object of its own on the diagram: picked, moved, stored."""

from __future__ import annotations

import json

import numpy as np
import pytest
from PyQt6.QtCore import QPoint, QPointF, Qt

import mouse
from dssdraw.model.circuit import LINE, NO_ROLE, CircuitModel
from dssdraw.viz.scene import CircuitScene
from dssdraw.viz.symbols import SYMBOLS, symbol_kinds
from test_navigation import T, _bus_px, _near, _open, window  # noqa: F401


def _elem(win, name) -> int:
    return win.project.model.elem_index[name.lower()]


def _sym_px(win, name) -> QPoint:
    return win.canvas.mapFromScene(QPointF(*win.scene.symbol_pos(_elem(win, name))))


def _change(qtbot, win, fn):
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        fn()


def _sources(master) -> dict:
    return {p.name: p.read_bytes() for p in master.parent.rglob("*") if p.suffix.lower() == ".dss"}


def test_select_and_move_elements(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    master = case_copy("ieee13")
    before = _sources(master)
    _open(qtbot, win, master)
    original = win.project.session.overlay()
    picked = []
    view.picked.connect(lambda kind, i: picked.append((kind, i)))
    shift = QPoint(45, -30)
    names = ("Load.671", "Vsource.source", "Transformer.sub", "Capacitor.cap1", "Transformer.Reg1", "Transformer.Reg2",
             "Transformer.Reg3", "RegControl.reg2")
    for name in names:
        p = _sym_px(win, name)
        mouse.move(view, p)
        assert win.status.hint.text().startswith(win.project.model.elem_names[_elem(win, name)])      # what a click will take
        mouse.click(view, p)
        assert picked[-1] == ("element", _elem(win, name)), name
        assert view.selected_elems == [_elem(win, name)] and not view.selected_buses
        buses = {b.lower(): _bus_px(win, b.lower()) for b in win.project.model.bus_names}
        _change(qtbot, win, lambda: mouse.drag(view, p, p + shift))
        assert _near(_sym_px(win, name), p + shift), name
        assert all(_near(_bus_px(win, b), q) for b, q in buses.items())   # the buses stay
        assert view.selected_elems == [_elem(win, name)]                  # and it is still selected
        assert name.lower() in win.project.layout
        _change(qtbot, win, win.ctl.undo)
        assert _near(_sym_px(win, name), p) and not win.project.layout
        _change(qtbot, win, win.ctl.redo)
        assert _near(_sym_px(win, name), p + shift)
        _change(qtbot, win, win.ctl.undo)

    # a line is selected on the line itself, a bus on its marker
    a, b = _bus_px(win, "632"), _bus_px(win, "645")
    mouse.click(view, (a * 0.35 + b * 0.65))
    assert picked[-1] == ("element", _elem(win, "Line.632645"))
    mouse.click(view, b)
    assert picked[-1] == ("bus", win.project.model.bus_index["645"])

    # moves never touch the .dss files, and survive save and reopen
    p = _sym_px(win, "Load.671")
    _change(qtbot, win, lambda: mouse.drag(view, p, p + shift))
    where = win.scene.symbol_pos(_elem(win, "Load.671"))
    assert win.project.session.overlay() == original
    win.ctl.save().result(timeout=60)
    assert _sources(master) == before
    view_json = json.loads(master.with_name(master.stem + ".dssdraw.json").read_text())["views"]["schematic"]
    assert list(view_json["elements"]) == ["load.671"] and not view_json["buses"] and view_json["unit"] > 0
    _open(qtbot, win, master)
    assert win.scene.symbol_pos(_elem(win, "Load.671")) == pytest.approx(where, abs=1e-5)
    assert not win.project.session.is_dirty


def test_move_bus_group_and_cycle(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    shift = QPoint(-50, 40)

    # moving a bus leaves its load and transformer where they are; Shift carries the loads
    bus, load, xf = _bus_px(win, "634"), _sym_px(win, "Load.634a"), _sym_px(win, "Transformer.xfm1")
    _change(qtbot, win, lambda: mouse.drag(view, bus, bus + shift))
    assert _near(_bus_px(win, "634"), bus + shift)
    assert _near(_sym_px(win, "Load.634a"), load) and _near(_sym_px(win, "Transformer.xfm1"), xf)
    _change(qtbot, win, win.ctl.undo)
    _change(qtbot, win, lambda: mouse.drag(view, bus, bus + shift, mods=Qt.KeyboardModifier.ShiftModifier))
    assert _near(_sym_px(win, "Load.634a"), load + shift) and _near(_sym_px(win, "Transformer.xfm1"), xf)
    _change(qtbot, win, win.ctl.undo)

    # rectangle: symbols and buses together, moved as a group, aligned
    c = _bus_px(win, "675")
    mouse.drag(view, c + QPoint(-120, -60), c + QPoint(110, 110))
    m = win.project.model
    names = {m.elem_names[e].lower() for e in view.selected_elems}
    assert {"load.675a", "load.675b", "load.675c", "capacitor.cap1"} <= names
    assert view.selected_buses == [m.bus_index["675"]]
    cap = _sym_px(win, "Capacitor.Cap1")
    _change(qtbot, win, lambda: mouse.drag(view, cap, cap + shift))
    assert _near(_bus_px(win, "675"), c + shift) and _near(_sym_px(win, "Capacitor.Cap1"), cap + shift)
    view.set_selection([], [_elem(win, "Load.675a"), _elem(win, "Load.675b")])
    _change(qtbot, win, lambda: win.editing.align("h"))
    assert abs(_sym_px(win, "Load.675a").y() - _sym_px(win, "Load.675b").y()) <= 1

    # overlapping things: clicking again at the same point takes the next one
    p = _sym_px(win, "Load.675a")
    _change(qtbot, win, lambda: win.move_items({}, {_elem(win, "Load.675b"): win.scene.symbol_pos(
        _elem(win, "Load.675a"))}))
    got = []
    for _ in range(2):
        mouse.click(view, p)
        got += view.selected_elems
    assert set(got) == {_elem(win, "Load.675a"), _elem(win, "Load.675b")}


def test_delete_and_new_element_positions(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    _open(qtbot, win, case_copy("ieee13"))
    p = _sym_px(win, "Load.692")
    _change(qtbot, win, lambda: mouse.drag(view, p, p + QPoint(20, 30)))
    assert "load.692" in win.project.layout
    # a new load at a bus that has some: the others keep their place
    loads = [f"Load.675{x}" for x in "abc"] + ["Capacitor.cap1"]
    at = {n: _sym_px(win, n) for n in loads}
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T) as tx:
        win.ctl.console("New Load.extra bus1=675.1 phases=1 kV=2.4 kW=10", lambda *_: None)
    assert tx.args[0].ok
    assert all(_near(_sym_px(win, n), q) for n, q in at.items())
    # deleting removes the stored position; undo brings both back
    win._select_object("Load", "692")
    qtbot.waitUntil(lambda: win.props.current == ("Load", "692"), timeout=T)
    _change(qtbot, win, win.act_delete.trigger)
    assert "load.692" not in win.project.layout and "load.692" not in win.project.model.elem_index
    _change(qtbot, win, win.ctl.undo)
    assert "load.692" in win.project.layout and _near(_sym_px(win, "Load.692"), p + QPoint(20, 30))


CLASSES = ["AutoTrans", "Capacitor", "Fault", "GICLine", "GICTransformer", "GICsource", "Generator", "Generic5",
           "IndMach012", "Isource", "Load", "PVSystem", "Reactor", "Storage", "Transformer", "UPFC", "VCCS",
           "VSConverter", "Vsource", "WindGen", "SomeFutureClass"]


def test_every_class_has_a_symbol(qtbot):
    """Connected elements of any class, known or not, are drawn and can be picked."""
    elements = [("Line.l", ("a", "b"), 3, 1, ()), ("Line.sw", ("b", "c"), 3, 1, (1,))]
    for k, c in enumerate(CLASSES):
        elements.append((f"{c}.one", (f"s{k}",), 3, 1, ()))
        elements.append((f"{c}.two", (f"p{k}", f"q{k}"), 3, 1, ()))
    elements.append(("Transformer.three", ("a", "b", "c"), 3, 1, ()))
    elements.append(("Transformer.tapped", ("a", "s0", "s0"), 1, 1, ()))
    controls = ["RegControl", "CapControl", "Fuse", "Relay", "Recloser", "SwtControl", "EnergyMeter", "Monitor",
                "Sensor", "InvControl", "StorageController", "UPFCControl", "SomeFutureControl"]
    first = len(elements)
    elements += [(f"{c}.c", ("a",), 3, 1, ()) for c in controls]
    index = {e[0]: i for i, e in enumerate(elements)}
    targets = [(first + k, "Transformer.two" if c == "RegControl" else "Line.l") for k, c in enumerate(controls)]
    buses = list(dict.fromkeys(b for e in elements for b in e[1]))
    n = len(buses)
    m = CircuitModel.from_topology(dict(
        bus_names=buses, bus_x=[0.0] * n, bus_y=[0.0] * n, bus_defined=[0] * n, bus_kvbase=[12.47] * n,
        bus_nodes=[(1, 2, 3)] * n, elements=elements, switches=[index["Line.sw"]], targets=targets))
    kinds = symbol_kinds(m)
    assert ((kinds >= 0) | (m.elem_role == LINE)).all() and not (m.elem_role == NO_ROLE).any()
    by_name = {name: SYMBOLS[k].name for name, k in zip(m.elem_names, kinds) if k >= 0}
    assert by_name["Transformer.two"] == "xfmr2+reg" and by_name["Transformer.three"] == "xfmr3"
    assert by_name["Transformer.tapped"] == "xfmr3j" and by_name["Line.sw"] == "switch_open"
    assert by_name["SomeFutureClass.one"] == "box:somefutureclass" and by_name["Generator.one"] == "generator"
    scene = CircuitScene()
    scene.load(m)
    net, px = scene.net, scene.unit / 200
    for i in np.flatnonzero(kinds >= 0).tolist():
        assert np.isfinite(net.sym_x[i]) and net.sym_size[i] > 0, m.elem_names[i]
        assert ("element", i) in net.hits(net.sym_x[i], net.sym_y[i], px), m.elem_names[i]
