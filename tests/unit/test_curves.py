"""What the Elements tab says of the instants: their texts, how many there will be, and the scales of the curves."""

from __future__ import annotations

import numpy as np
import pytest
from matplotlib.figure import Figure

from dssdraw.results.quantities import Values
from dssdraw.sim.studies import MODES, how_many
from dssdraw.ui.chart import _scale, _whole
from dssdraw.ui.recording import _texts


def test_the_texts_of_the_instants():
    """As many decimals as tell one from the next."""
    texts = lambda *at: _texts(np.array(at, float))
    assert texts(1, 2, 24) == ["1", "2", "24"] and texts(0.25, 0.5, 1) == ["0.25", "0.50", "1.00"]
    assert texts(1 / 60, 2 / 60, 1) == ["0.0167", "0.0333", "1.0000"]
    # the seconds of the monitors have 7 figures
    assert texts(*np.float32([0.001, 0.002, 1000.001]).tolist()) == ["0.001", "0.002", "1000.001"]
    assert texts(1, 1, 2, 2) == ["1", "1", "2", "2"] and texts(5) == ["5"]


def test_how_many_instants():
    assert {w: how_many(w, 7) for w in MODES} == {
        "Snapshot": 1, "Daily": 7, "Yearly": 7, "PeakDay": 24, "DutyCycle": 7, "Time": 7, "Dynamic": 7, "FaultStudy": 1, "Harmonic": 30,
        "HarmonicT": 7, "Direct": 1, "M1": 7, "M2": 7, "M3": 7, "MF": 7, "LD1": 576, "LD2": 24}


def _limits(*y: float, decimals: int = 1, steps: int = 5, angle: bool = False, from_zero: bool = False) -> tuple[list[float], tuple]:
    ax = Figure().add_subplot()
    _scale(ax, np.array(y, float), decimals, steps, angle, from_zero)
    return ax.get_yticks().tolist(), ax.get_ylim()


def test_the_scales_end_in_round_numbers():
    assert _limits(2850, 9474) == ([2000, 4000, 6000, 8000, 10000], (2000, 10000))
    assert _limits(-170.2, 95.3, angle=True)[0] == [-180, -120, -60, 0, 60, 120]
    assert _limits(3, np.nan, 157, from_zero=True)[0] == [0, 50, 100, 150, 200]
    for steps, ticks in ((1, [-180, 0, 180]), (2, [-180, 0, 180]), (4, [-180, -90, 0, 90, 180])):                   # low windows
        assert _limits(-170.2, 95.3, angle=True, steps=steps)[0] == ticks
    assert _limits(-179.9, 180, angle=True)[1] == (-180, 180) and _limits(178.2, 179.7, angle=True)[1] == (178, 180)
    # everything is inside, also when there is nothing
    for y in ((0.98, 1.05), (-3.0, -2.0), (1e-3, 2e-3), (np.nan, np.nan), (0, 0)):
        _ticks, (low, high) = _limits(*y, decimals=4)
        assert low < high and all(low <= x <= high for x in y if x == x)


def test_what_is_constant_in_the_table_looks_constant():
    _ticks, (low, high) = _limits(18.1946, 18.1951)                                               # 18.2 in every row
    assert high - low >= 1 and low < 18.19 < high
    assert _limits(0, 0, 0, decimals=0)[0] == [-1, 0, 1] and _limits(-1, 0, decimals=0)[0] == [-1, 0]            # taps
    assert _limits(0, 0, decimals=1, from_zero=True)[1][0] == 0


def test_an_angle_does_not_cross_the_chart():
    at, y = _whole(np.arange(4.0), np.array([170, 179, -178, -170.0]), True)
    assert at[[0, 1, 3, 4]].tolist() == [0, 1, 2, 3] and y[[0, 1, 3, 4]].tolist() == [170, 179, -178, -170] and np.isnan(y[2])
    assert _whole(np.arange(2.0), np.array([500, -500.0]), False)[1].tolist() == [500, -500]


def test_the_size_of_a_recording():
    """8 bytes and those of its values for each monitor: the voltages and the currents (magnitude and angle), the
    losses of what has two ends, the tap of each winding, the steps of a capacitor and the state variables."""
    shape = np.array([(2, 3, 3), (1, 4, 3), (2, 4, 3), (1, 3, 3), (1, 1, 1)])
    size = int((shape[:, 0] * shape[:, 1]).sum())
    v = Values(dict(
        names=["Line.l", "Load.l", "Transformer.t", "Capacitor.c", "PVSystem.p"],
        buses=[("a", "b"), ("b",), ("b", "c"), ("c",), ("c",)], shape=shape, times=1.0, bases={"a": 1.0, "b": 1.0, "c": 1.0},
        nodes=np.array([1, 2, 3, 1, 2, 3, 1, 2, 3, 0, 1, 2, 3, 0, 1, 2, 3, 0, 1, 2, 3, 1]), v=np.ones(size, complex), i=np.ones(size, complex),
        amps=np.zeros((5, 2)), losses=np.array([1, np.nan, 1, 0, np.nan], complex), taps={2: np.ones((2, 4))}, steps={3: np.array([1.0, 0.0])},
        variables={4: (("Irradiance", "PanelkW", "P_TFactor"), np.ones(3))}, node_names=["a.1", "b.1", "c.1"], node_v=np.ones(3, complex)))
    assert v.recorded == 5 * 8 + 16 * size + 2 * (8 + 8) + 2 * (8 + 4) + (8 + 2 * 4) + (8 + 3 * 4)


@pytest.mark.parametrize("word", ["Daily", "Yearly", "DutyCycle"])
def test_the_number_is_the_one_that_was_asked(word):
    assert how_many(word, 8760) == 8760
