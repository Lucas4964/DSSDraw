"""M9: 100k-element budgets on a synthetic feeder (13 copies of IEEE 8500)."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

from frames import measure

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from make_synthetic import build  # noqa: E402

from dssdraw.engine.pool import EnginePool  # noqa: E402
from dssdraw.model.circuit import CircuitModel  # noqa: E402
from dssdraw.project.session import ProjectSession  # noqa: E402
from dssdraw.schema.registry import load_schema  # noqa: E402
from dssdraw.viz.scene import CircuitScene  # noqa: E402

pytestmark = pytest.mark.perf


def test_100k_open_render_pick(qtbot, tmp_path):
    master = build(tmp_path / "syn", 13)
    pool = EnginePool(spares=1, statement_timeout=60.0)
    s = ProjectSession(master, load_schema(), pool)
    try:
        t0 = time.perf_counter()
        s.open()
        model = CircuitModel.from_topology(s.engine.call("topology"))
        scene = CircuitScene()
        scene.load(model)
        t_open = time.perf_counter() - t0
        assert len(model.elem_names) > 75_000 and not s.doc.report.errors
        r = measure(scene)
        print(f"\n100k: open {t_open:.1f} s; (zoom, symbols, frame, drag, pick ms):", *r["detail"])
        assert r["frame"] <= 0.033 and r["pick"] <= 0.030, r["detail"]
        assert t_open <= 10.0, f"open {t_open:.1f} s"           # plan budget
    finally:
        s.close()
        pool.close()
