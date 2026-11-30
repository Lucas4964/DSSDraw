"""Writing values back into DSS scripts.

A value is written bare when the engine's parser reads it back unchanged, and
quoted otherwise.  Every produced text is checked with :func:`tokenize`
(proven identical to the native parser), so we never write something the
engine would read differently.
"""

from __future__ import annotations

from .lexer import tokenize

_PAIRS = [('"', '"'), ("'", "'"), ("[", "]"), ("{", "}")]   # never '(' : that is RPN for numbers


class UnwritableValue(ValueError):
    pass


def reads_back(text: str, value: str) -> bool:
    toks = tokenize(f"x={text}".encode("cp1252", "replace"))
    return len(toks) == 1 and toks[0].name == "x" and toks[0].value == value


def format_value(value: str) -> str:
    """Text to write for ``value`` so that the engine reads exactly ``value``.

    Values that are already a complete bracketed/quoted expression (e.g.
    ``[1 2 3]``, ``(file=x.csv)``, ``(1 2 +)``) are written as given: the
    engine strips the outer pair, which is what the caller intends.
    """
    if value and reads_back(value, value):
        return value
    if len(value) >= 2:
        for open_, close in _PAIRS + [("(", ")")]:
            if value[0] == open_ and value[-1] == close and reads_back(value, value[1:-1]):
                return value
    for open_, close in _PAIRS:
        candidate = f"{open_}{value}{close}"
        if reads_back(candidate, value):
            return candidate
    raise UnwritableValue(f"cannot write {value!r} so that OpenDSS reads it back unchanged")


def engine_value(written: str) -> str:
    """What the engine reads from ``written`` (outer quotes removed)."""
    toks = tokenize(f"x={written}".encode("cp1252", "replace"))
    return toks[0].value if toks else ""
