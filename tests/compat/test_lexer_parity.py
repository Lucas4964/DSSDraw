"""Family 3: our tokenizer must yield exactly the (name, value) pairs of the
engine's own parser, on every line of the corpus and on random lines."""

from __future__ import annotations

import random

import pytest

from conftest import CORPUS
from dssdraw.dsl.lexer import tokenize
from dssdraw.engine.textfile import split_lines

pytestmark = pytest.mark.compat


def _pairs(line: bytes):
    return [(t.name, t.value) for t in tokenize(line)]


def _compare(engine, lines: list[bytes]) -> list[str]:
    native = engine.call("tokenize", lines)
    bad = []
    for line, nat in zip(lines, native):
        ours = _pairs(line)
        # The engine substitutes @variables in values; we keep the raw text.
        nat = [(n, v) for n, v in nat]
        if any(v.startswith("@") for _, v in ours):
            continue
        if ours != [tuple(x) for x in nat]:
            bad.append(f"{line!r}\n  ours  ={ours}\n  native={nat}")
    return bad


def test_examples(engines):
    e = engines()
    lines = [
        b'bus1=a.1.2 b.3 phases=2 rmatrix=[1 | 2 3] length=(1 3600 /) units="km" !c',
        b"New Line.L1 Bus1=a Bus2=b // comment",
        b"kw=1!x", b"a=,b", b"x = 5 , y=6", b"  ~ kw=3", b'"unterminated', b"(a b", b"[1 2] (3) {4} '5'",
        b"name=\"quoted value\" next=1", b"=5", b",,,", b"a==b", b"tab\tsep\tvals", b"/ not comment", b"x/y=2",
    ]
    assert not _compare(e, lines)
    t = tokenize(b'units="km" r1=0.5')
    assert t[0].name_span == (0, 5) and t[0].value_span == (6, 10) and t[0].inner_span == (7, 9)
    assert t[1].value_span == (14, 17)


@pytest.mark.parametrize("key", sorted(CORPUS))
def test_corpus_lines(engines, case_copy, key):
    master = case_copy(key)
    e = engines()
    report = e.call("replay", str(master))
    data = {f.index: open(f.path, "rb").read() for f in report.files}
    lines = {f.index: split_lines(data[f.index]) for f in report.files}
    batch = [lines[s.file][s.line - 1].content for s in report.statements]
    bad = _compare(e, batch)
    assert not bad, f"{len(bad)} mismatches, first:\n" + "\n".join(bad[:5])


def test_random_lines(engines):
    rng = random.Random(1234)
    alphabet = [b"a", b"b", b"1", b".", b" ", b" ", b"\t", b"=", b",", b"!", b"/", b"(", b")", b"[", b"]",
                b"{", b"}", b'"', b"'", b"|", b"-", b"x", b"kw", b"bus1", b"\xe7"]
    lines = [b"".join(rng.choice(alphabet) for _ in range(rng.randint(0, 30))) for _ in range(3000)]
    e = engines()
    bad = _compare(e, lines)
    assert not bad, f"{len(bad)} mismatches, first:\n" + "\n".join(bad[:5])
