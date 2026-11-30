"""Provenance: which statement (file:line) defines or edits which object.

The engine keeps no such record, but our replay reports the engine's *active
object* after every statement.  Each statement's target is resolved
statically (rules of ExecHelper ``GetObjClassAndName`` / ``ParseObjName`` /
``SetObject`` / ``DoMoreCmd``) from the active object *before* it, then
cross-checked against what the engine reports *after* it.  A statement whose
static target disagrees with the engine is marked **opaque**: it is never
edited in place, and any edit touching it forces a full rebuild.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..engine.protocol import Action
from .document import Document

DEFINE, EDIT, MORE, ASSIGN, SELECT, CIRCUIT, BATCH, STATE = (
    "define", "edit", "more", "assign", "select", "circuit", "batch", "state")
_CHECKED = {DEFINE, EDIT, MORE, ASSIGN, SELECT, CIRCUIT}


def object_key(cls: str, name: str) -> str:
    return f"{cls.lower()}.{name.lower()}"


@dataclass
class Resolution:
    index: int                      # position in Document.statements
    role: str | None = None
    target: str = ""                # canonical "Class.name" (name lower case)
    batch: tuple[str, str] | None = None   # (Class, pattern) for BatchEdit / Enable Class.*
    opaque: bool = False
    note: str = ""


class ClassTable:
    def __init__(self, classes: list[str]):
        self._by_lower = {c.lower(): c for c in classes}

    def canonical(self, name: str) -> str | None:
        return self._by_lower.get(name.lower())

    def split(self, spec: str, active_class: str | None) -> tuple[str | None, str]:
        """'Class.name' -> (Class, name); 'name' -> (active class, name)."""
        dot = spec.find(".")
        if dot < 0:
            return active_class, spec
        return self.canonical(spec[:dot]), spec[dot + 1:]


def parse_obj_name(fullname: str) -> tuple[str, str]:
    """ExecHelper.ParseObjName: 'Class.obj.prop' | 'obj.prop' | 'prop' -> (objname, propname)."""
    d1 = fullname.find(".")
    if d1 < 0:
        return "", fullname
    prop = fullname[d1 + 1:]
    d2 = prop.find(".")
    if d2 < 0:
        return fullname[:d1], prop
    return fullname[:d1 + 1 + d2], prop[d2 + 1:]


def _class_of(active: str) -> str | None:
    dot = active.find(".")
    return active[:dot] if dot > 0 else None


@dataclass
class ProvenanceIndex:
    resolutions: list[Resolution] = field(default_factory=list)
    by_object: dict[str, list[int]] = field(default_factory=dict)   # key -> statement indices
    definition: dict[str, int] = field(default_factory=dict)        # key -> first defining statement
    batches: list[int] = field(default_factory=list)

    @property
    def opaque(self) -> list[Resolution]:
        return [r for r in self.resolutions if r.opaque]

    def statements_of(self, cls: str, name: str) -> list[int]:
        return self.by_object.get(object_key(cls, name), [])


def build_provenance(doc: Document, classes: list[str]) -> ProvenanceIndex:
    table = ClassTable(classes)
    idx = ProvenanceIndex()
    active = ""                                   # engine's active object before the statement
    for i, st in enumerate(doc.statements):
        res = Resolution(i)
        idx.resolutions.append(res)
        if st.action != Action.EXEC:
            continue
        toks = doc.head_tokens(st, 2)        # target resolution only needs the first two
        cmd = st.command.lower()
        active_class = _class_of(active)
        expected = None

        if cmd in ("new", "edit") and len(toks) >= 2:
            t1 = toks[1]
            if t1.name and not "object".startswith(t1.name.lower()):
                res.note = "object=Class.Name expected"
            else:
                cls, name = table.split(t1.value, active_class)
                if (t1.value.split(".", 1)[0].lower() == "circuit" and "." in t1.value):
                    res.role = CIRCUIT if cmd == "new" else None
                    res.target = "Vsource.source" if cmd == "new" else ""
                    expected = res.target or None
                elif cls is None:
                    res.note = "unknown class"
                else:
                    res.role = DEFINE if cmd == "new" else EDIT
                    res.target = f"{cls}.{name.lower()}"
                    expected = res.target
        elif cmd in ("more", "m", "~"):
            res.role, res.target, expected = MORE, active, active or None
        elif cmd == "" and toks and toks[0].name:     # prop=value / Class.obj.prop=value
            objname, _prop = parse_obj_name(toks[0].name)
            if objname:
                cls, name = table.split(objname, active_class)
                res.target = f"{cls}.{name.lower()}" if cls else ""
            else:
                res.target = active
            res.role = ASSIGN
            expected = res.target or None
        elif cmd == "select" and len(toks) >= 2:
            cls, name = table.split(toks[1].value, active_class)
            if cls:
                res.role, res.target = SELECT, f"{cls}.{name.lower()}"
                expected = res.target
        elif cmd == "batchedit" and len(toks) >= 2:
            cls, pattern = table.split(toks[1].value, active_class)
            if cls:
                res.role, res.batch = BATCH, (cls, pattern)
                idx.batches.append(i)
        elif cmd in ("enable", "disable", "open", "close") and len(toks) >= 2:
            cls, name = table.split(toks[1].value, active_class)
            if cls:
                res.role = STATE
                if name == "*":
                    res.batch = (cls, "*")
                    idx.batches.append(i)
                else:
                    res.target = f"{cls}.{name.lower()}"

        after = st.active or ""
        unverified = after.endswith(".?")
        if unverified:
            # The engine does not expose the class's active element here
            # (a general object that fetched another one): trust the static target.
            if res.role in _CHECKED and expected:
                res.note = "not verifiable from the engine"
            after = expected or active
        elif res.role in _CHECKED and not st.error and expected is not None:
            if after.lower() != expected.lower():
                if res.role == EDIT and after.lower() == active.lower() and \
                        object_key(*expected.split(".", 1)) not in idx.definition:
                    res.note = "edit of an object that does not exist (no-op)"
                    res.role, res.target = None, ""
                else:
                    res.opaque = True
                    res.note = f"static target {expected!r} but engine active {after!r}"
        if res.target and res.role in (DEFINE, EDIT, MORE, ASSIGN, STATE, CIRCUIT):
            key = res.target.lower()
            idx.by_object.setdefault(key, []).append(i)
            if res.role in (DEFINE, CIRCUIT):
                idx.definition.setdefault(key, i)
        if cmd == "clear":
            idx.definition.clear()
        active = after
    return idx
