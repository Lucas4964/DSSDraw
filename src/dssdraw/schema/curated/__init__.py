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
