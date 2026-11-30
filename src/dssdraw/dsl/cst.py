"""Lossless source files.

A :class:`SourceFile` keeps the exact bytes of a DSS script, split into
physical lines with their terminators, so that an untouched file is written
back byte-identically and an edited file changes only the edited bytes.

Display text: OpenDSS reads scripts with the ANSI code page (cp1252 here).  A
file that is valid UTF-8 and contains non-ASCII bytes is *displayed* as UTF-8
(what its author typed) but flagged, because the engine reads those bytes as
ANSI.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from ..engine.textfile import PhysicalLine, join_lines, split_lines
from .lexer import Token, tokenize

ANSI = "cp1252"


def guess_display_encoding(data: bytes) -> tuple[str, bool]:
    """(encoding for display, engine_reads_differently)."""
    if all(b < 0x80 for b in data):
        return "ascii", False
    try:
        data.decode("utf-8")
        return "utf-8", True
    except UnicodeDecodeError:
        return ANSI, False


@dataclass
class SourceFile:
    path: Path
    data: bytes
    lines: list[PhysicalLine] = field(default_factory=list)
    display_encoding: str = ANSI
    encoding_mismatch: bool = False     # UTF-8 file read by the engine as ANSI

    @classmethod
    def from_bytes(cls, path: Path | str, data: bytes) -> "SourceFile":
        enc, mismatch = guess_display_encoding(data)
        return cls(Path(path), data, split_lines(data), enc, mismatch)

    @classmethod
    def read(cls, path: Path | str) -> "SourceFile":
        p = Path(path)
        return cls.from_bytes(p, p.read_bytes())

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()

    def line_bytes(self, number: int) -> bytes:
        return self.lines[number - 1].content

    def line_text(self, number: int) -> str:
        enc = "cp1252" if self.display_encoding == "ascii" else self.display_encoding
        return self.lines[number - 1].content.decode(enc, "replace")

    def tokens(self, number: int) -> list[Token]:
        """Tokens of a line (cached: a SourceFile's bytes never change)."""
        cache = self.__dict__.setdefault("_tok_cache", {})
        toks = cache.get(number)
        if toks is None:
            toks = cache[number] = tokenize(self.line_bytes(number))
        return toks

    def head_tokens(self, number: int, k: int = 2) -> list[Token]:
        """First ``k`` tokens of a line (cheap; full tokens are reused when cached)."""
        full = self.__dict__.get("_tok_cache", {}).get(number)
        if full is not None:
            return full[:k]
        cache = self.__dict__.setdefault("_head_cache", {})
        key = (number, k)
        toks = cache.get(key)
        if toks is None:
            toks = cache[key] = tokenize(self.line_bytes(number), limit=k)
        return toks

    def to_bytes(self) -> bytes:
        return join_lines(self.lines)
