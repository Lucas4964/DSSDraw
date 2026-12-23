"""examples/ieee13: the feeder of the OpenDSS distribution as it is, with its drawing."""

from __future__ import annotations

from itertools import combinations
from math import dist

import pytest

from conftest import BETA, CORPUS, DISTRIB, corpus_available
from dssdraw.project.sidecar import Sidecar, sidecar_path

EXAMPLE = BETA / "examples" / "ieee13" / "IEEE13Nodeckt.dss"

pytestmark = pytest.mark.compat


def test_the_drawing_has_a_place_for_everything(engines):
    e = engines()
    assert e.call("compile_native", str(EXAMPLE))[0] == 0
    r = e.call("solution_results", ("Line.",))
    buses = {n.partition(".")[0].lower() for n in r["node_names"]}
    assert r["converged"] and len(buses) == 16

    drawing = Sidecar.load(sidecar_path(EXAMPLE))
    places = drawing.positions
    assert drawing.unit == 60 and {k for k in places if "." not in k} == buses
    names = e.call("class_names")
    beside = {f"{c}.{n}".lower() for c in ("Load", "Capacitor", "Vsource") for n in names[c]}
    assert {k for k in places if "." in k} == beside | {f"transformer.reg{k}" for k in (1, 2, 3)}
    assert min(dist(a[:2], b[:2]) for a, b in combinations(places.values(), 2)) > 20       # nothing over another thing


@pytest.mark.skipif(not corpus_available(), reason="OpenDSS-master/Distrib not available")
def test_its_files_are_the_ones_of_opendss():
    theirs = DISTRIB / CORPUS["ieee13"]
    for f in (EXAMPLE.name, "IEEELineCodes.DSS", "IEEE13Node_BusXY.csv"):
        assert EXAMPLE.with_name(f).read_text().split("\n") == theirs.with_name(f).read_text().split("\n")
    assert EXAMPLE.with_name("License.txt").read_text() == (DISTRIB / "License.txt").read_text()
