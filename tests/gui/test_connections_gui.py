"""Connections by phase on the screen: phase buttons, the Connection window, dragging a terminal."""

from __future__ import annotations

import re

import pytest
from PyQt6.QtCore import QPoint, QPointF, Qt

import mouse
from dssdraw.project.planner import SetProperty
from dssdraw.ui import theme
from dssdraw.ui.connection_dialog import ConnectionDialog
from test_drawing import _buses_of, _settle
from test_line_boxes import FULL, TWO, _pick
from test_line_geometry_dialog import BIG, LINES, POLE, _dress, _new, _say
from test_navigation import T, _all_px, _bus_px, _near, _open, window  # noqa: F401
from test_symbols import _change, _sym_px


def _phases(win, letters):
    for c, b in win.phase_buttons.items():
        if b.isChecked() != (c in letters):
            b.click()
    # A, B or C first: the last one that is on cannot be taken off
    for c, b in win.phase_buttons.items():
        if b.isChecked() != (c in letters):
            b.click()
    assert "".join(c for c, b in win.phase_buttons.items() if b.isChecked()) == letters


def _dialog(qtbot, win, cls, name) -> ConnectionDialog:
    win._select_object(cls, name)
    win.act_connection.trigger()
    qtbot.waitUntil(lambda: bool(win.findChildren(ConnectionDialog)), timeout=T)
    d, = win.findChildren(ConnectionDialog)
    return d


def _accept(qtbot, win, d):
    _change(qtbot, win, d.ok.click)
    qtbot.waitUntil(lambda: not win.findChildren(ConnectionDialog), timeout=T)


def _voltages(qtbot, win) -> dict[str, float]:
    with qtbot.waitSignal(win.ctl.solved, timeout=T) as got:
        win.ctl.solve()
    res = got.args[0]
    return {n.lower(): v for n, v in zip(res["node_names"], res["node_vpu"])}


def test_draw_the_one_and_two_phase_part_of_ieee13(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    master = case_copy("ieee13")
    _open(qtbot, win, master)
    reference = _voltages(qtbot, win)
    cut = r"(?im)^(New (Load\.(645|646|611|652)|Capacitor\.Cap2|Line\.(632645|645646|671684|684611|684652))\b.*)$"
    text, n = re.subn(cut, r"! \1", master.read_text(encoding="latin-1"))
    assert n == 10
    master.write_text(text, encoding="latin-1")
    _open(qtbot, win, master)
    assert "645" not in win.project.model.bus_index
    win.canvas.zoom_at(view.viewport().rect().center(), 0.7)          # room to draw

    def line(letters, a, b, by):
        _phases(win, letters)
        win.start_drawing("Line")
        win.place_name.setText(a + b)
        win.place_bus.setText(b)
        start = _bus_px(win, a)
        mouse.click(view, start)
        mouse.click(view, start + by)
        _settle(qtbot, win)
        assert _buses_of(win, f"Line.{a}{b}") == (a, b)
        win._cancel_place()

    def shunt(cls, letters, name, bus):
        _phases(win, letters)
        win.start_drawing(cls)
        win.place_name.setText(name)
        mouse.click(view, _bus_px(win, bus))
        _settle(qtbot, win)
        win._cancel_place()

    line("BC", "632", "645", QPoint(-90, -8))
    line("BC", "645", "646", QPoint(-90, 0))
    line("AC", "671", "684", QPoint(-90, 14))
    line("C", "684", "611", QPoint(-90, 0))
    line("A", "684", "652", QPoint(0, 90))
    shunt("Load", "B", "645", "645")
    shunt("Load", "BC", "646", "646")
    shunt("Load", "C", "611", "611")
    shunt("Capacitor", "C", "cap2", "611")
    shunt("Load", "A", "652", "652")
    win._cancel_place()
    s = win.ctl.session
    value = lambda cls, name, p: win.ctl.session_exec.submit(s.property_value, cls, name, p).result(30)  # noqa: E731
    assert value("Load", "646", "bus1") == "646.2.3" and value("Load", "646", "phases") == "1"
    assert value("Load", "646", "kV") == "4.16" and value("Load", "645", "kV") == "2.40178"

    # what the buttons do not say: the order of the conductors, the delta
    for name in ("632645", "645646"):
        d = _dialog(qtbot, win, "Line", name)
        assert [b.isChecked() for b in d.rows[0].phases.values()] == [False, True, True, False]
        for row in d.rows:
            row.nodes.setFocus()
            row.nodes.selectAll()
            mouse_text(qtbot, row.nodes, "3.2")
        _accept(qtbot, win, d)
        assert value("Line", name, "bus1").endswith(".3.2") and value("Line", name, "bus2").endswith(".3.2")
    d = _dialog(qtbot, win, "Load", "646")
    d.rows[0].conn.setCurrentText("delta")
    assert d.rows[0].kv.text() == "4.16"
    _accept(qtbot, win, d)

    data = {("Line", "632645"): dict(linecode="mtx603", length="500", units="ft"),
            ("Line", "645646"): dict(linecode="mtx603", length="300", units="ft"),
            ("Line", "671684"): dict(linecode="mtx604", length="300", units="ft"),
            ("Line", "684611"): dict(linecode="mtx605", length="300", units="ft"),
            ("Line", "684652"): dict(linecode="mtx607", length="800", units="ft"),
            ("Load", "645"): dict(kV="2.4", kW="170", kvar="125", model="1"),
            ("Load", "646"): dict(kW="230", kvar="132", model="2"),
            ("Load", "611"): dict(kV="2.4", kW="170", kvar="80", model="5"),
            ("Load", "652"): dict(kV="2.4", kW="128", kvar="86", model="2"),
            ("Capacitor", "cap2"): dict(kv="2.4", kvar="100")}
    _change(qtbot, win, lambda: win.ctl.apply(
        [SetProperty(*obj, p, v) for obj, props in data.items() for p, v in props.items()], "data"))
    drawn = _voltages(qtbot, win)
    assert drawn.keys() == reference.keys()
    assert max(abs(drawn[k] - reference[k]) for k in drawn) < 1e-5


def mouse_text(qtbot, edit, text):
    qtbot.keyClicks(edit, text)


def _handles(win) -> dict[str, QPoint]:
    view = win.canvas
    return {win.project.model.bus_names[h.bus].lower(): view.mapFromScene(QPointF(h.x, h.y))
            for h in win.scene.handles.handles(view.view_rect(), view.pixel())}


def test_reconnect_by_dragging_a_terminal(qtbot, window, case_copy):  # noqa: F811
    win, view = window, window.canvas
    master = case_copy("ieee13")
    _open(qtbot, win, master)
    source = win.ctl.session.doc.master.data
    assert _handles(win) == {}
    win._select_object("Line", "684611")
    places = _all_px(win)
    assert set(_handles(win)) == {"684", "611"}

    # over a handle the pointer changes; the wire follows it, and a bus attracts it
    grip = _handles(win)["611"]
    mouse.move(view, grip)
    assert view.viewport().cursor().shape() == Qt.CursorShape.CrossCursor and "another bus" in win.status.hint.text()
    mouse.press(view, grip)
    mouse.move(view, grip + QPoint(60, 40), mouse.LEFT)
    (x1, y1, _x, _y), = win.scene.ghost.shapes[0].wires
    assert _near(view.mapFromScene(QPointF(x1, y1)), _bus_px(win, "684")) and win.scene.ghost.shapes[0].ring is None
    mouse.move(view, _bus_px(win, "652") + QPoint(6, -5), mouse.LEFT)
    assert win.scene.ghost.shapes[0].ring is not None and "652" in win.scene.ghost.shapes[0].label[0]

    # Esc gives up, and so does dropping it nowhere
    qtbot.keyClick(view, Qt.Key.Key_Escape)
    mouse.release(view, _bus_px(win, "652"))
    assert not win.scene.ghost.shapes and win.selected == ("Line", "684611")
    mouse.drag(view, grip, grip + QPoint(60, 40))
    assert "drop the terminal on a bus" in win.statusBar().currentMessage()
    mouse.drag(view, grip, _bus_px(win, "684"))
    assert "same bus" in win.statusBar().currentMessage()
    assert win.ctl.edits_running == 0 and win.ctl.session.doc.master.data == source

    # the terminal goes to the other bus on its own phase, and nothing moves
    _change(qtbot, win, lambda: mouse.drag(view, grip, _bus_px(win, "652") + QPoint(6, -5)))
    assert _buses_of(win, "Line.684611") == ("684", "652") and win.selected == ("Line", "684611")
    assert win.project.model.elem_specs[win.project.model.elem_index["line.684611"]] == ("684.3", "652.3")
    assert _all_px(win) == places and set(_handles(win)) == {"684", "652"}
    _change(qtbot, win, win.ctl.undo)
    assert win.ctl.session.doc.master.data == source and _buses_of(win, "Line.684611") == ("684", "611")

    # a winding, and a load: its symbol goes beside the new bus
    win._select_object("Transformer", "xfm1")
    _change(qtbot, win, lambda: mouse.drag(view, _handles(win)["634"], _bus_px(win, "680")))
    assert _buses_of(win, "Transformer.xfm1") == ("633", "680")
    win._select_object("Load", "671")
    _change(qtbot, win, lambda: mouse.drag(view, _handles(win)["671"], _bus_px(win, "692")))
    assert _buses_of(win, "Load.671")[0] == "692"
    assert (_sym_px(win, "Load.671") - _bus_px(win, "692")).manhattanLength() < 100
    assert win.project.model.elem_specs[win.project.model.elem_index["load.671"]] == ("692.1.2.3",)


def test_connection_window(qtbot, window, case_copy):  # noqa: F811
    win = window
    _open(qtbot, win, case_copy("ieee13"))
    source = win.ctl.session.doc.master.data
    d = _dialog(qtbot, win, "Load", "671")
    row = d.rows[0]
    boxes = row.phases
    boxes["A"].click()
    assert d.phases.value() == 1 and row.nodes.text() == "2.3" and "between B and C" in d.note.text()
    boxes["N"].click()
    assert d.phases.value() == 2 and row.nodes.text() == "2.3.4"
    boxes["N"].click()
    boxes["B"].click()
    boxes["C"].click()                                                  # the last one stays
    assert boxes["C"].isChecked() and d.phases.value() == 1 and d.ok.isEnabled()
    row.bus.setEditText("bad name")
    assert not d.ok.isEnabled() and "Bus" in d.error.text()
    row.bus.setEditText("692")
    row.conn.setCurrentText("wye")
    assert d.ok.isEnabled() and d.error.isHidden() and row.kv.text() == "2.40178"
    _accept(qtbot, win, d)
    m = win.project.model
    e = m.elem_index["load.671"]
    assert m.elem_specs[e] == ("692.3",) and m.elem_phases[e] == 1
    _change(qtbot, win, win.ctl.undo)                                   # it was one edit
    assert win.ctl.session.doc.master.data == source

    d = _dialog(qtbot, win, "Capacitor", "cap1")                        # nothing changed: nothing to do
    assert "ground" in d.note.text() and [r.bus.currentText() for r in d.rows] == ["675", "675"]
    d.rows[0].conn.setCurrentText("delta")
    assert not d.rows[1].bus.isEnabled()
    d.rows[0].conn.setCurrentText("wye")
    d.ok.click()
    qtbot.waitUntil(lambda: not win.findChildren(ConnectionDialog), timeout=T)
    assert win.ctl.edits_running == 0 and win.ctl.session.doc.master.data == source


def test_the_line_code_goes_with_the_phases(qtbot, window, tmp_path):  # noqa: F811
    """The one of a geometry and a cable by itself, and any other one by choice: OpenDSS would leave the line as it was."""
    win = _new(qtbot, window, tmp_path, POLE, FULL, TWO, *LINES[:2], "new line.own bus1=a bus2=d linecode=full length=2 units=km",
               "new line.none bus1=a bus2=e")
    _dress(qtbot, win, "l1")
    before = win.ctl.session.doc.master.data

    def says(name: str, *props: str) -> list[str]:
        return [_say(win, "Line", name, p).lower() for p in props]

    d = _dialog(qtbot, win, "Line", "l1")
    assert d.codes.isHidden() and d.ok.isEnabled()
    d.rows[0].phases["A"].click()
    assert not d.codes.isHidden() and d.codes.currentText() == f"N1-{BIG}-BC" and theme.TYPED in d.codes.styleSheet()
    assert d.codes.names() == ["none", f"N1-{BIG}-BC", "TWO"] and d.ok.isEnabled() and d.code is None
    d.rows[0].phases["A"].click()                                       # as it was
    assert d.codes.isHidden()
    d.rows[0].phases["B"].click()
    _accept(qtbot, win, d)
    assert says("l1", "phases", "bus1", "bus2", "linecode") == ["2", "sourcebus.1.3", "a.1.3", f"n1-{BIG}-ac".lower()]
    _change(qtbot, win, win.ctl.undo)                                   # it was one edit
    assert win.ctl.session.doc.master.data == before

    d = _dialog(qtbot, win, "Line", "own")
    d.rows[0].phases["A"].click()
    assert d.codes.currentText() == "" and d.codes.names() == ["none", "TWO"] and not d.ok.isEnabled()
    assert d.error.text() == "The LineCode FULL is for 3 conductor(s), and the line has 2. Choose another one, or none"
    for text, code, there in (("full", None, ""), ("two", "TWO", "TWO"), ("none", "", "none"), ("tw", "TWO", "TWO")):
        _pick(d.codes, text)
        assert (d.code, d.codes.currentText(), d.ok.isEnabled()) == (code, there, code is not None), text
    d.rows[0].phases["N"].click()                                       # it was not for three
    assert d.code is None and d.codes.isHidden() and d.ok.isEnabled()
    d.rows[0].phases["N"].click()
    assert d.codes.currentText() == "" and not d.ok.isEnabled()
    _pick(d.codes, "two")
    _accept(qtbot, win, d)
    assert says("own", "phases", "bus1", "linecode", "length", "units") == ["2", "a.2.3", "two", "2", "km"]
    d = _dialog(qtbot, win, "Line", "own")
    d.rows[0].phases["C"].click()
    _pick(d.codes, "none")
    _accept(qtbot, win, d)
    assert says("own", "phases", "bus1", "linecode", "length", "units") == ["1", "a.2", "", "2", "km"]

    d = _dialog(qtbot, win, "Line", "none")                             # without one there is nothing to ask
    d.rows[0].phases["A"].click()
    assert d.codes.isHidden()
    _accept(qtbot, win, d)
    assert says("none", "phases", "linecode") == ["2", ""]


@pytest.mark.parametrize("answer,value", [(0, "80"), (1, "80"), (0, ""), (1, "")])
def test_an_expression_asks_before_it_is_replaced(qtbot, window, tmp_path, answer, value):  # noqa: F811
    win = window
    f = tmp_path / "m.dss"
    f.write_bytes(b"clear\nvar @p=100\nnew circuit.x basekv=12.47\nnew load.z bus1=sourcebus kv=12.47 kw=@p\n")
    _open(qtbot, win, f)
    asked = []
    win._ask = lambda title, text, buttons: (asked.append(text), answer)[1]
    win._select_object("Load", "z")
    qtbot.waitUntil(lambda: win.props.current == ("Load", "z") and win.props.table.rowCount() > 0, timeout=T)
    win.props.set_value("kW", value)                                    # nothing takes it out of the script
    win.props.ok()
    win.ctl.wait_for_edits()
    qtbot.waitUntil(lambda: bool(asked) and win.ctl.edits_running == 0, timeout=T)
    text = win.ctl.session.doc.master.data
    assert len(asked) == 1 and "@p" in asked[0]
    if answer == 0:
        assert text.endswith(b"kw=80\n" if value else b"kv=12.47\n") and not win.props.pending
        _change(qtbot, win, win.ctl.undo)
        assert win.ctl.session.doc.master.data.endswith(b"kw=@p\n")
    else:
        assert text.endswith(b"kw=@p\n") and win.props.has_pending()      # still in the window
        win.props.discard()
