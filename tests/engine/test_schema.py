"""M2: the schema comes from the live engine; derived layers are validated."""

import pytest

from dssdraw.schema import curated, model
from dssdraw.schema.infer import capi_hints
from dssdraw.schema.registry import build_from_raw, load_schema, probe_raw


@pytest.fixture(scope="module")
def raw():
    return probe_raw()


@pytest.fixture(scope="module")
def schema(raw):
    return build_from_raw(raw)


def test_all_engine_classes_present(schema, raw):
    live = {c for c in raw["catalog"]["classes"] if c.lower() != "solution"}
    assert set(schema.classes) == live
    assert len(schema.commands) == len(raw["catalog"]["commands"])
    assert len(schema.options) == len(raw["catalog"]["options"])


def test_categories(schema):
    cat = {n: c.category for n, c in schema.classes.items()}
    assert cat["Line"] == cat["Transformer"] == cat["AutoTrans"] == model.PD
    assert cat["Load"] == cat["PVSystem"] == cat["Storage"] == cat["Generator"] == model.PC
    assert cat["RegControl"] == cat["CapControl"] == cat["InvControl"] == cat["Relay"] == model.CONTROL
    assert cat["EnergyMeter"] == cat["Monitor"] == model.METER
    assert cat["LineCode"] == cat["LoadShape"] == cat["XYcurve"] == cat["TShape"] == model.GENERAL
    assert cat["Vsource"] == cat["Isource"] == model.SOURCE


def test_property_order_and_help_from_engine(schema, raw):
    a = raw["classes"]["Line"]["a"]
    line = schema.cls("line")
    assert [p.name for p in line.properties] == a["names"]
    assert [p.help for p in line.properties] == a["help"]
    assert line.resolve("len").name.lower() == "length"          # engine abbreviation rule


def test_default_classification(schema):
    load = schema.cls("Load")
    assert (load.resolve("kW").default, load.resolve("kW").default_kind) == ("10", model.STATIC)
    assert load.resolve("bus1").default_kind == model.NAME_DERIVED
    assert load.resolve("basefreq").default_kind == model.CONTEXT


def test_engine_crash_classes_are_reported_not_hidden(schema):
    broken = {n: c.probe_error for n, c in schema.classes.items() if not c.properties}
    for name, err in broken.items():
        assert err, f"{name} has no properties and no explanation"


def test_typed_layers(schema):
    line, load, tr = schema.cls("Line"), schema.cls("Load"), schema.cls("Transformer")
    assert line.resolve("linecode").kind == model.K_REF and line.resolve("linecode").ref_classes == ["LineCode"]
    assert line.resolve("rmatrix").kind == model.K_MATRIX
    assert line.resolve("bus1").kind == model.K_BUS and "terminal" in line.resolve("bus1").roles
    assert load.resolve("conn").kind == model.K_ENUM and "delta" in load.resolve("conn").enum
    assert load.resolve("daily").kind == model.K_REF and load.resolve("daily").ref_classes == ["LoadShape"]
    assert load.resolve("kV").unit == "kV"
    assert tr.resolve("wdg").roles == ["winding-selector"]


def test_essentials_exist_in_engine(schema):
    """The short lists are written by hand: every name must be one of the engine's, letter by letter."""
    entries = curated.load("properties")["essentials"]
    assert len(entries) == len(curated.essentials()) >= 21
    for e in entries:
        ci = schema.cls(e["class"])
        assert ci is not None and ci.name == e["class"], f"essentials: class {e['class']} unknown to the engine"
        names = {p.name for p in ci.properties}
        missing = [n for n in e["names"] if n not in names]
        assert not missing and len(set(e["names"])) == len(e["names"]), f"essentials of {ci.name}: {missing}"


def test_curated_entries_exist_in_engine(schema):
    for e in curated.load("properties").get("property", []):
        ci = schema.cls(e["class"])
        assert ci is not None, f"curated class {e['class']} unknown to the engine"
        p = ci.resolve(e["name"])
        assert p is not None and p.name.lower() == e["name"].lower(), f"curated {e['class']}.{e['name']} unknown"


def test_curated_tables_exist_in_engine(schema):
    assert "linecode" in curated.copied_at_assignment()             # read from the top of the file
    tables = curated.tables()
    assert {"loadshape", "xycurve", "tcc_curve", "spectrum", "priceshape", "tshape", "linecode"} <= set(tables)
    for t in tables.values():
        ci = schema.cls(t["class"])
        names = [t[k] for k in ("count", "hours", "pairs", "order") if k in t]
        names += t.get("columns", []) + t.get("matrices", []) + t.get("files", []) + t.get("optional", [])
        names += [n for k, v in t.get("synonyms", {}).items() for n in (k, *v)]
        assert names and all(n in [p.name for p in ci.properties] for n in names), t["class"]


def test_hints_only_apply_to_live_names(schema):
    applied = sum(1 for c in schema.classes.values() for p in c.properties if p.kind_source == "capi-hint")
    assert applied > 500
    for cls, props in capi_hints().items():
        ci = schema.cls(cls)
        if ci is None:
            continue
        live = {p.name.lower() for p in ci.properties}
        for p in ci.properties:
            if p.kind_source == "capi-hint":
                assert p.name.lower() in props and p.name.lower() in live


def test_roundtrip_and_cache(schema):
    s2 = model.Schema.from_dict(schema.to_dict())
    assert s2.to_dict() == schema.to_dict()
    cached = load_schema()
    assert cached.dll_sha256 == schema.dll_sha256 and set(cached.classes) == set(schema.classes)
