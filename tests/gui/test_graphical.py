"""M6: graphical editing.  The IEEE 4-bus case drawn with the canvas tools
(clicks on buses and empty space), filled in through the property panel and
the console, equals the reference script for the engine."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QFileDialog, QMessageBox

from dssdraw.engine import Profile
from dssdraw.project.planner import SetOption
from dssdraw.schema.infer import array_guard
from dssdraw.ui.circuit_dialog import CircuitDialog
from dssdraw.ui.main_window import MainWindow

T = 30_000


@pytest.fixture
def window(qtbot):
    win = MainWindow()
    qtbot.addWidget(win)
    win.resize(1400, 900)
    win.show()
    qtbot.waitExposed(win)
    with qtbot.waitSignal(win.ctl.schema_ready, timeout=T):
        win.ctl.start()
    yield win
    win.dirty = False
    win.script._pending = False
    win.close()


def _wait_change(qtbot, win, fn):
    with qtbot.waitSignal(win.ctl.model_changed, timeout=T):
        fn()


def _click_scene(win, x, y):
    view = win.canvas
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     view.mapFromScene(QPointF(x, y)))


def _bus_xy(win, bus):
    j = win.project.model.bus_index[bus.lower()]
    return win.scene.px[j], win.scene.py[j]


def _empty_point(win, near_bus, dx_px=160):
    x, y = _bus_xy(win, near_bus)
    p = win.canvas.mapFromScene(QPointF(x, y))
    q = win.canvas.mapToScene(p.x() + dx_px, p.y())
    return q.x(), q.y()


def _set(qtbot, win, cls, name, props, winding=None):
    win._select_object(cls, name)
    qtbot.waitUntil(lambda: win.props.current == (cls, name) and win.props.table.rowCount() > 0, timeout=T)
    for prop, value in props:
        win.props.set_value(prop, value, winding)
    if win.props.pending:                     # (nothing to send if these are the engine's values already)
        _wait_change(qtbot, win, win.props.ok)
        qtbot.waitUntil(lambda: not win.props.pending, timeout=T)


def _place(qtbot, win, cls, name, clicks, new_bus=""):
    win.start_drawing(cls)
    win.place_name.setText(name)
    win.place_bus.setText(new_bus)
    for i, (x, y) in enumerate(clicks):
        if i == len(clicks) - 1:
            _wait_change(qtbot, win, lambda: _click_scene(win, x, y))
        else:
            _click_scene(win, x, y)
    win.canvas.set_mode("select")
    win._cancel_place()


def test_draw_ieee4_with_tools(qtbot, window, tmp_path, case_copy, monkeypatch):
    win = window
    master = tmp_path / "4BusYYbal.dss"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(master), ""))
    win.new_dialog()
    d = win.findChild(CircuitDialog)
    for edit, text in ((d.name, "4BusYYbal"), (d.basekv, "12.47"), (d.mvasc3, "200000"), (d.mvasc1, "200000")):
        edit.setText(text)
    assert d.bases.text() == "12.47"
    with qtbot.waitSignal(win.ctl.project_loaded, timeout=T):
        d.ok.click()
    _wait_change(qtbot, win, lambda: win.ctl.apply(SetOption("earthmodel", "carson")))

    # definition objects from the Library (double-click), filled in the panel
    for wire, props in (("conductor", [("Runits", "mi"), ("Rac", "0.306"), ("GMRunits", "ft"), ("GMRac", "0.0244"),
                                       ("Radunits", "in"), ("Diam", "0.721")]),
                        ("neutral", [("Runits", "mi"), ("Rac", "0.592"), ("GMRunits", "ft"), ("GMRac", "0.00814"),
                                     ("Radunits", "in"), ("Diam", "0.563")])):
        win.place_name.setText(wire)
        _wait_change(qtbot, win, lambda: win.start_place("WireData"))
        _set(qtbot, win, "WireData", wire, props)
    # conductor-by-conductor geometry through the native console (journaled in the script)
    out = []
    _wait_change(qtbot, win, lambda: win.ctl.console(
        "New LineGeometry.4wire nconds=4 nphases=3 reduce=yes cond=1 wire=conductor units=ft x=-4 h=28 "
        "cond=2 wire=conductor units=ft x=-1.5 h=28 cond=3 wire=conductor units=ft x=3 h=28 "
        "cond=4 wire=neutral units=ft x=0 h=24", out.append))

    # draw: line source -> n2, transformer n2 -> n3, line n3 -> n4, load at n4
    _place(qtbot, win, "Line", "line1", [_bus_xy(win, "sourcebus"), _empty_point(win, "sourcebus")], "n2")
    _set(qtbot, win, "Line", "line1", [("geometry", "4wire"), ("length", "2000"), ("units", "ft")])
    _place(qtbot, win, "Transformer", "t1", [_bus_xy(win, "n2"), _empty_point(win, "n2")], "n3")
    _set(qtbot, win, "Transformer", "t1", [("XHL", "6")])
    _set(qtbot, win, "Transformer", "t1", [("conn", "wye"), ("kV", "12.47"), ("kVA", "6000"), ("%R", "0.5")], 1)
    _set(qtbot, win, "Transformer", "t1", [("conn", "wye"), ("kV", "4.16"), ("kVA", "6000"), ("%R", "0.5")], 2)
    _place(qtbot, win, "Line", "line2", [_bus_xy(win, "n3"), _empty_point(win, "n3")], "n4")
    _set(qtbot, win, "Line", "line2", [("geometry", "4wire"), ("length", "2500"), ("units", "ft")])
    _place(qtbot, win, "Load", "load1", [_bus_xy(win, "n4")])
    _set(qtbot, win, "Load", "load1", [("phases", "3"), ("conn", "wye"), ("kV", "4.16"), ("kW", "5400"),
                                       ("pf", "0.9"), ("model", "1"), ("vminpu", "0.75")])
    win.act_circuit.trigger()
    qtbot.waitUntil(lambda: win.findChild(CircuitDialog) is not None, timeout=T)
    d = win.findChild(CircuitDialog)
    d.suggest.click()                                            # the 4.16 kV of the transformer
    assert d.bases.text() == "12.47 4.16"
    _wait_change(qtbot, win, d.ok.click)
    win.ctl.save().result(timeout=60)
    assert (tmp_path / "4BusYYbal.dssdraw.json").is_file()       # positions of the drawn buses

    # the drawn circuit == the reference script, for the engine
    session = win.project.session
    ref = case_copy("ieee4_yy")

    def states():
        out = []
        for m in (ref, master):
            e = session.pool.acquire("verify")
            try:
                e.call("replay", str(m), Profile.MODEL, array_guard(session.schema))
                out.append(e.call("state_dump"))
            finally:
                e.close()
        return out

    a, b = win.ctl.session_exec.submit(states).result(timeout=120)
    diff = a.diff(b)
    assert not diff, "drawn circuit differs from the reference:\n" + "\n".join(diff)


def test_move_copy_split_delete(qtbot, window, case_copy, monkeypatch):
    win = window
    master = case_copy("ieee13")
    with qtbot.waitSignal(win.ctl.project_loaded, timeout=T):
        win.ctl.open(master)
    original = master.read_bytes()

    # move a bus (sidecar only) and undo it
    j = win.project.model.bus_index["671"]
    x0, y0 = win.scene.px[j], win.scene.py[j]
    _wait_change(qtbot, win, lambda: win.move_items({j: (x0 + 50, y0 + 20)}, {}))
    assert win.project.layout["671"] == pytest.approx((x0 + 50, -(y0 + 20)))
    assert win.ctl.session_exec.submit(lambda: next(iter(win.project.session.buffers.values()))).result() == original
    _wait_change(qtbot, win, win.ctl.undo)
    assert "671" not in win.project.layout

    # align two buses horizontally
    win.canvas.set_selection([win.project.model.bus_index["671"], win.project.model.bus_index["692"]])
    _wait_change(qtbot, win, win.act_align_h.trigger)
    lay = win.project.layout
    assert lay["671"][1] == pytest.approx(lay["692"][1])

    # copy / paste a load: new buses, same electrical data (repair if needed)
    win._select_object("Load", "671")
    qtbot.waitUntil(lambda: win.props.current == ("Load", "671") and win.props.table.rowCount() > 0, timeout=T)
    win.act_copy.trigger()
    _wait_change(qtbot, win, win.act_paste.trigger)
    copies = [n for n in win.project.objects["Load"] if n.lower().startswith("671_c")]
    assert copies
    s = win.project.session
    vals = win.ctl.session_exec.submit(lambda: (s.property_value("Load", "671", "kW"),
                                                s.property_value("Load", copies[0], "kW"),
                                                s.property_value("Load", copies[0], "bus1"))).result()
    assert vals[0] == vals[1] and vals[2].partition(".")[0] == "671_c"

    # split a line in two halves
    win._select_object("Line", "632670")
    qtbot.waitUntil(lambda: win.props.current == ("Line", "632670") and win.props.table.rowCount() > 0, timeout=T)
    _wait_change(qtbot, win, win.act_split.trigger)
    halves = win.ctl.session_exec.submit(lambda: [s.property_value("Line", n, "length")
                                                  for n in ("632670", "632670_b")]).result()
    assert halves == ["333.5", "333.5"] or halves == ["333.5000000", "333.5000000"] or \
        abs(float(halves[0]) - 333.5) < 1e-6

    # delete a regulated transformer: the RegControl goes with it after confirmation
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    win._select_object("Transformer", "reg1")
    qtbot.waitUntil(lambda: win.props.current == ("Transformer", "reg1") and win.props.table.rowCount() > 0,
                    timeout=T)
    _wait_change(qtbot, win, win.act_delete.trigger)
    objs = {k: [n.lower() for n in v] for k, v in win.project.objects.items()}
    assert "reg1" not in objs.get("Transformer", []) and "reg1" not in objs.get("RegControl", [])
    assert win.ctl.session_exec.submit(s.check_consistency).result(timeout=60) == []
