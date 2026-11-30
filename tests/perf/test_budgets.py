"""Performance budgets (plan, section 7) on the IEEE 8500-node feeder."""

from __future__ import annotations

import time

import pytest
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QImage, QPainter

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

    # full-view frame rendering (>= 30 fps -> <= 33 ms per frame)
    img = QImage(1600, 900, QImage.Format.Format_ARGB32_Premultiplied)
    target = QRectF(0, 0, 1600, 900)
    src = win.scene.net.boundingRect()
    times = []
    for _ in range(5):
        img.fill(Qt.GlobalColor.white)
        painter = QPainter(img)
        t = time.perf_counter()
        win.scene.render(painter, target, src)
        painter.end()
        times.append(time.perf_counter() - t)
    frame = sorted(times)[len(times) // 2]
    assert frame <= 0.033, f"frame {frame * 1000:.1f} ms"

    # picking <= 30 ms
    net = win.scene.net
    t = time.perf_counter()
    for k in range(0, len(net.x1), max(len(net.x1) // 50, 1)):
        net.pick((net.x1[k] + net.x2[k]) / 2, (net.y1[k] + net.y2[k]) / 2, 1e-3)
    per_pick = (time.perf_counter() - t) / 50
    assert per_pick <= 0.030, f"pick {per_pick * 1000:.1f} ms"

    # property panel <= 100 ms
    t = time.perf_counter()
    win._select_object("Line", win.project.objects["Line"][100])
    t_props = time.perf_counter() - t
    assert t_props <= 0.1, f"property panel {t_props * 1000:.0f} ms"
    print(f"\n8500: open {t_open:.2f} s, frame {frame * 1000:.1f} ms, pick {per_pick * 1000:.2f} ms, "
          f"props {t_props * 1000:.0f} ms")
    win.close()
