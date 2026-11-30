"""Project sidecar: ``<master>.dssdraw.json`` next to the master file.

Holds what OpenDSS cannot represent - the schematic layout (bus positions set
by the user), and view preferences.  The .dss files stay the canonical,
runnable model: moving a symbol never changes them.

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
    positions: dict[str, tuple[float, float]] = field(default_factory=dict)   # bus (lower) -> (x, y)
    extra: dict = field(default_factory=dict)                               # unknown keys, preserved

    @classmethod
    def load(cls, path: Path) -> "Sidecar":
        if not path.is_file():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        pos = data.get("views", {}).get("schematic", {}).get("buses", {})
        extra = {k: v for k, v in data.items() if k not in ("format", "views")}
        return cls({k.lower(): (float(v[0]), float(v[1])) for k, v in pos.items()}, extra)

    def to_json(self) -> str:
        data = {"format": FORMAT,
                "views": {"schematic": {"buses": {k: [round(x, 6), round(y, 6)]
                                                  for k, (x, y) in sorted(self.positions.items())}}}}
        data.update(self.extra)
        return json.dumps(data, indent=1)

    def save(self, path: Path) -> None:
        tmp = str(path) + ".tmp"
        Path(tmp).write_text(self.to_json(), encoding="utf-8")
        os.replace(tmp, path)
