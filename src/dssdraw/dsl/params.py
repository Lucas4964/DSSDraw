"""Map the parameters of an object-editing statement to property indices.

Mirrors the ``Edit`` loop of every OpenDSS class (e.g. ``TLine.Edit``):

* the parameter pointer starts at 0 for every Edit call (New/Edit/More/~);
* a named parameter sets the pointer to the property it names (exact match,
  else first prefix match in property order);
* an unknown name sets the pointer to 0 (the engine reports "Unknown
  parameter" and continues);
* a positional parameter advances the pointer by one;
* the loop ends at the first empty value.
"""

from __future__ import annotations

from .lexer import Token


def edit_params(command: str, toks: list[Token]) -> list[tuple[int, Token, str]] | None:
    """[(token index, token, parameter name)] of the parameters an Edit receives.

    ``command`` is the canonical command in lower case ('' for the
    ``prop=value`` / ``Class.obj.prop=value`` forms).
    """
    if command in ("new", "edit"):
        return [(k, t, t.name) for k, t in enumerate(toks) if k >= 2]
    if command in ("more", "m", "~"):
        return [(k, t, t.name) for k, t in enumerate(toks) if k >= 1]
    if command == "" and toks and toks[0].name:
        name = toks[0].name
        d1 = name.find(".")
        prop = name if d1 < 0 else name[d1 + 1:]
        d2 = prop.find(".")
        if d1 >= 0 and d2 >= 0:
            prop = prop[d2 + 1:]
        return [(0, toks[0], prop)] + [(k, t, t.name) for k, t in enumerate(toks) if k >= 1]
    if command == "batchedit":
        return [(k, t, t.name) for k, t in enumerate(toks) if k >= 2]
    return None


def resolve_name(names_lower: list[str], name: str) -> int:
    """1-based property index for ``name`` (exact, else first prefix), 0 if none."""
    low = name.lower()
    for i, n in enumerate(names_lower):
        if n == low:
            return i + 1
    for i, n in enumerate(names_lower):
        if n.startswith(low):
            return i + 1
    return 0


def map_params(params: list[tuple[int, Token, str]], names_lower: list[str],
               exact: dict[str, int] | None = None) -> list[tuple[int, Token, int]]:
    """[(token index, token, 1-based property index)] for the parameters applied.

    ``exact`` (name -> 1-based index) avoids a linear scan for exact names."""
    out = []
    ptr = 0
    for k, tok, pname in params:
        if not tok.value:
            break
        if pname:
            ptr = (exact.get(pname.lower()) if exact is not None else None) or resolve_name(names_lower, pname)
            if ptr == 0:
                continue
        else:
            ptr += 1
        if 1 <= ptr <= len(names_lower):
            out.append((k, tok, ptr))
    return out
