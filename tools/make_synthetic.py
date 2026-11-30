"""Build a large synthetic feeder by replicating the IEEE 8500-node test case.

Each copy gets its own bus/element names (prefix), shifted coordinates and is
fed from the same source bus, so the result is one valid circuit for the
engine.  Used for the 100k-element performance budgets (plan section 7).

Usage: python tools/make_synthetic.py OUT_DIR [copies]
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "OpenDSS-master" / "Distrib" / "IEEETestCases" / "8500-Node"
FILES = ["LineCodes2.dss", "Triplex_Linecodes.dss", "Lines.dss", "Transformers.dss", "LoadXfmrs.dss",
         "Triplex_Lines.dss", "Loads.dss", "Capacitors.dss", "CapControls.dss", "Regulators.dss"]


def build(out: Path, copies: int = 13) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    defs = []
    for f in FILES[:2]:                                       # shared line codes (once)
        (out / f).write_bytes((SRC / f).read_bytes())
        defs.append(f"Redirect {f}")
    coords = (SRC / "Buscoords.dss").read_text(encoding="latin-1").splitlines()
    rx_bus = re.compile(r"(?i)(\bbus[12]?\s*=\s*|\bbuses\s*=\s*\[\s*|\bbuses\s*=\s*\[[^\]]*?\s)([A-Za-z0-9_\-]+)")
    for k in range(copies):
        pre = f"c{k}_"
        for f in FILES[2:]:
            text = (SRC / f).read_text(encoding="latin-1")
            # element names and bus names get the copy prefix
            text = re.sub(r"(?i)\b(New\s+\w+\.)", lambda m: m.group(1) + pre, text)
            text = re.sub(r"(?i)(bus1|bus2|bus)\s*=\s*([^\s.]+)", lambda m: f"{m.group(1)}={pre}{m.group(2)}", text)
            text = re.sub(r"(?i)buses\s*=\s*\[\s*([^\]]*)\]",
                          lambda m: "buses=[" + " ".join(pre + b for b in m.group(1).split()) + "]", text)
            text = re.sub(r"(?i)(element|transformer|capacitor)\s*=\s*(\w+)\.([\w\-]+)",
                          lambda m: f"{m.group(1)}={m.group(2)}.{pre}{m.group(3)}", text)
            text = re.sub(r"(?i)(transformer|capacitor)\s*=\s*(?!\w+\.)([\w\-]+)",
                          lambda m: f"{m.group(1)}={pre}{m.group(2)}", text)
            name = f"{pre}{f}"
            (out / name).write_text(text, encoding="latin-1")
            defs.append(f"Redirect {name}")
        dx = (k % 5) * 30000.0
        dy = (k // 5) * 30000.0
        lines = []
        for line in coords:
            parts = [p for p in re.split(r"[\s,]+", line.strip()) if p]
            if len(parts) >= 3 and not line.lstrip().startswith(("!", "//")):
                lines.append(f"{pre}{parts[0]}, {float(parts[1]) + dx}, {float(parts[2]) + dy}")
        (out / f"{pre}coords.csv").write_text("\n".join(lines), encoding="latin-1")
    feeders = [f"New Line.feeder_c{k} bus1=sourcebus bus2=c{k}_sourcebus switch=yes" for k in range(copies)]
    master = out / "Master.dss"
    master.write_text("\n".join(
        ["Clear", "New Circuit.synthetic basekv=115 pu=1.05 phases=3 bus1=SourceBus MVAsc3=20000 MVAsc1=21000",
         "Set DefaultBaseFrequency=60"] + defs + feeders +
        ["Set VoltageBases=[115, 12.47, 0.48, 0.208]", "CalcVoltageBases"] +
        [f"BusCoords c{k}_coords.csv" for k in range(copies)]) + "\n", encoding="latin-1")
    return master


if __name__ == "__main__":
    print(build(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 13))
