"""M7 in the UI: run a study, see monitors/meters/profile, colour the diagram by
flow/losses/unbalance, cancel a long study."""

from __future__ import annotations

import pytest

from dssdraw.sim.studies import StudySpec
from dssdraw.ui.main_window import COLOR_FLOW, COLOR_LOSSES, COLOR_UNBALANCE, MainWindow

from conftest import DAILY

T = 60_000


@pytest.fixture
def window(qtbot):
    win = MainWindow()
    qtbot.addWidget(win)
    with qtbot.waitSignal(win.ctl.schema_ready, timeout=T):
        win.ctl.start()
    yield win
    win.dirty = False
    win.close()


def test_study_results_and_overlays(qtbot, window, tmp_path, case_copy):
    win = window
    (tmp_path / "d.dss").write_bytes(DAILY)
    with qtbot.waitSignal(win.ctl.project_loaded, timeout=T):
        win.ctl.open(tmp_path / "d.dss")
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.ctl.run_study(StudySpec("daily", number=24, stepsize="1h"))
    r = win.results
    assert r.monitor.count() == 1 and r.channels.count() >= 2
    assert r.meters.rowCount() > 0 and r.elements.rowCount() >= 1
    assert r.monitor_chart.ax.lines                                  # the monitor is plotted
    for mode in (COLOR_FLOW, COLOR_LOSSES, COLOR_UNBALANCE):
        win.color_mode.setCurrentIndex(mode)
        assert win.scene.net.overlay is not None
    win.color_mode.setCurrentIndex(COLOR_FLOW)
    assert win.scene.net.arrows is not None and win.scene.net.overlay_width is not None

    # cancel a long study: the study engine is killed, the next one works
    with qtbot.waitSignal(win.ctl.project_loaded, timeout=T):
        win.ctl.open(case_copy("ieee123"))
    with qtbot.waitSignal(win.ctl.study_finished, timeout=T) as blocker:
        win.ctl.run_study(StudySpec("yearly", number=8760 * 20, stepsize="1h"))
        qtbot.wait(1500)
        win.ctl.cancel_study()
    assert blocker.args == [False]
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.ctl.run_study(StudySpec("snapshot"))
    assert win.ctl.results["converged"]
