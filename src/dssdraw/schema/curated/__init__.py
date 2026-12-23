"""Curated (hand-maintained, engine-validated) metadata layer (L2)."""

from __future__ import annotations

import tomllib
from functools import lru_cache
from importlib import resources


@lru_cache(maxsize=None)
def load(name: str) -> dict:
    data = resources.files(__package__).joinpath(f"{name}.toml").read_bytes()
    return tomllib.loads(data.decode("utf-8"))


def command_categories() -> dict[str, str]:
    """Lower-case command name -> category."""
    out: dict[str, str] = {}
    for cat, names in load("commands")["categories"].items():
        for n in names:
            out[n.lower()] = cat
    return out


def abort_error_codes() -> frozenset[int]:
    return frozenset(load("commands")["abort"]["error_codes"])


def per_winding() -> dict[str, dict[str, set[str]]]:
    """class (lower) -> {'names': per-winding props, 'arrays': all-winding array props} (lower case)."""
    out: dict[str, dict[str, set[str]]] = {}
    for e in load("properties").get("per_winding", []):
        out[e["class"].lower()] = {"names": {n.lower() for n in e["names"]},
                                   "arrays": {n.lower() for n in e.get("arrays", [])}}
    return out


def insert_before() -> dict[str, tuple[set[str], set[str]]]:
    """class (lower) -> (props that must precede, props they must precede) (lower case)."""
    return {e["class"].lower(): ({p.lower() for p in e["props"]}, {b.lower() for b in e["before"]})
            for e in load("properties").get("insert_before", [])}


@lru_cache(maxsize=None)
def names() -> dict[tuple[str, str], tuple[str, ...] | None]:
    """(class, property) in lower case -> the classes of the elements it names (() if they are
    written in full), or None for a property that names a bus."""
    return {(c.lower(), p.lower()): None if e.get("bus") else tuple(e["classes"])
            for e in load("properties").get("names", [])
            for c in (e["class"] if isinstance(e["class"], list) else [e["class"]]) for p in e["props"]}


@lru_cache(maxsize=None)
def command_names() -> dict[str, tuple[list[str], dict[str, tuple[str, ...] | None]]]:
    """command (lower) -> its parameters, in order (none for Set: its options), and which of them name
    something: parameter (lower) -> None for a bus, or the classes of the object, as in :func:`names`."""
    return {e["command"].lower(): ([p.lower() for p in e.get("order", [])], {
        p.lower(): None if kind == "bus" else () if kind == "any" else (kind,)
        for kind, params in e.items() if kind not in ("command", "order") for p in params})
        for e in load("commands").get("names", [])}


def attach() -> dict[str, dict]:
    """class (lower) -> what placing it on an element writes (see properties.toml)."""
    return {e["class"].lower(): e for e in load("properties").get("attach", [])}


def tables() -> dict[str, dict]:
    """class (lower) -> how its lists or matrices are edited as a table (see properties.toml)."""
    return {e["class"].lower(): e for e in load("properties").get("table", [])}


def essentials() -> dict[str, list[str]]:
    """class (lower) -> the properties shown first, in Essentials; no entry: all of them."""
    return {e["class"].lower(): e["names"] for e in load("properties").get("essentials", [])}


def copied_at_assignment() -> set[str]:
    """Classes (lower case) whose objects are copied by the objects referencing them."""
    return {c.lower() for c in load("properties").get("copied_at_assignment", [])}
