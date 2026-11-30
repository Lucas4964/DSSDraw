"""Family 2: our statement-by-statement replay must be indistinguishable from a
native ``Compile`` in the official engine (identical StateDump)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from conftest import CORPUS

pytestmark = pytest.mark.compat


def _assert_equivalent(engines, master: Path):
    native, ours = engines("native"), engines("replay")
    code, msg = native.call("compile_native", str(master))
    report = ours.call("replay", str(master))
    a, b = native.call("state_dump"), ours.call("state_dump")
    diff = a.diff(b)
    assert not diff, "native vs replay differ:\n" + "\n".join(diff)
    assert os.path.normcase(native.call("getcwd")) == os.path.normcase(ours.call("getcwd"))
    return report, a


@pytest.mark.parametrize("key", sorted(CORPUS))
def test_corpus_case(engines, case_copy, key):
    report, state = _assert_equivalent(engines, case_copy(key))
    assert state.elements, "circuit should not be empty"
    assert report.files[0].path.lower().endswith(Path(CORPUS[key]).name.lower())


# --------------------------------------------------------------- stress scripts
def _write(root: Path, files: dict[str, bytes]) -> None:
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)


SYNTAX = b"""clear
! comment line
// slash comment
new circuit.stress basekv=12.47 phases=3 ! trailing comment
/* block comment start
new line.should_not_exist bus1=x bus2=y
still inside */ new line.also_skipped bus1=x bus2=y
   /* indented: not a block comment for OpenDSS
new linecode.lc1 nphases=3 r1=0.1 x1=0.2 r0=0.3 x0=0.6 units=km
new line.l1 sourcebus b2 linecode=lc1 length=1.5 units=km
~ normamps=400
more emergamps=600
m faultrate=0.2
new load.ld1 bus1=b2 kv=12.47 kw=100 pf=0.9
load.ld1.kw=150 kvar=40
kvar=45
new line.l2 like=l1 bus1=b2 bus2=b3
ne load.ld2 3 b3 12.47 50
var @kv=12.47
new load.ld3 bus1=b3.1 phases=1 kv=@kv kw=(10 5 +)
new transformer.t1 phases=3 windings=2 buses=[b3 b4] conns=[delta wye] kvs=[12.47 0.48] kvas=[500 500] xhl=6
~ wdg=2 %r=0.5
batchedit load..* vminpu=0.9
new capacitor.c1 bus1=b4 kvar=100 kv=0.48
new energymeter.m1 element=line.l1 terminal=1
new monitor.mon1 element=line.l1 terminal=1 mode=1
disable line.l2
enable line.l2
open line.l2 2
set voltagebases=[12.47 0.48]
calcv
buscoords coords.csv
edit line.nonexist r1=1
foo
new line.bad bus1=a phases=x
"""

COORDS = b"sourcebus, 0, 0\nb2 10 0\nb3,20,0\nb4\t30\t5\nunknown_bus, 1, 1\n"


def test_stress_syntax(engines, tmp_path):
    _write(tmp_path, {"master.dss": SYNTAX, "coords.csv": COORDS})
    report, state = _assert_equivalent(engines, tmp_path / "master.dss")
    names = state.classes["Line"]
    assert "should_not_exist" not in names and "also_skipped" not in names
    assert {e.error for e in report.errors} >= {302, 303}


def test_stress_includes_and_cwd(engines, tmp_path):
    _write(tmp_path, {
        "master.dss": b"clear\nnew circuit.inc\nredirect sub\\a.dss\ncompile sub2\\c.dss\nredirect d.dss\n",
        "sub/a.dss": b"new load.a bus1=x kw=1\nredirect ..\\b.dss\n",
        "b.dss": b"new load.b bus1=x kw=2\n",
        "sub2/c.dss": b"new load.c bus1=x kw=3\n",
        "sub2/d.dss": b"new load.d bus1=x kw=4\n",
    })
    report, state = _assert_equivalent(engines, tmp_path / "master.dss")
    assert set(state.classes["Load"]) == {"a", "b", "c", "d"}
    assert len(report.files) == 5


def test_stress_missing_file_aborts_like_native(engines, tmp_path):
    _write(tmp_path, {
        "master.dss": b"clear\nnew circuit.ab\nnew load.before bus1=x kw=1\n"
                      b"redirect sub\\lib.dss\nnew load.after bus1=x kw=1\n",
        "sub/lib.dss": b"new load.inner bus1=x kw=1\nredirect nothere.dss\nnew load.inner_after bus1=x kw=1\n",
    })
    report, state = _assert_equivalent(engines, tmp_path / "master.dss")
    assert report.aborted
    assert set(state.classes["Load"]) == {"before", "inner"}


def test_stress_bytes_bom_cr_ctrlz(engines, tmp_path):
    body = (b"\xef\xbb\xbfclear\r\nnew circuit.enc\r\n"
            b"new load.carga\xe7\xe3o bus1=barra\xe7 kw=1\r"           # cp1252 bytes, lone CR
            b"new load.l2 bus1=b kw=2\n"
            b"new load.l3 bus1=b kw=3\x1a\r\nnew load.after_ctrlz bus1=b kw=4\r\n")
    _write(tmp_path, {"master.dss": body})
    _assert_equivalent(engines, tmp_path / "master.dss")


# Which errors abort the rest of a native Compile (measured on engine 11.x).
ERROR_LINES = {
    "bad_int": ("new line.l1 bus1=a bus2=b phases=x", True),
    "bad_float": ("new load.z bus1=a kw=abc", True),
    "bad_rpn": ("new load.r bus1=a kw=(1 x +)", True),
    "second_circuit": ("new circuit.other", True),
    "missing_redirect": ("redirect nothere.dss", True),
    "missing_buscoords_file": ("buscoords nothere.csv", True),
    "dynamics_unsolved": ("set mode=dynamics", True),
    "unknown_cmd": ("foo bar", False),
    "duplicate": ("new load.dup bus1=a kw=1\nnew load.dup bus1=a kw=2", False),
    "unknown_prop": ("new load.z2 bus1=a notaprop=1", False),
    "unknown_option": ("set notanoption=1", False),
    "bad_linecode_ref": ("new line.l2 bus1=a bus2=b linecode=nonexistent", False),
    "bad_class": ("new notaclass.x", False),
    "bad_enum": ("new load.z3 bus1=a model=99", False),
    "select_missing": ("select line.nothere", False),
    "missing_loadshape_file": ("new loadshape.ls npts=3 mult=(file=nothere.csv)", False),
    "bad_node": ("new line.n bus1=a.x bus2=b", False),
    "neg_kv": ("new load.z5 bus1=a kv=-1", False),
}

# A non-numeric element inside a numeric array/matrix is undefined behaviour
# in the engine: the native run sometimes aborts silently (no error number)
# and sometimes *hangs* (memory corruption), so there is no reliable native
# reference.  The replay, guided by the typed schema, applies the statement
# up to that parameter, aborts like the native run, and never feeds the bad
# value to the engine.
UNDEFINED_ARRAYS = {
    "bad_matrix": "new linecode.lc nphases=2 rmatrix=[1 | x 2]",
    "bad_vector": "new load.v bus1=a zipv=[1 0 0 1 0 x 0.9]",
}
# Same input class, but deterministic natively (error 303): compared with native.
DETERMINISTIC_ARRAYS = {"bad_mult": "new loadshape.s npts=3 mult=[1 x 3]"}


def _guarded_replay(engines, tmp_path, line):
    from dssdraw.schema.infer import array_guard
    from dssdraw.schema.registry import load_schema

    _write(tmp_path, {"m.dss": f"clear\nnew circuit.c\n{line}\nnew load.after bus1=x kw=1\n".encode()})
    ours = engines("replay")
    return ours, ours.call("replay", str(tmp_path / "m.dss"), "faithful", array_guard(load_schema()))


@pytest.mark.parametrize("key", sorted(UNDEFINED_ARRAYS))
def test_invalid_numeric_array_is_never_sent(engines, tmp_path, key):
    from dssdraw.engine.protocol import Action

    ours, report = _guarded_replay(engines, tmp_path, UNDEFINED_ARRAYS[key])
    last = report.statements[-1]
    assert report.aborted and last.action == Action.INVALID_ARRAY and "aborts" in last.message
    state = ours.call("state_dump")                    # the engine is still healthy
    assert "after" not in state.classes["Load"]


@pytest.mark.parametrize("key", sorted(DETERMINISTIC_ARRAYS))
def test_invalid_numeric_array_matches_native_when_defined(engines, tmp_path, key):
    native = engines("native")
    ours, report = _guarded_replay(engines, tmp_path, DETERMINISTIC_ARRAYS[key])
    native.call("compile_native", str(tmp_path / "m.dss"))
    objects = lambda st: {c: sorted(o) for c, o in st.classes.items()}
    assert report.aborted
    assert objects(native.call("state_dump")) == objects(ours.call("state_dump"))


def test_stress_non_ascii_path(engines, tmp_path):
    root = tmp_path / "Área de Trabalho" / "projeção"
    _write(root, {"master.dss": b"clear\nnew circuit.na\nredirect sub\\x.dss\n",
                  "sub/x.dss": b"new load.x bus1=y kw=1\n"})
    report, state = _assert_equivalent(engines, root / "master.dss")
    assert "x" in state.classes["Load"]


FAST_PATH_EDGES = b"""clear
new circuit.fp
new load.a bus1=x kw=1
kw = 7
c = 3
new load.b bus1=x kw=2
m kvar = 1
~,kw=4
redirect   sub\\r.dss
new load.c bus1=x, kw=5
"""


def test_first_word_fast_path_edges(engines, tmp_path):
    """'kw = 7' (spaced '=') is an assignment, not the command 'kw' / 'c' -> Compile."""
    _write(tmp_path, {"m.dss": FAST_PATH_EDGES, "sub/r.dss": b"new load.r bus1=x kw=9\n"})
    report, state = _assert_equivalent(engines, tmp_path / "m.dss")
    assert state.classes["Load"]["a"][3] == "7"                        # kW of load a
    assert set(state.classes["Load"]) >= {"a", "b", "c", "r"}
