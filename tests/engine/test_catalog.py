"""The curated command table must match the live engine exactly."""

from dssdraw.schema import curated


def test_every_engine_command_has_a_category(engines):
    cat = engines().call("executive_catalog")
    categories = curated.command_categories()
    missing = [c for c in cat["commands"] if c.lower() not in categories]
    assert not missing, f"commands without a curated category: {missing}"


def test_curated_commands_exist_in_engine(engines):
    cat = engines().call("executive_catalog")
    live = {c.lower() for c in cat["commands"]}
    stale = sorted(n for n in curated.command_categories() if n not in live)
    assert not stale, f"curated commands unknown to the engine: {stale}"


def test_options_and_help_are_dynamic(engines):
    cat = engines().call("executive_catalog")
    assert len(cat["options"]) == len(cat["option_help"]) > 100
    assert len(cat["commands"]) == len(cat["command_help"]) > 100
    assert any(o.lower() == "voltagebases" for o in cat["options"])
