"""Picklable data exchanged between the GUI process and engine workers.

Nothing in here may import Qt or load the DLL.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Profile(str, Enum):
    """How a script is replayed.

    FAITHFUL executes everything a native ``Compile`` would (except commands
    with external side effects such as ``DOScmd``).  MODEL skips solutions,
    reports, plots and exports, so that the engine holds the *defined* model.
    """

    FAITHFUL = "faithful"
    MODEL = "model"


@dataclass(frozen=True)
class WorkerConfig:
    dll_path: str
    data_dir: str                   # per-worker DataPath (Show/Export outputs)
    base_frequency: float = 60.0    # OpenDSS factory default
    editor: str = "dssdraw-no-editor.exe"   # keeps Show from launching an editor
    # Hang watchdog limits (seconds, 0 = no limit): definition statements are
    # fast; solves and native compiles may legitimately take long.
    statement_timeout: float = 30.0
    long_timeout: float = 0.0
    # Snapshot of HKCU\Software\OpenDSS\MainSect taken by the GUI process.
    # The engine writes LastFile/DataPath there during Compile (and its
    # settings at unload); the worker restores this snapshot after every call.
    registry_snapshot: dict | None = None


@dataclass(frozen=True)
class SourceFileInfo:
    index: int
    path: str          # absolute path as opened by the replayer
    sha256: str
    size: int
    parent: int        # index of the including file (-1 for the master)
    parent_line: int   # line of the Compile/Redirect statement in the parent
    is_compile: bool


class Action(str, Enum):
    EXEC = "exec"                 # sent to the engine
    SKIP_PROFILE = "skip"         # skipped by the replay profile
    SKIP_EXTERNAL = "external"    # never executed automatically
    INCLUDE = "include"           # Compile/Redirect handled by the replayer
    INCLUDE_MISSING = "missing"   # Compile/Redirect file not found
    INCLUDE_EMPTY = "include-empty"  # Compile/Redirect without a file name (no-op)
    INVALID_ARRAY = "invalid-array"  # non-numeric value in a numeric array: sent truncated, then abort


@dataclass
class StatementRecord:
    file: int          # SourceFileInfo.index
    line: int          # 1-based physical line
    command: str       # resolved command name, '' for property assignments
    action: Action
    error: int = 0
    message: str = ""
    active: str = ""   # active DSS object after the statement (full name)
    include: int = -1  # for INCLUDE: index of the included file


@dataclass
class ReplayReport:
    master: str
    profile: Profile
    files: list[SourceFileInfo] = field(default_factory=list)
    statements: list[StatementRecord] = field(default_factory=list)
    aborted: bool = False
    abort_reason: str = ""
    elapsed: float = 0.0
    final_cwd: str = ""

    @property
    def errors(self) -> list[StatementRecord]:
        return [s for s in self.statements if s.error]


# Options that report where the engine's "cursor" is (active class, object and
# circuit element), not data of the circuit.  Model comparisons ignore them:
# an incremental "Edit X" leaves X active, a replay leaves the last object active.
ACTIVE_POINTER_OPTIONS = frozenset({"element", "object", "class"})


@dataclass
class StateDump:
    """Complete, comparable snapshot of the engine's defined state."""

    version: str
    classes: dict[str, dict[str, list[str]]]      # class -> object name -> property values
    property_names: dict[str, list[str]]          # class -> ordered property names
    elements: dict[str, tuple]                    # full name -> (bus names, node order, enabled)
    buses: dict[str, tuple]                       # bus -> (x, y, coord_defined, kVBase, nodes)
    options: dict[str, str]                       # Set option -> value
    read_faults: list[str] = field(default_factory=list)  # reads that faulted in the DLL

    def diff(self, other: "StateDump", limit: int = 50, ignore_options: frozenset[str] = frozenset()) -> list[str]:
        """Differences; ``ignore_options`` (lower case) skips session-state options
        such as the active element (see :data:`ACTIVE_POINTER_OPTIONS`)."""
        out: list[str] = []

        def add(msg: str) -> bool:
            out.append(msg)
            return len(out) >= limit

        for cls in sorted(set(self.classes) | set(other.classes)):
            a, b = self.classes.get(cls, {}), other.classes.get(cls, {})
            for name in sorted(set(a) | set(b)):
                if name not in a or name not in b:
                    if add(f"{cls}.{name}: present only in {'second' if name in b else 'first'}"):
                        return out
                    continue
                if a[name] != b[name]:
                    names = self.property_names.get(cls, [])
                    for i, (x, y) in enumerate(zip(a[name], b[name])):
                        if x != y:
                            pn = names[i] if i < len(names) else str(i + 1)
                            if add(f"{cls}.{name}.{pn}: {x!r} != {y!r}"):
                                return out
        for title, a, b in (
            ("element", self.elements, other.elements),
            ("bus", self.buses, other.buses),
            ("option", self.options, other.options),
        ):
            for k in sorted(set(a) | set(b)):
                if title == "option" and k.lower() in ignore_options:
                    continue
                if a.get(k) != b.get(k):
                    if add(f"{title} {k}: {a.get(k)!r} != {b.get(k)!r}"):
                        return out
        return out
