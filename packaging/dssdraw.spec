# PyInstaller spec for dssdraw (Windows, one-folder build).
#
# Build:   powershell -ExecutionPolicy Bypass -File packaging\build.ps1
# Output:  dist\dssdraw\dssdraw.exe   (runs without an OpenDSS installation:
#          the official OpenDSSDirect.dll bundled with py-dss-interface is
#          shipped next to the executable and located by dssdraw.engine.locate)
#
# Engine workers are started with multiprocessing "spawn": __main__ calls
# multiprocessing.freeze_support(), which frozen executables require.

import importlib.util
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

pdi = Path(importlib.util.find_spec("py_dss_interface").submodule_search_locations[0])
engine_dir = pdi / "opendss_official" / "windows" / "delphi" / "x64"

datas = collect_data_files("dssdraw", includes=["schema/*.json", "schema/curated/*.toml", "i18n/*.qm", "ui/images/*.svg"])
datas += collect_data_files("py_dss_interface", includes=["configurations.json"])
binaries = [(str(f), "py_dss_interface/opendss_official/windows/delphi/x64")
            for f in engine_dir.iterdir() if f.suffix.lower() in (".dll", ".exe")]

a = Analysis(
    ["../src/dssdraw/__main__.py"],
    pathex=["../src"],
    binaries=binaries,
    datas=datas,
    hiddenimports=["dssdraw.engine.worker", "dssdraw.engine.session", "dssdraw.schema.probe",
                   "matplotlib.backends.backend_qtagg"],
    excludes=["tkinter", "geopandas"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="dssdraw", console=False)
coll = COLLECT(exe, a.binaries, a.datas, name="dssdraw")
