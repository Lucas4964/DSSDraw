"""The buses and objects that the properties of an object name.

The copy of a group gives them new names, and so does renaming one of them: in every place where they
are written, in the form that is there (``Line.650632`` or ``reg1``, one or a list)."""

from __future__ import annotations

import re

from ..schema import curated
from ..schema.model import K_BUS, K_BUSES, K_REF, K_REFS, ClassInfo, PropertyInfo

_WORD = re.compile(r"[^\s,|=\[\](){}\"']+")


def bus_props(ci: ClassInfo) -> list[str]:
    """The properties that say where its terminals are."""
    return [p.name for p in ci.properties if p.name.lower().startswith("bus")]


def names_bus(ci: ClassInfo, p: PropertyInfo) -> bool:
    return p.kind in (K_BUS, K_BUSES) or curated.names().get((ci.name.lower(), p.name.lower()), ()) is None


def classes_named(ci: ClassInfo, p: PropertyInfo) -> tuple[str, ...] | None:
    """The classes that a name without one may belong to; () if it is written in full.
    None: the property names no object."""
    if p.name.lower() == "like":
        return (ci.name,)
    known = curated.names().get((ci.name.lower(), p.name.lower()), False)
    if known is not False:
        return known
    return tuple(p.ref_classes) if p.kind in (K_REF, K_REFS) else None


def bus_names(value: str) -> list[str]:
    """The buses in ``value``, without their nodes: "[671.1.2, 680]" -> 671, 680."""
    return [w.partition(".")[0] for w in _WORD.findall(value) if not w.startswith(".")]


def _full(word: str, classes: tuple[str, ...]) -> list[str]:
    """What a word may name, as "class.name" in small letters."""
    return [word.lower()] if "." in word else [f"{c}.{word}".lower() for c in classes]


def elements(ci: ClassInfo, p: PropertyInfo, value: str) -> list[list[str]]:
    """The elements in ``value``: for each one, the "class.name" that it may be."""
    classes = classes_named(ci, p)
    if classes is None:
        return []
    return [full for w in _WORD.findall(value) if (full := _full(w, classes))]


def rename(ci: ClassInfo, p: PropertyInfo, value: str, buses: dict[str, str], names: dict[str, str]) -> str:
    """``value`` with other names.  ``buses``: old (small letters) -> new; ``names``: "class.name"
    (small letters) -> new name, without the class."""
    if names_bus(ci, p):
        return rename_buses(value, buses)
    classes = classes_named(ci, p)
    return value if classes is None else rename_objects(value, classes, names)


def rename_buses(value: str, buses: dict[str, str]) -> str:
    def bus(m: re.Match) -> str:
        name, dot, nodes = m[0].partition(".")
        return buses.get(name.lower(), name) + dot + nodes

    return _WORD.sub(bus, value) if buses else value


def rename_objects(value: str, classes: tuple[str, ...], names: dict[str, str]) -> str:
    """``classes``: see :func:`classes_named`."""
    def element(m: re.Match) -> str:
        new = next((names[full] for full in _full(m[0], classes) if full in names), None)
        return m[0] if new is None else m[0].partition(".")[0] + "." + new if "." in m[0] else new

    return _WORD.sub(element, value) if names else value


def words(value: str) -> list[str]:
    """The words of ``value`` that may be names, in small letters."""
    return [w.lower() for w in _WORD.findall(value)]
