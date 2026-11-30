"""Schema data model: what the engine knows about its classes, properties,
commands and options, plus what we infer or curate on top of it.

Every name, order, help text and default comes from the running engine
(:mod:`.probe`).  ``kind``/``unit``/``enum``/``ref_classes``/``roles`` are
*derived* layers, each tagged with where it came from so the UI never presents
an inference as an engine fact.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

# Class categories, from the engine's parent class names.
PD, PC, CONTROL, METER, GENERAL, SOURCE, OTHER = "PD", "PC", "Control", "Meter", "General", "Source", "Other"

# Default kinds.
STATIC, NAME_DERIVED, CONTEXT, UNKNOWN = "static", "name-derived", "context", "unknown"

# Property kinds (L1/L2).
K_INT, K_FLOAT, K_BOOL, K_STRING, K_ENUM = "int", "float", "bool", "string", "enum"
K_ARRAY_NUM, K_ARRAY_STR, K_MATRIX = "array-num", "array-str", "matrix"
K_BUS, K_BUSES, K_REF, K_REFS, K_ACTION, K_FILE = "bus", "buses", "ref", "refs", "action", "file"


@dataclass
class PropertyInfo:
    index: int                    # 1-based engine index (display order)
    name: str                     # engine name, original capitalization
    help: str
    default: str                  # value of a fresh object (see default_kind)
    default_kind: str = UNKNOWN
    kind: str = K_STRING
    kind_source: str = "inferred"     # 'engine' | 'capi-hint' | 'curated' | 'inferred'
    unit: str = ""
    unit_source: str = ""
    enum: list[str] = field(default_factory=list)
    ref_classes: list[str] = field(default_factory=list)
    roles: list[str] = field(default_factory=list)     # e.g. 'terminal', 'like', 'winding-selector'
    read_fault: bool = False


@dataclass
class ClassInfo:
    name: str
    parent: str                   # engine parent class name, e.g. 'TPDClass'
    category: str
    properties: list[PropertyInfo] = field(default_factory=list)
    probe_error: str = ""

    def __post_init__(self) -> None:
        self._lower = [p.name.lower() for p in self.properties]

    def reindex(self) -> None:
        self._lower = [p.name.lower() for p in self.properties]

    @property
    def is_circuit_element(self) -> bool:
        return self.category in (PD, PC, CONTROL, METER, SOURCE)

    def resolve(self, name: str) -> PropertyInfo | None:
        """Property lookup with the engine's abbreviation rule (exact, else first prefix)."""
        low = name.lower()
        for i, n in enumerate(self._lower):
            if n == low:
                return self.properties[i]
        for i, n in enumerate(self._lower):
            if n.startswith(low):
                return self.properties[i]
        return None

    def by_index(self, index: int) -> PropertyInfo | None:
        if 1 <= index <= len(self.properties):
            return self.properties[index - 1]
        return None


@dataclass
class NamedHelp:
    name: str
    help: str


@dataclass
class Schema:
    engine_version: str
    dll_sha256: str
    classes: dict[str, ClassInfo]          # canonical name -> info
    commands: list[NamedHelp]
    options: list[NamedHelp]
    format: int = 1

    def __post_init__(self) -> None:
        self._lower = {k.lower(): v for k, v in self.classes.items()}

    def cls(self, name: str) -> ClassInfo | None:
        return self._lower.get(name.lower())

    def to_dict(self) -> dict:
        return {
            "format": self.format, "engine_version": self.engine_version, "dll_sha256": self.dll_sha256,
            "classes": {k: asdict(v) for k, v in self.classes.items()},
            "commands": [asdict(c) for c in self.commands], "options": [asdict(o) for o in self.options],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Schema":
        classes = {}
        for k, v in d["classes"].items():
            props = [PropertyInfo(**p) for p in v.pop("properties")]
            classes[k] = ClassInfo(properties=props, **v)
        return cls(d["engine_version"], d["dll_sha256"], classes,
                   [NamedHelp(**c) for c in d["commands"]], [NamedHelp(**o) for o in d["options"]],
                   d.get("format", 1))


def category_of(parent: str, name: str) -> str:
    p = parent.lower()
    if name.lower() in ("vsource", "isource", "gicsource"):
        return SOURCE
    if p.startswith("tpdclass"):
        return PD
    if p.startswith("tpcclas"):            # the engine reports 'TPCClas' (sic)
        return PC
    if p.startswith("tcontrolclass"):
        return CONTROL
    if p.startswith("tmeterclass"):
        return METER
    if p.startswith("generic"):
        return GENERAL
    return OTHER
