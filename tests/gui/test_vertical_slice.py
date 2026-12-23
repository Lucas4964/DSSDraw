"""M3 vertical slice: open -> view -> inspect -> solve -> coloured results."""

from __future__ import annotations

import numpy as np
import pytest

from dssdraw.ui.main_window import COLOR_LOADING, COLOR_VOLTAGE, MainWindow

T = 120_000  # ms


@pytest.fixture
def window(qtbot):
    win = MainWindow()
    qtbot.addWidget(win)
    with qtbot.waitSignal(win.ctl.schema_ready, timeout=T):
        win.ctl.start()
    yield win
    win.close()


def _open(qtbot, win, master):
    with qtbot.waitSignal(win.ctl.project_loaded, timeout=T):
        win.ctl.open(master)
    return win.project


def test_open_inspect_solve_ieee13(qtbot, window, case_copy):
    win = window
    p = _open(qtbot, win, case_copy("ieee13"))
    m = p.model
    assert m.n_buses >= 15 and len(m.branch_elem) >= 12
    drawn = set(win.scene.net.seg_elem.tolist())                 # every branch element has its line or wires
    assert drawn == set(m.branch_elem.tolist()) and np.isfinite(win.scene.net.x2).all()
    assert win.library.topLevelItemCount() == 10
    assert "Line" in p.objects and "650632" in p.objects["Line"]

    # inspect: generic property table straight from the engine + provenance
    win._select_object("Line", "650632")
    qtbot.waitUntil(lambda: win.props.current == ("Line", "650632"), timeout=T)
    win.props.set_show_all(True)
    assert win.props.table.rowCount() == len(win.ctl.schema.cls("Line").properties) - 2          # (without its two buses)
    assert win.props.value("bus1").lower().startswith("rg60") and win.props.value("linecode").lower() == "mtx601"
    assert win.props.terminals.rowCount() == 2 and "IEEE13Nodeckt.dss:" in win.props.name.toolTip()
    assert win.scene.sel.boundingRect().isValid()

    # solve on the Study engine and colour by voltage
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.ctl.solve()
    assert win.ctl.results["converged"]
    assert np.nanmin(win.vmin) > 0.9 and np.nanmax(win.vmax) < 1.1
    assert win.color_mode.currentIndex() == COLOR_VOLTAGE and win.scene.net.overlay is not None
    win.color_mode.setCurrentIndex(COLOR_LOADING)
    assert win.scene.net.overlay is not None
    assert win.results.table.rowCount() == m.n_buses and win.results.table.item(0, 0).text() == "611"

    # solved values now appear next to the defined ones
    win._select_object("Transformer", "reg1")
    qtbot.waitUntil(lambda: win.props.current == ("Transformer", "reg1"), timeout=T)
    head = win.props.table.horizontalHeaderItem
    c = next(c for c in range(win.props.table.columnCount()) if head(c).text() == "SOLVED")
    assert not win.props.table.isColumnHidden(c)                 # the tap moved

    # picking on the canvas selects the element under the cursor
    net, e = win.scene.net, m.elem_index["line.650632"]
    k = int(np.flatnonzero(net.seg_elem == e)[0])
    x, y = (net.x1[k] + net.x2[k]) / 2, (net.y1[k] + net.y2[k]) / 2
    assert net.pick(x, y, 1e-6) == ("element", e)

    # native console on the Study engine
    got = []
    with qtbot.waitSignal(win.ctl.busy, timeout=T, check_params_cb=lambda on, _t: not on):
        win.ctl.console("? Line.650632.length", got.append)
    qtbot.waitUntil(lambda: bool(got), timeout=T)
    assert float(got[0].result) == pytest.approx(2000)


def test_open_geographic_and_auto_layout(qtbot, window, case_copy, tmp_path):
    win = window
    p = _open(qtbot, win, case_copy("ieee123"))             # no BusCoords in the master: auto layout
    assert p.model.bus_defined.sum() == 0
    assert np.isfinite(win.scene.px).all() and len(set(np.round(win.scene.px, 6))) > 5
    p = _open(qtbot, win, case_copy("ieee13"))              # master loads IEEE13Node_BusXY.csv
    assert p.model.bus_defined.sum() > 0
