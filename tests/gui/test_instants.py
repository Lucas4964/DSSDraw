"""The Elements tab along the time: a row for each instant, the hour of all of them, the curves; and the recording
that gives them, which can be stopped at any time and never touches the circuit."""

from __future__ import annotations

import numpy as np
import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest

from conftest import DAILY
from dssdraw.project.planner import SetProperty
from dssdraw.ui import recording
from dssdraw.ui.recording import NEW, OVER, READY, RUNNING
from test_element_values import ALL, LEFT, _cells, _click, _results, _shown, _titles, _turn
from test_navigation import T, _open, window  # noqa: F401
from test_symbols import _change, _sources

HOURS = [str(h) for h in range(1, 25)]


def _study(qtbot, win, mode: str, number: str = "") -> None:
    """With the Simulation tab and F2; as many instants as the mode has, if nobody says it."""
    page = win.side.simulation
    page.mode.setCurrentText(mode)
    page.number.setText(number)
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.act_solve.trigger()


def _ready(qtbot, e) -> None:
    qtbot.waitUntil(lambda: e.instants is not None and e.instants.state == READY and not e._asking, timeout=T)


@pytest.fixture
def day(qtbot, window, tmp_path):  # noqa: F811
    """The 24 hours of a line and a load, with a Monitor on the line."""
    (tmp_path / "d.dss").write_bytes(DAILY)
    _open(qtbot, window, tmp_path / "d.dss")
    _study(qtbot, window, "Daily")
    _results(qtbot, window)
    _ready(qtbot, window.results.elements)
    return window.results.elements


def test_a_row_for_each_hour(qtbot, window, day):  # noqa: F811
    e = day
    _turn(e.classes, "Line")
    _click(e, "l1")
    _turn(e.quantity, "Apparent Power (kVA)")
    qtbot.waitUntil(lambda: len(_cells(e)) == 24, timeout=T)
    assert _titles(e) == ["Hour", "SA", "SB", "SC", "S total", "SA (°)", "SB (°)", "SC (°)", "S total (°)"]
    rows = _cells(e)
    assert [r[0] for r in rows] == HOURS and _shown(e) == ("Line", "l1", "Apparent Power (kVA)", "1: sourcebus")
    # what the Monitor of the circuit itself recorded there
    own = window.ctl.results["monitors"]["m1"]
    assert [h.strip() for h in own["header"][:2]] == ["S1 (kVA)", "Ang1"]
    mine = np.array([[float(x) for x in r[1:4] + r[5:8]] for r in rows])
    assert mine == pytest.approx(np.array(own["channels"])[[0, 2, 4, 1, 3, 5]].T, abs=0.0501)
    assert float(rows[3][4]) < 0.4 * float(rows[16][4])                       # the load has its curve

    # the same element, whatever is asked of it; and a bus
    _turn(e.quantity, "Losses (%)")
    assert _titles(e) == ["Hour", "Total"] and len(_cells(e)) == 24
    _turn(e.classes, "Bus")
    _click(e, "b2")
    _turn(e.quantity, "Phase Voltage (pu)")
    qtbot.waitUntil(lambda: _titles(e)[0] == "Hour", timeout=T)
    volts = [float(r[1]) for r in _cells(e)]
    assert len(volts) == 24 and volts[16] < volts[3] < 1

    # sorted by a value, and by the hour again
    h = e.table.horizontalHeader()
    for c in (1, 0):
        QTest.mouseClick(h.viewport(), LEFT, pos=h.viewport().rect().topLeft() + type(h.pos())(h.sectionViewportPosition(c) + 8, 8))
        column = [float(r[c]) for r in _cells(e)]
        assert column == sorted(column)
    assert [r[0] for r in _cells(e)] == HOURS


def test_the_hour_of_all_of_them(qtbot, day):
    e = day
    assert _shown(e) == ("(all classes)", ALL, "Summary", "") and e.hour.isVisible() and e.hour_label.text() == "Hour"
    assert e.hour.currentText() == "24" and [e.hour.itemText(k) for k in range(e.hour.count())] == HOURS
    _turn(e.classes, "Load")
    last = _cells(e)
    assert last[0][0] == "l" and not e.graph.isVisible()
    _turn(e.hour, "17")
    qtbot.waitUntil(lambda: _cells(e) != last, timeout=T)
    assert _cells(e)[0][1] == "3000.0"                                        # its kW, in the hour of the largest load
    # another quantity of the same hour; then the element: its row is the same
    _turn(e.quantity, "Current (A)")
    qtbot.waitUntil(lambda: _titles(e)[1] == "IA", timeout=T)
    of_all = _cells(e)[0][1:]
    _click(e, "l")
    qtbot.waitUntil(lambda: len(_cells(e)) == 24, timeout=T)
    assert not e.hour.isVisible() and _cells(e)[16][1:] == of_all
    # the hour is still there for another class
    _turn(e.classes, "Line")
    assert e.hour.isVisible() and e.hour.currentText() == "17"


def test_the_curves(qtbot, window, day):  # noqa: F811
    win, e = window, day
    _turn(e.classes, "Line")
    _click(e, "l1")
    qtbot.waitUntil(lambda: len(_cells(e)) == 24, timeout=T)
    assert _shown(e)[2] == "Summary" and not e.graph.isVisible()              # each column has its own unit
    _turn(e.quantity, "Current (A)")
    assert e.graph.isVisible() and e.table.isVisible() and e.curves is None
    QTest.mouseClick(e.graph, LEFT)
    assert e.graph.isChecked() and not e.table.isVisible() and e.curves.isVisible()
    # the magnitudes, and the angles below, with the same hours
    above, below = e.curves.fig.axes
    assert [above.get_ylabel(), below.get_ylabel(), below.get_xlabel()] == ["Current (A)", "Angle (°)", "Hour"]
    cells = _cells(e)
    for ax, first in ((above, 1), (below, 5)):
        for k, line in enumerate(ax.lines):
            assert line.get_xdata().tolist() == list(range(1, 25))
            assert line.get_ydata().tolist() == pytest.approx([float(r[first + k] or "nan") for r in cells], abs=0.0501, nan_ok=True)
        low, high = ax.get_ylim()
        assert all(low <= y <= high for line in ax.lines for y in line.get_ydata() if np.isfinite(y))
    assert [t.get_text() for t in above.get_legend().get_texts()] == ["IA", "IB", "IC", "I residual"]
    assert len({line.get_color() for line in above.lines}) == 4 and below.get_legend() is None
    # with no height for one over the other, they are side by side
    where = lambda: [ax.get_position() for ax in e.curves.fig.axes]
    assert where()[0].y0 > where()[1].y1
    was = win.results_dock.size()
    win.results_dock.resize(was.width() + 100, 260)
    qtbot.waitUntil(lambda: where()[0].x1 < where()[1].x0, timeout=T)
    assert [ax.get_xlabel() for ax in e.curves.fig.axes] == ["Hour", "Hour"]
    win.results_dock.resize(was)
    qtbot.waitUntil(lambda: where()[0].y0 > where()[1].y1, timeout=T)
    # it stays pressed: for another quantity and another element, but not where it makes no sense
    _turn(e.quantity, "Active Power (kW)")
    assert len(e.curves.fig.axes) == 1 and e.curves.isVisible()
    _click(e, ALL)
    assert not e.graph.isVisible() and e.table.isVisible() and not e.curves.isVisible()
    _turn(e.classes, "Load")
    _click(e, "l")
    qtbot.waitUntil(lambda: e.curves.isVisible() and not e._asking, timeout=T)
    assert e.graph.isVisible() and e.curves.fig.axes[0].get_ylabel() == "Active Power (kW)"
    # the table again, with the keyboard
    e.graph.setFocus()
    QTest.keyClick(e.graph, Qt.Key.Key_Space)
    assert e.table.isVisible() and not e.curves.isVisible() and len(_cells(e)) == 24


def test_the_circuit_does_not_have_the_monitors(qtbot, window, day, tmp_path):  # noqa: F811
    win = window
    assert (tmp_path / "d.dss").read_bytes() == DAILY and not win.dirty
    assert win.ctl.study.call("class_names")["Monitor"] == ["m1"] and win.project.objects["Monitor"] == ["m1"]
    said = []
    win.ctl.console("export monitors all", said.append)
    qtbot.waitUntil(lambda: bool(said), timeout=T)
    assert not said[0].error_code and [p.name for p in tmp_path.glob("*_Mon_*")] == ["d_Mon_m1_1.csv"]
    assert day.instants.engine.pid != win.ctl.study.pid


def test_nothing_is_recorded_until_it_is_looked_at(qtbot, window, tmp_path):  # noqa: F811
    win = window
    (tmp_path / "d.dss").write_bytes(DAILY)
    _open(qtbot, win, tmp_path / "d.dss")
    _study(qtbot, win, "Daily")
    e = win.results.elements
    win.act_results.trigger()
    qtbot.wait(300)
    assert win.results_dock.isVisible() and not e.isVisible() and e.instants.engine is None and not win.ctl.study_running
    _results(qtbot, win)
    _ready(qtbot, e)
    # looked at while the next calculation is running: when that one is stopped
    win.results_dock.close()
    _study(qtbot, win, "Daily", "12")
    win.side.simulation.mode.setCurrentText("Yearly")
    win.side.simulation.number.setText("8000000")
    win.act_solve.trigger()
    win.act_results.trigger()
    qtbot.wait(300)
    assert e.isVisible() and win.ctl.study_running and e.instants.state == NEW
    win.act_solve.trigger()
    _ready(qtbot, e)
    assert e.hour.count() == 12
    # one instant: there is nothing to record
    _study(qtbot, win, "Snapshot")
    qtbot.waitUntil(lambda: e.instants is win.ctl.recording, timeout=T)
    assert e.instants.state == OVER and not e.notice.isVisible() and not e.hour.isVisible()
    _turn(e.classes, "Line")
    _click(e, "l1")
    assert len(_cells(e)) == 1 and _titles(e)[0] != "Hour" and not e.graph.isVisible()


def _long(qtbot, win, master) -> None:
    """Many hours, and the recording of them has begun."""
    if win.project is None:
        _open(qtbot, win, master)
    _study(qtbot, win, "Yearly", "6000")
    _results(qtbot, win)
    e = win.results.elements
    qtbot.waitUntil(lambda: e.instants.state == RUNNING and e.instants.engine is not None, timeout=T)


def test_the_recording_can_be_stopped(qtbot, window, case_copy):  # noqa: F811
    win, e, errors = window, window.results.elements, []
    win.ctl.message.connect(lambda level, text: errors.append(text) if level == "error" else None)
    _long(qtbot, win, case_copy("ieee123"))
    assert "Stop" in win.act_solve.text() and win.ctl.study_running
    qtbot.waitUntil(lambda: e.notice.isVisible(), timeout=T)
    assert e.notice.text().startswith("Recording") and len(_cells(e)) == len(e.values.every)      # the last hour, meanwhile
    engine = e.instants.engine
    win.act_solve.trigger()
    assert e.instants.state == OVER and not engine.alive and "Solve" in win.act_solve.text() and not win.ctl.study_running
    assert e.notice.isVisible() and "not recorded" in e.notice.text() and not e.hour.isVisible()
    _turn(e.classes, "Line")
    _click(e, "l10")
    assert len(_cells(e)) == 1 and win.ctl.results is not None and win.ctl.study.alive
    # solved again, they are recorded
    _study(qtbot, win, "Daily")
    _ready(qtbot, e)
    qtbot.waitUntil(lambda: len(_cells(e)) == 24, timeout=T)
    assert not e.notice.isVisible() and errors == []


def test_a_change_of_the_circuit_ends_it(qtbot, window, case_copy):  # noqa: F811
    win, e, errors = window, window.results.elements, []
    win.ctl.message.connect(lambda level, text: errors.append(text) if level == "error" else None)
    edit = lambda kw: win._apply_edits("kW", [SetProperty("Load", "s1a", "kW", kw)], lambda ok, error: None)
    _long(qtbot, win, case_copy("ieee123"))
    engine = e.instants.engine
    _change(qtbot, win, lambda: edit("41"))
    assert e.instants.state == OVER and not engine.alive and not win.ctl.study_running and "Solve" in win.act_solve.text()
    # the results again, with a change that was not taken yet: solved, and recorded, with it
    _long(qtbot, win, None)
    edit("42")
    win.act_results.trigger()
    page = win.side.simulation
    page.mode.setCurrentText("Daily")
    qtbot.waitUntil(lambda: win.ctl.results is not None and e.instants is win.ctl.recording and e.instants.state in (RUNNING, READY),
                    timeout=T)
    win.ctl.cancel_study()
    _study(qtbot, win, "Daily")
    _ready(qtbot, e)
    _turn(e.classes, "Load")
    _click(e, "s1a")
    _turn(e.quantity, "Active Power (kW)")
    qtbot.waitUntil(lambda: len(_cells(e)) == 24, timeout=T)
    assert _cells(e)[0][1] == "42.0" and errors == []                         # (it was not saved, and the recording has it)
    # what was recorded stays while its results are on the screen
    _change(qtbot, win, lambda: edit("43"))
    assert win.ctl.results is None and e.instants.state == READY
    _click(e, "s2b")
    qtbot.waitUntil(lambda: not e._asking and len(_cells(e)) == 24 and _titles(e)[1] == "PB", timeout=T)
    win.dirty = False


def test_why_there_is_only_the_last_instant(qtbot, window, tmp_path, monkeypatch):  # noqa: F811
    win, e = window, window.results.elements
    master = tmp_path / "d.dss"
    master.write_bytes(DAILY)
    _open(qtbot, win, master)
    # Monte Carlo
    _study(qtbot, win, "M1", "5")
    _results(qtbot, win)
    assert e.notice.isVisible() and "Monte Carlo" in e.notice.text() and e.instants.engine is None
    # too many of them
    monkeypatch.setattr(recording, "LIMIT", 1000)
    _study(qtbot, win, "Daily")
    qtbot.waitUntil(lambda: "24 of this calculation" in e.notice.text(), timeout=T)
    assert "Monitor" in e.notice.text() and e.instants.engine is None and not win.ctl.study_running and not e.hour.isVisible()
    monkeypatch.undo()
    # another program changed the file: what is calculated now is not what is on the screen
    win.results.tabs.setCurrentIndex(0)
    _study(qtbot, win, "Daily")
    master.write_bytes(DAILY.replace(b"kw=3000", b"kw=2999"))
    win.results.tabs.setCurrentWidget(e)
    qtbot.waitUntil(lambda: e.instants.state == OVER, timeout=T)
    assert "did not give the same results" in e.notice.text() and not e.instants.engine.alive
    assert not e.hour.isVisible() and len(_cells(e)) == 3
    master.write_bytes(DAILY)
    # the engine that had them is gone
    _study(qtbot, win, "Daily")
    _ready(qtbot, e)
    e.instants.engine.kill()
    _turn(e.classes, "Line")
    _click(e, "l1")
    qtbot.waitUntil(lambda: e.notice.isVisible(), timeout=T)
    assert "lost" in e.notice.text() and len(_cells(e)) == 1 and not e.graph.isVisible()


def test_what_was_told_in_the_console_is_repeated(qtbot, window, tmp_path):  # noqa: F811
    """A plain Solve goes on from what the engine has: the recording takes the same way."""
    win, e = window, window.results.elements
    (tmp_path / "d.dss").write_bytes(DAILY)
    _open(qtbot, win, tmp_path / "d.dss")
    said = []
    for line in ("set mode=daily number=24", "solve", "set loadmult=0.5", "export summary", "solve"):
        win.ctl.console(line, said.append)
    qtbot.waitUntil(lambda: len(said) == 5, timeout=T)
    assert not any(r.error_code for r in said)
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.act_solve.trigger()
    _results(qtbot, win)
    _ready(qtbot, e)
    assert [line for line, _error in e.instants.commands] == ["set mode=daily number=24", "solve", "set loadmult=0.5", "solve", "solve"]
    _turn(e.classes, "Load")
    _click(e, "l")
    _turn(e.quantity, "Active Power (kW)")
    qtbot.waitUntil(lambda: len(_cells(e)) == 24, timeout=T)
    assert max(float(r[4]) for r in _cells(e)) == pytest.approx(1500, abs=0.1) and _cells(e)[0][0] == "49"
    # but not a file, which may do anything besides
    (tmp_path / "more.dss").write_text("set loadmult=0.4\n")
    win.ctl.console("redirect more.dss", said.append)
    qtbot.waitUntil(lambda: len(said) == 6, timeout=T)
    assert not said[-1].error_code
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.act_solve.trigger()
    qtbot.waitUntil(lambda: e.notice.isVisible(), timeout=T)
    assert "a file that the Console ran" in e.notice.text() and e.instants.engine is None and len(_cells(e)) == 1


def test_seconds_and_frequencies(qtbot, window, tmp_path):  # noqa: F811
    win, e = window, window.results.elements
    (tmp_path / "d.dss").write_bytes(DAILY)
    _open(qtbot, win, tmp_path / "d.dss")
    _study(qtbot, win, "Dynamic", "20")
    _results(qtbot, win)
    _ready(qtbot, e)
    assert e.hour_label.text() == "Time (s)" and e.hour.itemText(0) == "0.001" and e.hour.count() == 20
    _turn(e.classes, "Load")
    _click(e, "l")
    _turn(e.quantity, "Phase Voltage (pu)")
    qtbot.waitUntil(lambda: _titles(e)[0] == "Time (s)", timeout=T)
    _study(qtbot, win, "Harmonic")
    _ready(qtbot, e)
    qtbot.waitUntil(lambda: _titles(e)[0] == "Frequency (Hz)", timeout=T)
    assert [r[0] for r in _cells(e)][:3] == ["60", "180", "300"]
    # bars, not a curve between two harmonics
    QTest.mouseClick(e.graph, LEFT)
    above, _below = e.curves.fig.axes
    assert not above.lines and len(above.patches) == 3 * len(_cells(e))


def test_closed_while_it_records(qtbot, window, case_copy):  # noqa: F811
    _long(qtbot, window, case_copy("ieee123"))
    engine = window.results.elements.instants.engine
    window.close()
    assert not engine.alive
