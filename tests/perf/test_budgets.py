"""Performance budgets (plan, section 7) on the IEEE 8500-node feeder."""

from __future__ import annotations

import time

import pytest

from frames import measure
from dssdraw.ui.main_window import MainWindow

pytestmark = pytest.mark.perf
T = 120_000


def test_8500_open_render_pick(qtbot, case_copy):
    win = MainWindow()
    qtbot.addWidget(win)
    with qtbot.waitSignal(win.ctl.schema_ready, timeout=T):
        win.ctl.start()
    master = case_copy("ieee8500")
    qtbot.wait(1500)                                  # let the pool warm a spare engine
    t0 = time.perf_counter()
    with qtbot.waitSignal(win.ctl.project_loaded, timeout=T):
        win.ctl.open(master)
    t_open = time.perf_counter() - t0
    assert t_open <= 3.0, f"open took {t_open:.2f} s"

    # frames, also while dragging (>= 30 fps -> <= 33 ms), and picking <= 30 ms, at every zoom
    r = measure(win.scene)
    print("\n8500 (zoom, symbols, frame, drag, pick ms):", *r["detail"])
    frame, per_pick = r["frame"], r["pick"]
    assert frame <= 0.033 and r["drag"] <= 0.033, r["detail"]
    assert per_pick <= 0.030, r["detail"]

    # property panel <= 100 ms
    t = time.perf_counter()
    win._select_object("Line", win.project.objects["Line"][100])
    t_props = time.perf_counter() - t
    assert t_props <= 0.1, f"property panel {t_props * 1000:.0f} ms"
    print(f"\n8500: open {t_open:.2f} s, worst frame {frame * 1000:.1f} ms, drag {r["drag"] * 1000:.1f} ms, pick {per_pick * 1000:.2f} ms, "
          f"props {t_props * 1000:.0f} ms")
    win.close()
