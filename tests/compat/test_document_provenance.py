"""Family 1 (byte identity) and provenance cross-check against the engine."""

from __future__ import annotations

import pytest

from conftest import CORPUS
from dssdraw.project.document import Document
from dssdraw.project.provenance import build_provenance

pytestmark = pytest.mark.compat


@pytest.fixture
def baseline_objects(engines, tmp_path):
    """Objects that exist right after 'clear' + 'new circuit' (engine defaults)."""
    e = engines("baseline")
    e.call("command", "clear")
    e.call("command", "new circuit.baseline")
    st = e.call("state_dump", include_options=False)
    return {f"{c.lower()}.{n}" for c, objs in st.classes.items() for n in objs}


@pytest.mark.parametrize("key", sorted(CORPUS))
def test_corpus_byte_identity_and_provenance(engines, case_copy, key, baseline_objects):
    master = case_copy(key)
    e = engines()
    report = e.call("replay", str(master))
    classes = e.call("executive_catalog")["classes"]
    doc = Document.from_report(report)

    # 1. untouched documents are written back byte-identically
    for sf in doc.files:
        assert sf.to_bytes() == sf.path.read_bytes(), sf.path

    # 2. static target resolution agrees with the engine on every statement
    prov = build_provenance(doc, classes)
    opaque = [f"{doc.location(doc.statements[r.index])}: {r.note}" for r in prov.opaque]
    assert not opaque, "opaque statements:\n" + "\n".join(opaque[:20])

    # 3. every object in the engine is either an engine default or has a located definition
    st = e.call("state_dump", include_options=False)
    live = {f"{c.lower()}.{n}" for c, objs in st.classes.items() for n in objs}
    undefined = sorted(k for k in live - baseline_objects if k not in prov.definition)
    assert not undefined, f"objects without a located definition: {undefined[:20]}"


def test_provenance_details(engines, tmp_path):
    from test_replay_equivalence import COORDS, SYNTAX, _write

    _write(tmp_path, {"master.dss": SYNTAX, "coords.csv": COORDS})
    e = engines()
    report = e.call("replay", str(tmp_path / "master.dss"))
    doc = Document.from_report(report)
    prov = build_provenance(doc, e.call("executive_catalog")["classes"])
    assert not prov.opaque

    def lines_of(cls, name):
        return [doc.statements[i].line for i in prov.statements_of(cls, name)]

    text = SYNTAX.decode().splitlines()
    line_no = {l: n + 1 for n, l in enumerate(text)}
    assert lines_of("Load", "ld1") == [line_no["new load.ld1 bus1=b2 kv=12.47 kw=100 pf=0.9"],
                                       line_no["load.ld1.kw=150 kvar=40"], line_no["kvar=45"]]
    assert lines_of("Line", "l1") == [line_no["new line.l1 sourcebus b2 linecode=lc1 length=1.5 units=km"],
                                      line_no["~ normamps=400"], line_no["more emergamps=600"],
                                      line_no["m faultrate=0.2"]]
    assert lines_of("Line", "l2") == [line_no["new line.l2 like=l1 bus1=b2 bus2=b3"],
                                      line_no["disable line.l2"], line_no["enable line.l2"],
                                      line_no["open line.l2 2"]]
    assert prov.definition["load.ld2"] == next(i for i, s in enumerate(doc.statements)
                                               if s.line == line_no["ne load.ld2 3 b3 12.47 50"])
    assert [doc.statements[i].line for i in prov.batches] == [line_no["batchedit load..* vminpu=0.9"]]
    # edit of a non-existent object is recognised as a no-op, not as opaque
    noop = [r for r in prov.resolutions if "does not exist" in r.note]
    assert [doc.statements[r.index].line for r in noop] == [line_no["edit line.nonexist r1=1"]]
