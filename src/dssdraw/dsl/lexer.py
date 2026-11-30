"""Tokenizer for OpenDSS command lines, with byte spans.

A line-for-line port of the official ``TParser.GetToken`` / ``GetNextParam``
(ParserDel.pas), so that ``(name, value)`` pairs are exactly what the engine
sees.  On top of that it records *where* each name and value is in the line,
which the engine cannot tell us and which in-place editing needs.

Parity with the native parser is verified on the whole corpus
(tests/compat/test_lexer_parity.py).

Rules (defaults of TParser):
  delimiters ``,`` and ``=``; whitespace space and TAB; quote pairs
  ``()``, ``""``, ``''``, ``[]``, ``{}``; ``!`` or ``//`` starts a comment
  outside quotes.  The line is processed as ``line + b" "`` (SetCmdString).

Works on bytes: OpenDSS converts lines with a single-byte ANSI code page, so
byte offsets are character offsets.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_WS = b" \t"
_DELIMS = b",="
_BEGIN_Q = b"(\"'[{"
_DELIM_RE = re.compile(rb"[ \t,=!]|//")
_END_Q = b")\"']}"


@dataclass(frozen=True)
class Token:
    name: str                       # '' for positional parameters
    value: str                      # value text (quotes removed)
    name_span: tuple[int, int] | None
    value_span: tuple[int, int]     # whole value incl. quotes, 0-based [start, end)
    inner_span: tuple[int, int]     # value text without quotes
    quote: str = ""                 # opening quote char, '' if unquoted

    @property
    def quoted(self) -> bool:
        return bool(self.quote)


@dataclass
class _State:
    buf: bytes
    pos: int = 1                    # 1-based, as in Delphi
    last_delim: int = 0x20          # ' '


def _skip_ws(st: _State) -> None:
    n = len(st.buf)
    while st.pos < n and st.buf[st.pos - 1] in _WS:
        st.pos += 1


def _is_comment(buf: bytes, pos: int) -> bool:
    c = buf[pos - 1]
    if c == 0x21:  # '!'
        return True
    return c == 0x2F and len(buf) > pos and buf[pos] == 0x2F  # '//'


def _is_delimiter(st: _State, pos: int) -> bool:
    buf = st.buf
    if _is_comment(buf, pos):
        st.last_delim = 0x21
        return True
    c = buf[pos - 1]
    if c in _DELIMS:
        st.last_delim = c
        return True
    if c in _WS:
        st.last_delim = 0x20
        return True
    return False


def _get_token(st: _State) -> tuple[bytes, int, int, int, int, str]:
    """Return (text, outer_start, outer_end, inner_start, inner_end, quote) with 1-based
    inclusive-start/exclusive-end positions."""
    buf = st.buf
    n = len(buf)
    text = b""
    o0 = o1 = i0 = i1 = st.pos
    quote = ""
    if st.pos <= n:
        c = buf[st.pos - 1]
        qi = _BEGIN_Q.find(c)
        if qi >= 0:
            end_char = _END_Q[qi]
            quote = chr(c)
            o0 = st.pos
            st.pos += 1
            start = st.pos
            k = buf.find(end_char, start - 1, n - 1)          # first end char at a position < n
            st.pos = k + 1 if k >= 0 else n
            text = buf[start - 1:st.pos - 1]
            i0, i1 = start, st.pos
            if st.pos < n:
                st.pos += 1               # past end char
            o1 = st.pos
        else:
            start = st.pos
            # first delimiter at a position < n (same rule as _is_delimiter, without a
            # Python call per character)
            m = _DELIM_RE.search(buf, start - 1, n - 1)
            if m is not None:
                ch = buf[m.start()]
                st.last_delim = 0x21 if ch in (0x21, 0x2F) else (ch if ch in _DELIMS else 0x20)
                st.pos = m.start() + 1
            else:
                st.pos = n
            text = buf[start - 1:st.pos - 1]
            o0 = i0 = start
            o1 = i1 = st.pos
        if st.last_delim == 0x21:
            st.pos = n + 1
        else:
            if st.last_delim == 0x20:
                _skip_ws(st)
            if st.pos <= n and buf[st.pos - 1] in _DELIMS:
                st.last_delim = buf[st.pos - 1]
                st.pos += 1
            _skip_ws(st)
    return text, o0, o1, i0, i1, quote


def tokenize(line: bytes, encoding: str = "cp1252", limit: int | None = None) -> list[Token]:
    """All (name, value) parameters of a line, as the engine's parser yields them.

    Iteration stops when both name and value are empty (like
    ``session.tokenize``).  Note that the engine's *Edit* loops stop at the
    first empty value; see :func:`effective`.

    A NUL byte ends the line: lines reach the engine as C strings.
    ``limit`` stops after that many parameters (the first ones are exact).
    """
    nul = line.find(b"\x00")
    if nul >= 0:
        line = line[:nul]
    st = _State(line + b" ")
    _skip_ws(st)
    n = len(st.buf)
    out: list[Token] = []
    guard = len(line) + 2
    while True:
        if st.pos <= n:
            st.last_delim = 0x20
            t, o0, o1, i0, i1, q = _get_token(st)
            name_span = None
            name = b""
            if st.last_delim == 0x3D:  # '='
                name, name_span = t, (o0 - 1, o1 - 1)
                t, o0, o1, i0, i1, q = _get_token(st)
        else:
            name, t, name_span = b"", b"", None
            o0 = o1 = i0 = i1 = n
            q = ""
        if not name and not t:
            break
        out.append(Token(name.decode(encoding, "replace"), t.decode(encoding, "replace"), name_span,
                         (o0 - 1, min(o1 - 1, len(line))), (i0 - 1, min(i1 - 1, len(line))), q))
        guard -= 1
        if guard <= 0 or (limit is not None and len(out) >= limit):
            break
    return out


def effective(tokens: list[Token]) -> list[Token]:
    """Tokens an object Edit actually applies (stops at the first empty value)."""
    out = []
    for t in tokens:
        if not t.value:
            break
        out.append(t)
    return out
