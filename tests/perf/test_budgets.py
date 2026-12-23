"""Performance budgets (plan, section 7) on the IEEE 8500-node feeder."""

from __future__ import annotations

import time

import pytest
from PyQt6.QtWidgets import QApplication

from frames import measure
from dssdraw.sim.studies import StudySpec
from dssdraw.ui.main_window import MainWindow
from dssdraw.ui.recording import READY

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

    # the tables of the elements: another element <= 50 ms, another quantity of all of them <= 200 ms
    win.show()
    win.act_results.trigger()
    qtbot.waitUntil(lambda: win.results.elements.values is not None, timeout=T)
    e, box = win.results.elements, win.results.elements.quantity
    win.results.tabs.setCurrentWidget(e)
    e._pick("")
    e._fill()

    def choose(title: str) -> None:
        box.setCurrentIndex(next(k for k in range(box.count()) if getattr(box.itemData(k), "title", "") == title))
        box.activated.emit(box.currentIndex())

    def worst(actions) -> float:
        out = []
        for act in actions:
            t = time.perf_counter()
            act()
            while e._asking:                          # (an instant, or an element in time: its engine gives it)
                QApplication.processEvents()
            e.table.viewport().repaint()
            out.append(time.perf_counter() - t)
        return max(out)

    assert e.table.model().rowCount() > 6000
    everything = worst([lambda title=title: choose(title) for title in ("Current (A)", "Active Power (kW)", "Summary")])
    lines = [("Line", n) for n in win.project.objects["Line"][:2000:100]]
    one = worst([lambda who=who: e.follow(*who) for who in lines])
    print(f"8500: another quantity of all {everything * 1000:.0f} ms, another element {one * 1000:.0f} ms")
    assert everything <= 0.2 and one <= 0.05

    # the 24 hours of a day <= 5 s; then another hour of all of them <= 200 ms, and another element <= 50 ms
    e.follow()
    e._pick("")
    e._fill()
    with qtbot.waitSignal(win.ctl.solved, timeout=T):
        win.ctl.run_study(StudySpec("Daily", number=24, stepsize="1h"))
    t = time.perf_counter()
    qtbot.waitUntil(lambda: e.instants is win.ctl.recording and e.instants.state == READY, timeout=T)
    t_day = time.perf_counter() - t

    def hour(k: int) -> None:
        e.hour.setCurrentIndex(k)
        e.hour.activated.emit(k)

    another = worst([lambda k=k: hour(k) for k in (3, 11, 17)])
    e._pick("Line." + lines[-1][1])
    e._fill()
    one = worst([lambda who=who: e.follow(*who) for who in lines])
    assert e.table.model().rowCount() == 24
    print(f"8500, 24 hours: recorded in {t_day:.2f} s, another hour of all {another * 1000:.0f} ms, another element {one * 1000:.0f} ms")
    assert t_day <= 5 and another <= 0.2 and one <= 0.05
    win.close()
