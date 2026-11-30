"""Reading DSS script files the way the official engine does.

OpenDSS reads scripts with Delphi ``Readln`` on a ``TextFile``.  We keep the
raw bytes of every physical line so that they can be forwarded to the engine
untouched (``DSSPut_Command`` converts them with the ANSI code page, exactly as
``Readln`` does), and so that files can be written back byte-identically.

Rules measured on engine 11.x (tests/compat/test_replay_equivalence.py):

* only LF ends a line; a CR immediately before the LF is part of the line
  terminator (CR LF); a lone CR is an ordinary character of the line;
* a Ctrl+Z (0x1A) at the *start* of a line is end-of-file (Delphi ``Eof`` on
  text files); elsewhere in a line it is an ordinary character;
* a UTF-8 BOM is *not* stripped: its bytes are part of the first line.
"""

from __future__ import annotations

from dataclasses import dataclass

CTRL_Z = 0x1A


@dataclass(frozen=True)
class PhysicalLine:
    number: int        # 1-based
    start: int         # byte offset of the first content byte
    content: bytes     # without terminator
    eol: bytes         # b"\r\n", b"\n" or b"" (last line)


def split_lines(data: bytes) -> list[PhysicalLine]:
    out: list[PhysicalLine] = []
    n = len(data)
    i = 0
    num = 0
    while i < n:
        j = data.find(b"\n", i)
        if j < 0:
            content, eol, nxt = data[i:], b"", n
        elif j > i and data[j - 1] == 0x0D:
            content, eol, nxt = data[i:j - 1], b"\r\n", j + 1
        else:
            content, eol, nxt = data[i:j], b"\n", j + 1
        num += 1
        out.append(PhysicalLine(num, i, content, eol))
        i = nxt
    return out


def join_lines(lines: list[PhysicalLine]) -> bytes:
    return b"".join(l.content + l.eol for l in lines)


def engine_lines(data: bytes) -> list[PhysicalLine]:
    """Physical lines the engine actually reads (stops at a leading Ctrl+Z)."""
    out = []
    for pl in split_lines(data):
        if pl.content[:1] == bytes((CTRL_Z,)):
            break
        out.append(pl)
    return out
