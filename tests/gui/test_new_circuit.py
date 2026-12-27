"""From nothing to a result without writing a script: the New circuit window, drawing, the
warning about voltage bases and the windows that solve it."""

from __future__ import annotations

import numpy as np
import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFileDialog

from dssdraw.results import mapping
from dssdraw.ui.bases_dialog import BasesDialog
from dssdraw.ui.circuit_dialog import CircuitDialog
from dssdraw.ui.main_window import COLOR_VOLTAGE, MainWindow

T = 30_000


@pytest.fixture
def win(qtbot):
    w = MainWindow()
    qtbot.addWidget(w, before_close_func=lambda w: setattr(w, "_confirm_discard", lambda: True))
    w.show()
    with qtbot.waitSignal(w.ctl.schema_ready, timeout=T):
        w.ctl.start()
    return w


def _dialog(qtbot, win, kind=CircuitDialog):
    qtbot.waitUntil(lambda: any(d.isVisible() for d in win.findChildren(kind)), timeout=T)
    return next(d for d in win.findChildren(kind) if d.isVisible())


def _file(monkeypatch, path):
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))


def _type(qtbot, edit, text):
    edit.setFocus()
    edit.selectAll()
    qtbot.keyClicks(edit, text)


def test_window_of_a_new_circuit(qtbot, win, tmp_path, monkeypatch):
    win.new_dialog()
    d = _dialog(qtbot, win)
    assert d.bases.text() == "13.8" and d.ok.isEnabled()
    _type(qtbot, d.basekv, "34,5")                                 # the bases follow; a comma is fine
    assert d.bases.text() == "34.5"
    d.phases.setCurrentText("1")
    assert d.bases.text() == "59.76" and "phase to ground" in d.voltage_label.text()
    d.phases.setCurrentText("3")
    _type(qtbot, d.bases, "34,5 0,22")
    _type(qtbot, d.basekv, "13,8")
    assert d.bases.text() == "34,5 0,22"                           # typed by the user: left alone
    assert "Missing: 13.8 kV" in d.note.text() and d.suggest.isEnabled()
    qtbot.mouseClick(d.suggest, Qt.MouseButton.LeftButton)
    assert d.bases.text() == "34.5 13.8 0.22" and "Missing" not in d.note.text()
    for edit, bad, good in ((d.basekv, "x", "13.8"), (d.pu, "0", "1.02"), (d.name, "a b", "feeder"), (d.bases, "13.8 y", "13.8 0.22")):
        _type(qtbot, edit, bad)
        assert not d.ok.isEnabled() and d.error.isVisible()
        _type(qtbot, edit, good)
        assert d.ok.isEnabled() and not d.error.isVisible()
    d.frequency.setCurrentText("50")

    old = tmp_path / "old.dss"                                     # a file that exists is never replaced
    old.write_text("mine")
    _file(monkeypatch, old)
    qtbot.mouseClick(d.ok, Qt.MouseButton.LeftButton)
    assert d.isVisible() and "already exists" in d.error.text() and old.read_text() == "mine"
    _file(monkeypatch, "")                                         # changed their mind about the file
    qtbot.mouseClick(d.ok, Qt.MouseButton.LeftButton)
    assert d.isVisible()
    _file(monkeypatch, tmp_path / "feeder")
    with qtbot.waitSignal(win.ctl.project_loaded, timeout=T):
        qtbot.mouseClick(d.ok, Qt.MouseButton.LeftButton)
    assert (tmp_path / "feeder.dss").read_text().splitlines() == [
        "Clear", "Set DefaultBaseFrequency=50",
        "New Circuit.feeder basekv=13.8 pu=1.02 angle=0 phases=3 MVAsc3=2000 MVAsc1=2100",
        "Set VoltageBases=[13.8 0.22]", "CalcVoltageBases", "Solve"]
    assert not win.dirty and not win.project.doc.report.errors


def test_from_nothing_to_a_result(qtbot, win, tmp_path, monkeypatch):
    win.new_dialog()
    d = _dialog(qtbot, win)
    _file(monkeypatch, tmp_path / "c.dss")
    with qtbot.waitSignal(win.ctl.project_loaded, timeout=T):
        qtbot.mouseClick(d.ok, Qt.MouseButton.LeftButton)

    def create(cls, buses, **props):
        with qtbot.waitSignal(win.ctl.tx_done, timeout=T) as tx:
            win.ctl.edit(f"New {cls}", lambda ops: ([ops.create_element(cls, buses, extra=tuple(props.items()))[0]], None, None))
        assert tx.args[0].ok

    create("Line", ["sourcebus", "a"], length="1", units="km")
    create("Transformer", ["a", "lv"])
    win._select_object("Transformer", "transformer1")
    qtbot.waitUntil(lambda: win.props.current == ("Transformer", "transformer1"), timeout=T)
    assert win.props.value("kV", 1) == "13.8"                      # the voltage of the bus it was drawn at
    win.props.set_value("kV", "0,38", 2)                           # decimal comma
    assert win.props.value("kV", 2) == "0.38"
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T):
        win.props.flush()

    # 0.38 kV is not among the bases: the notice says so and its button opens their window
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.act_solve.trigger()
    assert win.notice.isVisible() and "0.38 kV (Transformer.transformer1)" in win.notice.text.text()
    qtbot.mouseClick(win.notice.button, Qt.MouseButton.LeftButton)
    d = _dialog(qtbot, win, BasesDialog)
    assert "Missing: 0.38 kV" in d.note.text()
    qtbot.mouseClick(d.missing_button, Qt.MouseButton.LeftButton)
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T) as tx:
        qtbot.mouseClick(d.ok, Qt.MouseButton.LeftButton)
    assert tx.args[0].ok and not win.notice.isVisible()
    qtbot.waitUntil(lambda: not any(x.isVisible() for x in win.findChildren(BasesDialog)), timeout=T)
    create("Load", ["lv"])
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.act_solve.trigger()
    assert not win.notice.isVisible()
    m = win.project.model
    assert win.project.session.property_value("Load", "load1", "kV") == "0.38"
    assert all(0.95 < win.vmin[m.bus_index[b]] < 1.05 for b in ("sourcebus", "a", "lv"))


def test_circuit_without_bases(qtbot, win, tmp_path):
    f = tmp_path / "m.dss"
    f.write_bytes(b"clear\nnew circuit.x basekv=13.8\nnew line.l bus1=sourcebus bus2=b\nsolve\n")
    with qtbot.waitSignal(win.ctl.project_loaded, timeout=T):
        win.ctl.open(f)
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.act_solve.trigger()
    assert np.isnan(win.vmin).all() and "2 of 2 buses have no voltage base" in win.notice.text.text()
    assert (mapping.voltage_band(win.vmin, win.vmax, win.ctl.results["limits"]) == mapping.UNKNOWN).all()
    assert "2 buses have no voltage base" in win.results.summary.text()
    win._on_pick("bus", 1)
    assert win.props.node.base.text() == "no voltage base"

    # the window suggests them from the start; Cancel changes nothing
    win.act_circuit.trigger()
    d = _dialog(qtbot, win)
    assert d.bases.text() == "13.8"
    d.reject()
    assert not win.dirty
    win.act_circuit.trigger()
    d = _dialog(qtbot, win)
    with qtbot.waitSignal(win.ctl.tx_done, timeout=T):
        qtbot.mouseClick(d.ok, Qt.MouseButton.LeftButton)
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.act_solve.trigger()
    assert not win.notice.isVisible() and win.vmin == pytest.approx([1.0, 1.0], abs=1e-3)
    assert win.color_mode.currentIndex() == COLOR_VOLTAGE

    # OK without a change is no edit
    depth = len(win.project.session.undo_stack)
    win.act_circuit.trigger()
    d = _dialog(qtbot, win)
    qtbot.mouseClick(d.ok, Qt.MouseButton.LeftButton)
    assert not d.isVisible() if not _deleted(d) else True
    assert len(win.project.session.undo_stack) == depth


def _deleted(d) -> bool:
    from PyQt6 import sip

    return sip.isdeleted(d)
