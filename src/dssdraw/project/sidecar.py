"""Project sidecar: ``<master>.dssdraw.json`` next to the master file.

Holds what OpenDSS cannot represent - the schematic layout (bus positions set
and element positions), and view preferences.  The .dss files stay the
canonical, runnable model: moving a symbol never changes them.

One dictionary holds all positions: a key is a bus name or an element's full
name "class.name" (a bus name never has a dot).  ``unit`` is the length scale of
computed element positions and symbol sizes; it is stored with the layout so
that they do not change when the circuit grows.

Positions use the same orientation as OpenDSS coordinates (x right, y up).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

FORMAT = 1


def sidecar_path(master: Path) -> Path:
    return master.with_name(master.stem + ".dssdraw.json")


@dataclass
class Sidecar:
    positions: dict[str, tuple[float, float]] = field(default_factory=dict)   # key (lower) -> (x, y)
    unit: float | None = None
    extra: dict = field(default_factory=dict)                               # unknown keys, preserved

    @classmethod
    def load(cls, path: Path) -> "Sidecar":
        if not path.is_file():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        view = data.get("views", {}).get("schematic", {})
        pos = {**view.get("buses", {}), **view.get("elements", {})}
        unit = view.get("unit")
        extra = {k: v for k, v in data.items() if k not in ("format", "views")}
        return cls({k.lower(): (float(v[0]), float(v[1])) for k, v in pos.items()},
                   float(unit) if unit else None, extra)

    def to_json(self) -> str:
        view: dict = {"buses": {}, "elements": {}}
        for k, (x, y) in sorted(self.positions.items()):
            view["elements" if "." in k else "buses"][k] = [round(x, 6), round(y, 6)]
        if self.positions and self.unit:
            view["unit"] = self.unit
        data = {"format": FORMAT, "views": {"schematic": view}}
        data.update(self.extra)
        return json.dumps(data, indent=1)

    def save(self, path: Path) -> None:
        tmp = str(path) + ".tmp"
        Path(tmp).write_text(self.to_json(), encoding="utf-8")
        os.replace(tmp, path)
