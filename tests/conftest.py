from __future__ import annotations

import shutil
from pathlib import Path

import pytest

BETA = Path(__file__).resolve().parents[1]
DISTRIB = BETA / "OpenDSS-master" / "Distrib"

# Reference circuits (the 2017-era copies shipped in the reference tree; they
# run unchanged on the official 11.x engine).  Paths relative to DISTRIB.
CORPUS: dict[str, str] = {
    "ieee4_yy": "IEEETestCases/4Bus-YY-Bal/4Bus-YY-Bal.DSS",
    "ieee4_dy": "IEEETestCases/4Bus-DY-Bal/4Bus-DY-Bal.DSS",
    "ieee4_grdyd": "IEEETestCases/4Bus-GrdYD-Bal/4Bus-GrdYD-Bal.DSS",
    "ieee4_oyod": "IEEETestCases/4Bus-OYOD-Bal/4Bus-OYOD-Bal.DSS",
    "ieee4_oyod_unbal": "IEEETestCases/4Bus-OYOD-UnBal/4bus-OYOD-UnBal.dss",
    "ieee13": "IEEETestCases/13Bus/IEEE13Nodeckt.dss",
    "ieee34_mod1": "IEEETestCases/34Bus/ieee34Mod1.dss",
    "ieee34_run": "IEEETestCases/34Bus/Run_IEEE34Mod1.dss",
    "ieee37": "IEEETestCases/37Bus/ieee37.dss",
    "ieee123": "IEEETestCases/123Bus/IEEE123Master.dss",
    "ieee123_run": "IEEETestCases/123Bus/Run_IEEE123Bus.DSS",
    "ieee8500": "IEEETestCases/8500-Node/Master.dss",
    "ieee8500_run": "IEEETestCases/8500-Node/Run_8500Node.dss",
    "epri_ckt5": "EPRITestCircuits/ckt5/Master_ckt5.dss",
    "epri_ckt7": "EPRITestCircuits/ckt7/Master_ckt7.dss",
    "epri_ckt24": "EPRITestCircuits/ckt24/master_ckt24.dss",
    "lv_test": "IEEETestCases/LVTestCase/Master.dss",
    "gic": "Examples/GICExample/GIC_Example.dss",
}


# Small daily study circuit (LoadShape, Monitor, EnergyMeter) shared by study tests.
DAILY = b"""clear
new circuit.d basekv=12.47 phases=3
new loadshape.day npts=24 interval=1 mult=[0.3 0.3 0.3 0.3 0.35 0.4 0.5 0.6 0.7 0.8 0.85 0.9 0.9 0.85 0.85 0.9 1 1 0.95 0.9 0.8 0.6 0.45 0.35]
new line.l1 bus1=sourcebus bus2=b2 length=2 units=km
new load.l bus1=b2 kv=12.47 kw=3000 pf=0.95 daily=day
new monitor.m1 element=line.l1 terminal=1 mode=1
new energymeter.em element=line.l1 terminal=1
set voltagebases=[12.47]
calcv
"""


def corpus_available() -> bool:
    return DISTRIB.is_dir()


@pytest.fixture(autouse=True)
def _own_settings(tmp_path_factory, monkeypatch):
    """The tests never read or change the user's preferences, recovery copies or log.  What they
    drag stays exactly where the mouse leaves it (test_view.py turns the grid on)."""
    own = tmp_path_factory.mktemp("own")
    (own / "settings.ini").write_text("[view]\nsnap=false\n")
    monkeypatch.setenv("DSSDRAW_SETTINGS", str(own / "settings.ini"))
    monkeypatch.setenv("DSSDRAW_DATA", str(own / "dssdraw-data"))


@pytest.fixture(autouse=True)
def _own_look(request):
    """The windows look as in the program (the sizes of the texts and of the lines depend on it)."""
    if {"qtbot", "qapp"} & set(request.fixturenames):
        from dssdraw.ui import theme

        theme.apply(request.getfixturevalue("qapp"))


@pytest.fixture
def case_copy(tmp_path):
    """Copy a corpus case folder to a temp dir and return its master path.

    Scripts may Show/Export into their own folder (Compile sets DataPath
    there), so they never run inside the read-only reference tree.
    """

    def _copy(key: str) -> Path:
        rel = Path(CORPUS[key])
        src_dir = DISTRIB / rel.parent
        dst_dir = tmp_path / key
        shutil.copytree(src_dir, dst_dir)
        return dst_dir / rel.name

    if not corpus_available():
        pytest.skip("reference corpus (OpenDSS-master/Distrib) not available")
    return _copy


@pytest.fixture
def engines():
    """Factory of fresh engine worker processes, closed at teardown."""
    from dssdraw.engine import EngineProcess

    created: list[EngineProcess] = []

    def _new(role: str = "test") -> EngineProcess:
        e = EngineProcess(role=role, statement_timeout=10.0, long_timeout=240.0)
        created.append(e)
        return e

    yield _new
    for e in created:
        e.close()
