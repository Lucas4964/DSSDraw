"""Property-level provenance: which token wrote each property of each object.

Built from the statement provenance (targets cross-checked with the engine)
plus the schema (property names/order) using the engine's parameter mapping
rules (:mod:`dssdraw.dsl.params`).  Per-winding properties of transformers
carry the winding selected by ``wdg=`` at that point.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..dsl.params import edit_params, map_params
from ..engine.protocol import Action
from ..schema import curated
from ..schema.model import Schema
from .document import Document
from .provenance import ASSIGN, BATCH, CIRCUIT, DEFINE, EDIT, MORE, STATE, ProvenanceIndex
from .references import classes_named, names_bus

TOKEN, BATCHED, COMMAND, LIKE = "token", "batch", "command", "like"
UNKNOWN_WINDING = -1


@dataclass(frozen=True)
class Writer:
    stmt: int            # index in Document.statements
    tok: int             # token index in the statement's line (-1: whole command)
    kind: str = TOKEN    # TOKEN (editable in place) | BATCHED | COMMAND | LIKE


@dataclass
class PropertyWriters:
    by_key: dict[tuple[str, str, int], list[Writer]] = field(default_factory=dict)
    likes: dict[str, list[tuple[int, int, str]]] = field(default_factory=dict)   # obj -> (stmt, tok, source)
    refs: list[tuple[int, int, str, str, str]] = field(default_factory=list)     # (stmt, tok, obj, prop, value)
    named: list[tuple[int, int, str, str, str]] = field(default_factory=list)    # every token that names a bus or
                                                                                 # an object: (stmt, tok, class, prop, value)
    windings: dict[str, int] = field(default_factory=dict)                       # obj -> selector at the end

    def add(self, obj: str, prop: str, winding: int, w: Writer) -> None:
        self.by_key.setdefault((obj, prop, winding), []).append(w)

    def writers(self, obj: str, prop: str, winding: int = 0) -> list[Writer]:
        return self.by_key.get((obj.lower(), prop.lower(), winding), [])

    def last(self, obj: str, prop: str, winding: int = 0) -> Writer | None:
        """Last effective writer; a later ``Like=`` on the object supersedes it."""
        ws = self.writers(obj, prop, winding)
        last = ws[-1] if ws else None
        for stmt, tok, _src in self.likes.get(obj.lower(), []):
            if last is None or stmt > last.stmt:
                last = Writer(stmt, tok, LIKE)
        return last


def build_writers(doc: Document, prov: ProvenanceIndex, schema: Schema,
                  objects: dict[str, list[str]] | None = None) -> PropertyWriters:
    pw_all = curated.per_winding()
    out = PropertyWriters()
    names_by_class = {c.lower(): [n.lower() for n in ns] for c, ns in (objects or {}).items()}
    winding: dict[str, int] = {}
    name_cache: dict[str, list[str]] = {}
    exact_cache: dict[str, dict[str, int]] = {}
    naming: dict[str, list[tuple[bool, bool]]] = {}     # whether each property of a class names objects, or also a bus
    for i, st in enumerate(doc.statements):
        if st.action != Action.EXEC:
            continue
        res = prov.resolutions[i]
        if res.role not in (DEFINE, EDIT, MORE, ASSIGN, BATCH, STATE, CIRCUIT):
            continue
        if res.role == STATE:
            if res.target:
                cmd = st.command.lower()
                prop = "enabled" if cmd in ("enable", "disable") else ""
                if prop:
                    out.add(res.target.lower(), prop, 0, Writer(i, -1, COMMAND))
            continue
        if res.role == BATCH:
            cls, pattern = res.batch
            targets = batch_targets(names_by_class.get(cls.lower(), []), pattern)
            objs = [f"{cls.lower()}.{n}" for n in targets]
        else:
            if not res.target:
                continue
            cls = res.target.split(".", 1)[0]
            objs = [res.target.lower()]
        ci = schema.cls(cls)
        if ci is None or not ci.properties:
            continue
        toks = doc.tokens(st)
        params = edit_params(st.command.lower(), toks)
        if not params:
            continue
        names = name_cache.get(ci.name)
        if names is None:
            names = name_cache[ci.name] = [p.name.lower() for p in ci.properties]
            exact_cache[ci.name] = {}
            naming[ci.name] = [((o := classes_named(ci, p) is not None), o or names_bus(ci, p)) for p in ci.properties]
            for j, n in enumerate(names):        # first match wins, like the engine
                exact_cache[ci.name].setdefault(n, j + 1)
        pw = pw_all.get(ci.name.lower())
        mapped = map_params(params, names, exact_cache[ci.name])
        out.named += [(i, k, ci.name, names[idx - 1], tok.value) for k, tok, idx in mapped if naming[ci.name][idx - 1][1]]
        for obj in objs:
            if res.role == DEFINE:
                winding[obj] = 1
            for k, tok, idx in mapped:
                p = ci.properties[idx - 1]
                pn = p.name.lower()
                kind = BATCHED if res.role == BATCH else TOKEN
                if pn == "like" and res.role != BATCH:
                    out.likes.setdefault(obj, []).append((i, k, tok.value.lower()))
                    continue
                w = 0
                if pw is not None:
                    if pn == "wdg":
                        try:
                            winding[obj] = int(float(tok.value))
                        except ValueError:
                            winding[obj] = UNKNOWN_WINDING
                    elif pn in pw["arrays"]:
                        winding[obj] = UNKNOWN_WINDING
                    elif pn in pw["names"]:
                        w = winding.get(obj, 1)
                out.add(obj, pn, w, Writer(i, k, kind))
                if naming[ci.name][idx - 1][0] and res.role != BATCH:
                    out.refs.append((i, k, obj, pn, tok.value))
    out.windings = winding
    return out


def written_props(doc: Document, prov: ProvenanceIndex, schema: Schema, cls: str, name: str) -> set[str]:
    """Lower-case names of the properties the script sets for one object (reads only its own
    statements: the whole ``PropertyWriters`` takes long on a large circuit)."""
    ci = schema.cls(cls)
    out: set[str] = set()
    if ci is None or not ci.properties:
        return out
    names = [p.name.lower() for p in ci.properties]
    exact: dict[str, int] = {}
    for j, n in enumerate(names):
        exact.setdefault(n, j + 1)
    for i in prov.statements_of(cls, name):
        st = doc.statements[i]
        if st.action != Action.EXEC:
            continue
        if prov.resolutions[i].role == STATE:
            out |= {"enabled"} if st.command.lower() in ("enable", "disable") else set()
            continue
        params = edit_params(st.command.lower(), doc.tokens(st))
        out |= {names[idx - 1] for _k, _tok, idx in map_params(params, names, exact)} if params else set()
    return out - {"like"}


def batch_targets(names: list[str], pattern: str) -> list[str]:
    """The objects that a BatchEdit chooses."""
    try:
        rx = re.compile(pattern, re.IGNORECASE)
    except re.error:
        return []
    return [n for n in names if rx.search(n)]
