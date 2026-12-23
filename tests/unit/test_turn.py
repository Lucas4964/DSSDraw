"""Quarter turns and flips, and the angle that the file of the drawing keeps."""

from __future__ import annotations

import json

import numpy as np
import pytest

from dssdraw.layout.elements import place
from dssdraw.layout.turn import turn, turned, turned_angle
from dssdraw.model.circuit import CircuitModel
from dssdraw.project.sidecar import Sidecar

# a - T1 - b - L1 - c, a load at b and at c, a control on T1
ELEMENTS = [("Transformer.t1", ("a", "b"), 3, 1, ()), ("Line.l1", ("b", "c"), 3, 1, ()), ("Load.d1", ("b",), 3, 1, ()),
            ("Load.d2", ("c",), 3, 1, ()), ("RegControl.r1", ("b",), 3, 1, ())]
T1, L1, D1, D2, R1 = range(5)
A, B, C = range(3)


@pytest.fixture
def drawn():
    """The circuit with the buses in a row (y down), ten steps apart."""
    m = CircuitModel.from_topology({"bus_names": ["a", "b", "c"], "elements": ELEMENTS, "targets": [(R1, "Transformer.t1")]})
    px, py = np.array([0.0, 100.0, 200.0]), np.zeros(3)

    def symbols(layout=None):
        return place(m, px, -py, 80.0, layout or {})

    return m, px, py, symbols


def test_quarter_turns():
    assert [turned(0, 3, h) for h in "RLF"] == [(-3, 0), (3, 0), (0, 3)] and turned(2, 1, "F") == (-2, 1)
    assert turned(0, 3, "F", upright=True) == (0, -3)                      # what hangs down goes up
    assert [turned_angle(0, h) for h in "RLF"] == [270, 90, 180] and turned_angle(90, "F", upright=True) == 270
    for a in (0, 90, 180, 270):
        assert turned_angle(turned_angle(a, "R"), "L") == a and turned_angle(turned_angle(a, "F"), "F") == a


def test_a_load_goes_around_its_bus(drawn):
    m, px, py, symbols = drawn
    layout = {"load.d1": (100.0, -30.0)}
    places = []
    for how in "RRRR":
        t = turn(m, px, py, symbols(layout), how, [], [D1], 10.0)
        assert not t.buses and not t.angles and list(t.elems) == [D1]
        x, y = t.elems[D1]
        places.append((x, y))
        layout["load.d1"] = (x, -y)
    assert places == pytest.approx([(70, 0), (100, -30), (130, 0), (100, 30)])
    # one bus alone: what hangs on it goes around it
    t = turn(m, px, py, symbols(layout), "R", [B], [], 10.0)
    assert not t.buses and t.elems[D1] == pytest.approx((70, 0))


def test_a_transformer_turns_where_it_is(drawn):
    m, px, py, symbols = drawn
    layout, angles = {}, []
    for how in "RRRR":
        s = symbols(layout)
        t = turn(m, px, py, s, how, [], [T1], 10.0)
        assert t.elems[T1] == pytest.approx((50, 0)) and not t.buses
        angles.append(t.angles[T1])
        layout["transformer.t1"] = (50.0, 0.0) + (() if t.angles[T1] is None else (t.angles[T1],))
    assert angles == [270, 180, 90, None]                                  # as its buses are: no angle to keep
    assert not symbols(layout).turned[T1]
    # turned, it keeps its angle wherever its buses go
    s = symbols({"transformer.t1": (50.0, 0.0, 90.0)})
    assert s.turned[T1] and s.angle[T1] == pytest.approx(np.pi / 2)


def test_a_group_turns_around_its_middle(drawn):
    m, px, py, symbols = drawn
    s = symbols({"load.d1": (100.0, -30.0), "load.d2": (200.0, -30.0)})
    t = turn(m, px, py, s, "R", [A, B, C], [], 10.0)
    assert t.pivot == (100, 20) or t.pivot == (100, 10)
    cx, cy = t.pivot
    assert t.buses[B] == pytest.approx((cx + cy, cy))
    assert t.buses[A] == pytest.approx((cx + cy, cy - 100)) and t.buses[C] == pytest.approx((cx + cy, cy + 100))
    assert t.elems[D1] == pytest.approx((cx + cy - 30, cy)) and T1 not in t.elems          # (between its buses it follows them)
    everything = turn(m, px, py, s, "R", [A, B, C], [T1, L1, D1, D2, R1], 10.0)            # and so does the control beside it
    assert everything.elems == t.elems and everything.buses == t.buses
    # four turns end where they began, whatever the rounding of the middle
    was_x, was_y, layout = px.copy(), py.copy(), {"load.d1": (100.0, -30.0), "load.d2": (200.0, -30.0)}
    pivot = None
    for _ in range(4):
        t = turn(m, px, py, symbols(layout), "R", [A, B, C], [], 10.0, pivot)
        pivot = t.pivot
        for j, (x, y) in t.buses.items():
            px[j], py[j] = x, y
        layout.update({m.elem_names[e].lower(): (x, -y) for e, (x, y) in t.elems.items()})
    assert px == pytest.approx(was_x) and py == pytest.approx(was_y) and layout["load.d1"] == pytest.approx((100, -30))


def test_a_control_goes_around_its_element_and_a_line_has_no_place(drawn):
    m, px, py, symbols = drawn
    s = symbols({"regcontrol.r1": (50.0, 30.0)})
    t = turn(m, px, py, s, "R", [], [R1], 10.0)
    assert t.elems[R1] == pytest.approx((80, 0))
    t = turn(m, px, py, s, "R", [], [L1], 10.0)
    assert not t.elems and not t.buses


def test_the_third_number_of_a_position(tmp_path):
    path = tmp_path / "m.dssdraw.json"
    s = Sidecar({"b1": (1.0, 2.0), "transformer.t1": (3.0, 4.0, 270.0)}, 2.5)
    s.save(path)
    assert json.loads(path.read_text())["views"]["schematic"]["elements"] == {"transformer.t1": [3.0, 4.0, 270.0]}
    assert Sidecar.load(path) == s
