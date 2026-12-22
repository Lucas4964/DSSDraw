"""Frame, drag and pick times at several zoom levels (the symbols appear when zoomed in)."""

from __future__ import annotations

import time

import numpy as np
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QImage, QPainter

from dssdraw.viz.network import MAX_SYMBOLS

W, H = 1600, 900
ZOOMS = (1, 4, 8, 11, 16, 23, 32, 64, 128)


def _median(fn, n=5) -> float:
    out = []
    for _ in range(n):
        t = time.perf_counter()
        fn()
        out.append(time.perf_counter() - t)
    return sorted(out)[n // 2]


def measure(scene) -> dict:
    """Worst case over the zoom levels, in seconds, each at the most crowded place of the circuit."""
    net = scene.net
    img = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
    full = net.boundingRect()
    scale = min(W / full.width(), H / full.height())
    out = {"frame": 0.0, "drag": 0.0, "pick": 0.0, "symbols": 0, "detail": []}
    for z in ZOOMS:
        w, h = W / (scale * z), H / (scale * z)
        cell = np.floor(net.sym_x / w * 2) * 1e6 + np.floor(net.sym_y / h * 2)
        values, count = np.unique(cell[net.visible_symbols(w / W)], return_counts=True)
        at = cell == values[np.argmax(count)] if len(values) else np.arange(len(cell)) == 0
        mx, my = np.median(net.sym_x[at]), np.median(net.sym_y[at])
        mid = int(np.argmin(np.hypot(scene.px - mx, scene.py - my)))
        cx, cy = float(scene.px[mid]), float(scene.py[mid])
        src = full if z == 1 else QRectF(cx - w / 2, cy - h / 2, w, h)
        px = w / W
        drawn: list[int] = []
        net._paint_symbols = lambda p, idx, *a: (drawn.append(len(idx)), type(net)._paint_symbols(net, p, idx, *a))

        def frame():
            img.fill(Qt.GlobalColor.white)
            p = QPainter(img)
            scene.render(p, QRectF(0, 0, W, H), src, Qt.AspectRatioMode.IgnoreAspectRatio if z > 1
                         else Qt.AspectRatioMode.KeepAspectRatio)
            p.end()

        def drag():
            scene.preview_move({mid: (cx + px, cy)}, {})
            frame()

        f, d = _median(frame), _median(drag)
        scene.preview_move({mid: (cx, cy)}, {})
        k = np.random.default_rng(1).integers(0, len(scene.px), 20)
        t = time.perf_counter()
        for j in k.tolist():
            net.pick(float(scene.px[j]) + 3 * px, float(scene.py[j]), px)
        pick = (time.perf_counter() - t) / 20
        n = int((net.visible_symbols(px) & (net.sym_x > src.left()) & (net.sym_x < src.right())
                 & (net.sym_y > src.top()) & (net.sym_y < src.bottom())).sum())
        # a fast frame that leaves the symbols out would prove nothing
        assert not 0 < n <= MAX_SYMBOLS or drawn and min(drawn) >= n, (z, n, drawn)
        out["detail"].append((z, n, round(f * 1000, 1), round(d * 1000, 1), round(pick * 1000, 2)))
        out["frame"], out["drag"], out["pick"] = max(out["frame"], f), max(out["drag"], d), max(out["pick"], pick)
    del net._paint_symbols
    return out
