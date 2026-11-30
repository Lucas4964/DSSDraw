"""OpenDSS executive command resolution (pure Python, no engine calls).

The command list itself is always obtained from the running engine
(``DSSExecutive.Command(i)``), never hard-coded.  This module only implements
the *lookup rule* of the official ``TCommandList.GetCommand``:

1. exact, case-insensitive match;
2. otherwise the first command, in engine order, that starts with the given
   abbreviation (case-insensitive).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CommandCatalog:
    names: list[str]                      # engine order, 1-based index = position + 1
    help: list[str] = field(default_factory=list)
    _lower: list[str] = field(default_factory=list, repr=False)
    _exact: dict[str, int] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        self._lower = [n.lower() for n in self.names]
        self._exact = {}
        for i, n in enumerate(self._lower):
            self._exact.setdefault(n, i)

    def resolve(self, token: str) -> str | None:
        """Return the canonical command name for ``token`` (or None)."""
        if not token:
            return None
        t = token.lower()
        i = self._exact.get(t)
        if i is not None:
            return self.names[i]
        for i, n in enumerate(self._lower):
            if n.startswith(t):
                return self.names[i]
        return None
