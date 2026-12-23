"""Thin ctypes binding to the official OpenDSS Direct DLL (OpenDSSDirect.dll).

Design notes
------------
* The DDLL exposes "mode" functions per interface: ``XxxI(mode, int)``,
  ``XxxF(mode, double)``, ``XxxS(mode, char*)`` and
  ``XxxV(mode, void**, int*, int*)``.  Mode numbers follow the official DDLL
  (cross-checked with py-dss-interface 2.3, which targets DLL 11.x).
* Commands are sent as **raw bytes** (``DSSPut_Command``): script lines read
  from files are forwarded untouched, exactly as OpenDSS' own ``Readln`` would
  see them.  Strings typed by the user are encoded with the ANSI code page,
  which is what the Delphi engine uses for ``PAnsiChar`` conversion.
* Array results are copied into numpy arrays immediately (the DLL owns and
  reuses its buffers).
* The DLL is a single global engine per process.  Never load it in the GUI
  process except through :mod:`dssdraw.engine.inproc` (tests/debug).

This module must not import Qt.
"""

from __future__ import annotations

import ctypes
import os
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ANSI = "mbcs" if sys.platform == "win32" else "latin-1"


def to_ansi(text: str | bytes) -> bytes:
    if isinstance(text, bytes):
        return text
    return text.encode(ANSI, errors="replace")


def from_ansi(raw: bytes | None) -> str:
    if not raw:
        return ""
    return raw.decode(ANSI, errors="replace")


# Export names per interface family: (I, F, S, V).  None = not exported.
_FAMILIES: dict[str, tuple[str | None, str | None, str | None, str | None]] = {
    "DSS": ("DSSI", None, "DSSS", "DSSV"),
    "ActiveClass": ("ActiveClassI", None, "ActiveClassS", "ActiveClassV"),
    "Circuit": ("CircuitI", "CircuitF", "CircuitS", "CircuitV"),
    "CktElement": ("CktElementI", "CktElementF", "CktElementS", "CktElementV"),
    "DSSElement": ("DSSElementI", None, "DSSElementS", "DSSElementV"),
    "DSSExecutive": ("DSSExecutiveI", None, "DSSExecutiveS", None),
    "Bus": ("BUSI", "BUSF", "BUSS", "BUSV"),
    "Solution": ("SolutionI", "SolutionF", "SolutionS", "SolutionV"),
    "Parser": ("ParserI", "ParserF", "ParserS", "ParserV"),
    "Monitors": ("MonitorsI", None, "MonitorsS", "MonitorsV"),
    "Meters": ("MetersI", "MetersF", "MetersS", "MetersV"),
    "Settings": ("SettingsI", "SettingsF", "SettingsS", "SettingsV"),
    "PDElements": ("PDElementsI", "PDElementsF", "PDElementsS", None),
    "Topology": ("TopologyI", None, "TopologyS", "TopologyV"),
    "Lines": ("LinesI", "LinesF", "LinesS", "LinesV"),
    "Loads": ("DSSLoads", "DSSLoadsF", "DSSLoadsS", "DSSLoadsV"),
    "LoadShapes": ("LoadShapeI", "LoadShapeF", "LoadShapeS", "LoadShapeV"),
    "XYCurves": ("XYCurvesI", "XYCurvesF", "XYCurvesS", "XYCurvesV"),
    "Transformers": ("TransformersI", "TransformersF", "TransformersS", "TransformersV"),
    "SystemY": ("SystemYChanged", None, None, None),                    # 0: has it to be built again? 1: yes (1) or no (0)
}

# V-interface element types reported by the DLL.
_VT_BOOL, _VT_INT, _VT_DOUBLE, _VT_COMPLEX, _VT_STRING, _VT_BYTES = 0, 1, 2, 3, 4, 5


class EngineError(RuntimeError):
    def __init__(self, code: int, message: str):
        super().__init__(f"OpenDSS error {code}: {message}")
        self.code = code
        self.message = message


@dataclass(frozen=True)
class CommandResult:
    result: str          # text returned by DSSPut_Command (GlobalResult)
    error_code: int      # ErrorCode() right after the command (0 = ok)
    error_text: str      # ErrorDesc()


class DirectDLL:
    """Low-level access to one loaded OpenDSSDirect.dll."""

    def __init__(self, dll_path: str | os.PathLike):
        self.path = Path(dll_path)
        folder = str(self.path.parent)
        if sys.platform == "win32":
            # KLUSolve.dll / IndMach012a.dll live next to the engine.
            self._dll_dir_handle = os.add_dll_directory(folder)
            os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")
        cwd = os.getcwd()
        try:
            self._lib = ctypes.CDLL(str(self.path))
        finally:
            os.chdir(cwd)
        self._fns: dict[str, object] = {}
        # Optional hook called with the command text before each command and
        # with None after it (used by the worker's hang watchdog).
        self.on_command = None
        self._setup()
        if self.I("DSS", 3) != 1:  # DSSI mode 3 = Start
            raise RuntimeError(f"OpenDSS engine at {self.path} failed to start")

    # ------------------------------------------------------------------ setup
    def _setup(self) -> None:
        lib = self._lib
        lib.DSSPut_Command.argtypes = [ctypes.c_char_p]
        lib.DSSPut_Command.restype = ctypes.c_char_p
        lib.DSSProperties.argtypes = [ctypes.c_int32, ctypes.c_char_p]
        lib.DSSProperties.restype = ctypes.c_char_p
        lib.ErrorCode.argtypes = []
        lib.ErrorCode.restype = ctypes.c_int32
        lib.ErrorDesc.argtypes = []
        lib.ErrorDesc.restype = ctypes.c_char_p
        for fam, (i, f, s, v) in _FAMILIES.items():
            if i:
                fn = getattr(lib, i)
                fn.argtypes = [ctypes.c_int32, ctypes.c_int32]
                fn.restype = ctypes.c_int32
            if f:
                fn = getattr(lib, f)
                if fam == "Circuit":
                    fn.argtypes = [ctypes.c_int32, ctypes.c_double, ctypes.c_double]
                else:
                    fn.argtypes = [ctypes.c_int32, ctypes.c_double]
                fn.restype = ctypes.c_double
            if s:
                fn = getattr(lib, s)
                fn.argtypes = [ctypes.c_int32, ctypes.c_char_p]
                fn.restype = ctypes.c_char_p
            if v:
                fn = getattr(lib, v)
                fn.argtypes = [
                    ctypes.c_int32,
                    ctypes.POINTER(ctypes.c_void_p),
                    ctypes.POINTER(ctypes.c_int32),
                    ctypes.POINTER(ctypes.c_int32),
                ]
                fn.restype = None

    # --------------------------------------------------------------- commands
    def command(self, line: str | bytes) -> CommandResult:
        hook = self.on_command
        if hook is not None:
            hook(line)
            try:
                raw = self._lib.DSSPut_Command(to_ansi(line))
            finally:
                hook(None)
        else:
            raw = self._lib.DSSPut_Command(to_ansi(line))
        code = int(self._lib.ErrorCode())
        text = from_ansi(self._lib.ErrorDesc()) if code else ""
        return CommandResult(from_ansi(raw), code, text)

    def last_error(self) -> tuple[int, str]:
        code = int(self._lib.ErrorCode())
        return code, from_ansi(self._lib.ErrorDesc()) if code else ""

    # ----------------------------------------------------------- mode calls
    def I(self, fam: str, mode: int, arg: int = 0) -> int:  # noqa: E743
        return int(getattr(self._lib, _FAMILIES[fam][0])(mode, arg))

    def F(self, fam: str, mode: int, arg: float = 0.0, arg2: float = 0.0) -> float:
        fn = getattr(self._lib, _FAMILIES[fam][1])
        if fam == "Circuit":
            return float(fn(mode, arg, arg2))
        return float(fn(mode, arg))

    def S(self, fam: str, mode: int, arg: str | bytes = b"") -> str:
        return from_ansi(getattr(self._lib, _FAMILIES[fam][2])(mode, to_ansi(arg)))

    def prop(self, mode: int, arg: str | bytes) -> str:
        """DSSProperties(mode, arg): 0 name, 1 help, 2 value read, 3 value write."""
        return from_ansi(self._lib.DSSProperties(mode, to_ansi(arg)))

    def V(self, fam: str, mode: int, int_args: list[int] | None = None):
        """Read a V-interface array.

        Returns a numpy array (int32/float64/complex128/uint8) or a list of str.
        """
        fn = getattr(self._lib, _FAMILIES[fam][3])
        ptr = ctypes.c_void_p()
        vtype = ctypes.c_int32()
        size = ctypes.c_int32()
        keep = None
        if int_args is not None:
            keep = (ctypes.c_int32 * len(int_args))(*int_args)
            ptr = ctypes.cast(keep, ctypes.c_void_p)
        fn(mode, ctypes.byref(ptr), ctypes.byref(vtype), ctypes.byref(size))
        return self._decode_v(ptr, vtype.value, size.value)

    def V_write(self, fam: str, mode: int, values, vtype: int) -> None:
        fn = getattr(self._lib, _FAMILIES[fam][3])
        if vtype == _VT_STRING:
            buf = ctypes.create_string_buffer(b"".join(to_ansi(s) + b"\x00" for s in values))
            size = ctypes.c_int32(len(buf))
            arr = buf
        elif vtype == _VT_INT:
            arr = (ctypes.c_int32 * len(values))(*values)
            size = ctypes.c_int32(len(values))
        else:
            arr = (ctypes.c_double * len(values))(*values)
            size = ctypes.c_int32(len(values))
        ptr = ctypes.cast(arr, ctypes.c_void_p)
        t = ctypes.c_int32(vtype)
        fn(mode, ctypes.byref(ptr), ctypes.byref(t), ctypes.byref(size))

    @staticmethod
    def _decode_v(ptr: ctypes.c_void_p, vtype: int, nbytes: int):
        if not ptr.value or nbytes <= 0:
            if vtype == _VT_STRING:
                return []
            return np.empty(0, dtype=np.float64 if vtype in (_VT_DOUBLE, _VT_COMPLEX) else np.int32)
        raw = ctypes.string_at(ptr.value, nbytes)
        if vtype == _VT_STRING:
            parts = raw.split(b"\x00")
            while parts and parts[-1] == b"":
                parts.pop()
            return [p.decode(ANSI, errors="replace") for p in parts]
        if vtype == _VT_DOUBLE:
            return np.frombuffer(raw, dtype=np.float64).copy()
        if vtype == _VT_COMPLEX:
            return np.frombuffer(raw, dtype=np.float64).copy()
        if vtype == _VT_INT:
            return np.frombuffer(raw, dtype=np.int32).copy()
        if vtype == _VT_BOOL:
            return np.frombuffer(raw, dtype=np.uint8).copy()
        return np.frombuffer(raw, dtype=np.uint8).copy()

    # ------------------------------------------------------------ helpers
    @property
    def version(self) -> str:
        return self.S("DSS", 1)

    def set_allow_forms(self, allow: bool) -> None:
        self.I("DSS", 8, 1 if allow else 0)

    def classes(self) -> list[str]:
        return self.V("DSS", 0)
