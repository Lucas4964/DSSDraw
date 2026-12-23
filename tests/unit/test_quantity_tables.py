"""How the tables of the Elements tab are written: order, decimals, what is left empty."""

from __future__ import annotations

import numpy as np
import pytest

from dssdraw.results.quantities import NEUTRAL, QUANTITIES, TOTAL, Values, natural

Q = {q.title: q for q in QUANTITIES}
TURN = np.exp(-2j * np.pi / 3 * np.arange(3))                       # A, B, C


def _values(lines: dict[str, tuple], nodes=(1, 2, 3), base: float = 1.0, amps: float = 100.0) -> Values:
    """Lines from the bus a to the bus b: name -> (volts at a, volts at b, amperes)."""
    n = len(nodes)
    v = [x for at_a, at_b, _i in lines.values() for x in (at_a, at_b)]
    i = [x for *_v, x in lines.values()]
    losses = [np.sum((np.asarray(a) - b) * np.conj(c)) for a, b, c in lines.values()]
    return Values(dict(
        names=list(lines), buses=[("a", "b")] * len(lines), shape=np.array([(2, n, n)] * len(lines)),
        nodes=np.tile(nodes, 2 * len(lines)), v=np.concatenate(v).astype(complex),
        i=np.concatenate([part for x in i for part in (np.asarray(x), -np.asarray(x))]).astype(complex),
        amps=np.array([(amps, 1.5 * amps)] * len(lines)), losses=np.array(losses, complex), taps={}, steps={}, variables={}, times=1.0,
        node_names=[f"{b}.{k}" for b in "ab" for k in nodes], node_v=np.concatenate(v[:2]).astype(complex), bases={"a": base, "b": base}))


def _texts(v: Values, title: str, rows=(0,), **how) -> list[list[str]]:
    s = v.sheet(Q[title], list(rows), **how)
    return [[s.text(r, c) for c in range(len(s.titles))] for r in range(len(rows))]


def test_the_order_of_the_names():
    names = ["bus_10", "Bus_2", "sourcebus", "650", "rg60", "611", "bus_2a"]
    assert sorted(names, key=natural) == ["611", "650", "Bus_2", "bus_2a", "bus_10", "rg60", "sourcebus"]
    volts = 1000 * TURN
    v = _values({f"Line.l{k}": (volts, volts, TURN) for k in (10, 9, 1)})
    assert [v.names[r] for r in v.rows("Line")] == ["Line.l1", "Line.l9", "Line.l10"] == [v.names[r] for r in v.rows("")]
    assert v.classes() == ["Bus", "Line"] and [v.names[r] for r in v.rows("Bus")] == ["Bus.a", "Bus.b"]


def test_what_is_written_in_a_cell():
    volts = 1000 * TURN
    v = _values({"Line.big": (volts, 0.99 * volts, 12.3456 * TURN), "Line.small": (volts, volts, 0.00123456 * TURN),
                 "Line.none": (volts, volts, 0 * TURN)})
    assert _texts(v, "Current (A)") == [["12.3", "12.3", "12.3", "0.0", "0.0", "-120.0", "120.0", ""]]   # (the residual has no angle)
    assert _texts(v, "Current (A)", [1])[0][:4] == ["0.00123", "0.00123", "0.00123", "0.00000"]     # three figures of the largest one
    assert _texts(v, "Current (A)", [0, 1], many=True)[1][:3] == ["0.0", "0.0", "0.0"]              # of the largest of the table
    # no "-0.0", and nothing where a power factor or a loss in % would say nothing
    assert _texts(v, "Reactive Power (kvar)") == [["0.0"] * 4]
    assert _texts(v, "Power Factor") == [["1.000"] * 4] and _texts(v, "Power Factor", [2]) == [[""] * 4]
    assert _texts(v, "Losses (%)") == [["1.00"]] and _texts(v, "Losses (%)", [2]) == [[""]]
    assert _texts(v, "Voltage Drop (%)") == [["1.00"] * 3] and _texts(v, "Voltage Drop (V)") == [["10.0"] * 3]
    assert _texts(v, "Phase Voltage (pu)") == [["1.0000"] * 3 + ["0.0", "-120.0", "120.0"]]
    assert _texts(v, "Line Voltage (kV)") == [["1.7321"] * 3 + ["30.0", "-90.0", "150.0"]]
    assert _texts(v, "Loading (% of normal)") == [["12.3"] * 4] and _texts(v, "Loading (% of emergency)") == [["8.2"] * 4]
    # without a voltage base there is nothing in pu, and a line without limits has no loading
    v = _values({"Line.l": (volts, volts, TURN)}, base=0.0, amps=0.0)
    assert _texts(v, "Phase Voltage (pu)") == [[""] * 6] and _texts(v, "Phase Voltage (kV)")[0][:3] == ["1.0000"] * 3
    assert not {"Loading (% of normal)", "Loading (% of emergency)"} & {q.title for q in v.quantities([0])}


def test_the_sign_of_the_power_factor():
    """As in OpenDSS: negative when P and Q have opposite signs."""
    volts = 1000 * TURN
    lagging, leading = (10 * TURN * np.exp(1j * np.radians(a)) for a in (-60, 60))
    v = _values({"Line.a": (volts, volts, lagging), "Line.b": (volts, volts, leading), "Line.c": (volts, volts, -lagging)})
    s = v.sheet(Q["Power Factor"], [0, 1, 2])
    assert s.titles == ["PFA", "PFB", "PFC", "PF total"]
    np.testing.assert_allclose(s.data, [[0.5] * 4, [-0.5] * 4, [0.5] * 4])
    angles = v.sheet(Q["Apparent Power (kVA)"], [0, 1, 2]).data[:, 4:]
    np.testing.assert_allclose(angles, [[60] * 4, [-60] * 4, [-120] * 4])


def test_the_fourth_node():
    """It is the neutral, unless the circuit numbers its nodes further."""
    volts = np.array([1000, 1000, 1000, 5])
    v = _values({"Line.l": (volts, volts, np.ones(4))}, nodes=(1, 2, 3, 4))
    s = v.sheet(Q["Phase Voltage (kV)"], [0])
    assert s.titles[:4] == ["VA", "VB", "VC", "VN"] and s.places[:4] == [1, 2, 3, NEUTRAL]
    v = _values({"Line.l": (volts, volts, np.ones(4))}, nodes=(3, 4, 5, 6))
    assert v.sheet(Q["Phase Voltage (kV)"], [0]).titles[:4] == ["VC", "V4", "V5", "V6"]
    assert v.sheet(Q["Active Power (kW)"], [0]).places == [3, 4, 5, 6, TOTAL]


@pytest.mark.parametrize("title", list(Q))
def test_nothing_to_show_is_not_an_error(title):
    v = _values({"Line.dead": (np.zeros(3), np.zeros(3), np.zeros(3))})
    for rows, many in ([0], False), ([0], True), ([], True), (v.rows("Bus"), True):
        s = v.sheet(Q[title], rows, many=many)
        assert s.data.shape == (len(rows), len(s.titles)) and not np.isinf(s.data).any()
