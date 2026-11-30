from dssdraw.engine.commands import CommandCatalog

# A slice of the real engine order (New, Edit, ..., Compile, ..., Clear, ..., Calcvoltagebases)
NAMES = ["New", "Edit", "More", "M", "~", "Select", "Save", "Show", "Solve", "Enable", "Disable",
         "Plot", "Reset", "Compile", "Set", "Dump", "Open", "Close", "//", "Redirect", "Help",
         "Quit", "?", "Next", "Panel", "Sample", "Clear", "About", "Calcvoltagebases"]


def test_exact_match_wins_over_prefix():
    cat = CommandCatalog(NAMES)
    assert cat.resolve("m") == "M"          # exact "M" beats prefix "More"
    assert cat.resolve("MORE") == "More"


def test_first_prefix_in_engine_order():
    cat = CommandCatalog(NAMES)
    assert cat.resolve("c") == "Compile"     # Compile precedes Close/Clear/Calcv...
    assert cat.resolve("cl") == "Close"
    assert cat.resolve("cle") == "Clear"
    assert cat.resolve("calcv") == "Calcvoltagebases"
    assert cat.resolve("redir") == "Redirect"
    assert cat.resolve("s") == "Select"


def test_unknown():
    cat = CommandCatalog(NAMES)
    assert cat.resolve("zzz") is None
    assert cat.resolve("") is None
