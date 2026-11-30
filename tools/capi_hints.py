"""Offline tool: extract *type hints* from the DSS C-API Pascal sources.

DSS C-API (DSS-Extensions, based on OpenDSS 9.8) declares a type, flags,
units and referenced class/enum for most properties.  The official engine
(our reference) exposes none of that, so these declarations are used only as
**hints**: matched case-insensitively by (class, property) against the live
schema, never as a source of names, order or defaults.

Usage:  python tools/capi_hints.py [path/to/dss_capi-master]
Writes: src/dssdraw/schema/hints_capi.json
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

TYPE_TO_KIND = {
    "IntegerProperty": "int", "DoubleProperty": "float", "BooleanProperty": "bool",
    "EnabledProperty": "bool", "StringProperty": "string", "BusProperty": "bus",
    "DSSObjectReferenceProperty": "ref", "DSSObjectReferenceArrayProperty": "refs",
    "MappedStringEnumProperty": "enum", "MappedIntEnumProperty": "enum",
    "MappedStringEnumArrayProperty": "array-str", "DoubleArrayProperty": "array-num",
    "DoubleDArrayProperty": "array-num", "DoubleVArrayProperty": "array-num",
    "DoubleFArrayProperty": "array-num", "IntegerArrayProperty": "array-num",
    "DoubleArrayOnStructArrayProperty": "array-num", "DoubleSymMatrixProperty": "matrix",
    "ComplexPartSymMatrixProperty": "matrix", "StringListProperty": "array-str",
    "BusesOnStructArrayProperty": "buses", "BusOnStructArrayProperty": "bus",
    "DoubleOnStructArrayProperty": "float", "DoubleOnArrayProperty": "float",
    "MappedStringEnumOnStructArrayProperty": "enum", "IntegerOnStructArrayProperty": "int",
    "MappedStringEnumArrayOnStructArrayProperty": "array-str", "MakeLikeProperty": "action",
    "BooleanActionProperty": "action", "StringEnumActionProperty": "action",
    "StringSilentROFunctionProperty": "string", "ComplexProperty": "array-num",
    "ComplexPartsProperty": "array-num",
}

UNIT_FLAGS = {
    "Units_Hz": "Hz", "Units_pu_Voltage": "pu", "Units_pu_Current": "pu", "Units_pu_Power": "pu",
    "Units_pu_Impedance": "pu", "Units_ohmMeter": "ohm·m", "Units_ohm": "ohm",
    "Units_ohm_per_length": "ohm/length", "Units_nF_per_length": "nF/length", "Units_uF": "uF",
    "Units_mH": "mH", "Units_uS_per_length": "uS/length", "Units_s": "s", "Units_hour": "h",
    "Units_ToD_hour": "h (time of day)", "Units_minute": "min", "Units_V": "V", "Units_W": "W",
    "Units_kW": "kW", "Units_kvar": "kvar", "Units_kVA": "kVA", "Units_MVA": "MVA", "Units_kWh": "kWh",
    "Units_V_per_km": "V/km", "Units_deg": "deg", "Units_degC": "°C", "Units_A": "A", "Units_kV": "kV",
    "Units_m": "m", "Units_m_per_s": "m/s", "Units_kg_m3": "kg/m³",
}

RE_CLASS = re.compile(r"inherited\s+Create\(\s*dssContext\s*,\s*[^,']+,\s*'([^']+)'\s*\)", re.I)
RE_ENUM_BLOCK = re.compile(r"\b(T\w+Prop)\s*=\s*\((.*?)\);", re.S)
RE_ENUM_ITEM = re.compile(r"(\w+)\s*=\s*\d+")
RE_TYPE = re.compile(r"PropertyType\[\s*ord\(\s*TProp\.(\w+)\s*\)\s*\]\s*:=\s*TPropertyType\.(\w+)")
RE_OFF2 = re.compile(r"PropertyOffset2\[\s*ord\(\s*TProp\.(\w+)\s*\)\s*\]\s*:=\s*\w+\(\s*(?:DSS\.)?(\w+)\s*\)")
RE_FLAGS = re.compile(r"PropertyFlags\[\s*ord\(\s*TProp\.(\w+)\s*\)\s*\]\s*:=\s*\[([^\]]*)\]")
RE_PROP_ALIAS = re.compile(r"\bTProp\s*=\s*(T\w+Prop)\s*;")
RE_DSSENUM = re.compile(
    r"(\w+)\s*:=\s*TDSSEnum\.Create\(\s*'([^']*)'\s*,[^\[]*\[([^\]]*)\]", re.S)


def prop_name(ident: str) -> str:
    """TProp identifier -> OpenDSS script name (pct -> %, __ -> -)."""
    return ident.replace("pct", "%").replace("__", "-")


def parse_enums(src_root: Path) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for f in src_root.rglob("*.pas"):
        text = f.read_text(encoding="latin-1")
        for var, _title, names in RE_DSSENUM.findall(text):
            vals = re.findall(r"'([^']*)'", names)
            if vals:
                out[var.split(".")[-1]] = vals
    return out


def parse(src_root: Path) -> dict:
    enums = parse_enums(src_root)
    hints: dict[str, dict] = {}
    for f in sorted(src_root.rglob("*.pas")):
        if "CAPI" in f.parts:
            continue
        text = f.read_text(encoding="latin-1")
        m = RE_CLASS.search(text)
        alias = RE_PROP_ALIAS.search(text)
        if not m or not alias:
            continue
        cls = m.group(1)
        blocks = dict(RE_ENUM_BLOCK.findall(text))
        block = blocks.get(alias.group(1))
        if block is None:
            continue
        idents = [i for i in RE_ENUM_ITEM.findall(block) if i.upper() != "INVALID"]
        props: dict[str, dict] = {i.lower(): {"name": prop_name(i)} for i in idents}
        # DSS C-API default: every declared property is a DoubleProperty unless set otherwise.
        for p in props.values():
            p["capi_type"], p["kind"], p["implicit"] = "DoubleProperty", "float", True
        for ident, typ in RE_TYPE.findall(text):
            p = props.get(ident.lower())
            if p is not None and typ in TYPE_TO_KIND:
                p["capi_type"] = typ
                p["kind"] = TYPE_TO_KIND[typ]
                p.pop("implicit", None)
        for ident, target in RE_OFF2.findall(text):
            p = props.get(ident.lower())
            if p is None:
                continue
            if target.endswith("Class"):
                p["ref_class"] = target[:-5]
            elif target in enums:
                p["enum"] = enums[target]
        for ident, flags in RE_FLAGS.findall(text):
            p = props.get(ident.lower())
            if p is None:
                continue
            fl = [x.strip().split(".")[-1] for x in flags.split(",") if x.strip()]
            units = [UNIT_FLAGS[x] for x in fl if x in UNIT_FLAGS]
            if units:
                p["unit"] = units[0]
            if "IsFilename" in fl:
                p["is_file"] = True
            if "Deprecated" in fl:
                p["deprecated"] = True
            if "Redundant" in fl:
                p["redundant"] = True
        hints[cls] = props
    return hints


def main() -> None:
    capi = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dss_capi-master"
    hints = parse(capi / "src")
    out = ROOT / "src" / "dssdraw" / "schema" / "hints_capi.json"
    payload = {"source": "DSS C-API (DSS-Extensions) Pascal sources, OpenDSS 9.8 base; hints only",
               "classes": hints}
    out.write_text(json.dumps(payload, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf-8")
    n = sum(len(v) for v in hints.values())
    print(f"{len(hints)} classes, {n} property hints -> {out}")


if __name__ == "__main__":
    main()
