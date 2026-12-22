"""Reversible byte edits on the document's files.

Every change to a document is a list of :class:`TextEdit` (replace bytes
``[start, end)`` of one file).  Applying them yields :class:`AppliedEdit`
records that know the old bytes, so undo/redo replay exact byte changes.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


@dataclass(frozen=True)
class TextEdit:
    path: str
    start: int
    end: int
    new: bytes


@dataclass(frozen=True)
class AppliedEdit:
    path: str
    start: int
    old: bytes
    new: bytes

    def inverse(self) -> "AppliedEdit":
        return AppliedEdit(self.path, self.start, self.new, self.old)


class EditConflict(RuntimeError):
    pass


def apply_edits(buffers: dict[str, bytes], edits: list[TextEdit]) -> list[AppliedEdit]:
    """Apply edits (any order, non-overlapping per file) to ``buffers`` in place.

    Edits of one file are applied from the end of the file to its start, so
    the offsets of the remaining edits stay valid; the returned list is in
    application order (undo = inverses in reverse order).  Texts inserted at the
    same place end up in the order given.
    """
    by_file: dict[str, list[TextEdit]] = {}
    for e in edits:
        by_file.setdefault(norm(e.path), []).append(e)
    applied: list[AppliedEdit] = []
    for path, es in by_file.items():
        es = [e for _, e in sorted(enumerate(es), key=lambda ke: (ke[1].start, ke[1].end, ke[0]), reverse=True)]
        for a, b in zip(es[1:], es):
            if a.end > b.start:
                raise EditConflict(f"overlapping edits in {path}")
        data = buffers[path]
        for e in es:
            if not 0 <= e.start <= e.end <= len(data):
                raise EditConflict(f"edit outside {path}")
            applied.append(AppliedEdit(path, e.start, data[e.start:e.end], e.new))
            data = data[:e.start] + e.new + data[e.end:]
        buffers[path] = data
    return applied


def replay_applied(buffers: dict[str, bytes], applied: list[AppliedEdit]) -> None:
    """Re-apply recorded edits (redo, or undo with inverses in reverse order)."""
    for a in applied:
        data = buffers[a.path]
        if data[a.start:a.start + len(a.old)] != a.old:
            raise EditConflict(f"document changed under a recorded edit in {a.path}")
        buffers[a.path] = data[:a.start] + a.new + data[a.start + len(a.old):]


def undo_applied(buffers: dict[str, bytes], applied: list[AppliedEdit]) -> None:
    replay_applied(buffers, [a.inverse() for a in reversed(applied)])
