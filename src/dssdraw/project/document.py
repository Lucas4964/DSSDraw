"""Document: the canonical persistent model = the project's .dss files.

A Document is the set of source files reached from the master (through
Compile/Redirect, in execution order) plus the last replay report of the
engine.  Files are held losslessly (:class:`~dssdraw.dsl.cst.SourceFile`);
writing an untouched document reproduces every byte.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..dsl.cst import SourceFile
from ..dsl.lexer import Token
from ..engine.protocol import ReplayReport, StatementRecord


class StaleDocument(RuntimeError):
    """A source file changed on disk between the replay and reading it."""


@dataclass
class Document:
    report: ReplayReport
    files: list[SourceFile]

    @classmethod
    def from_report(cls, report: ReplayReport, overlay: dict[str, bytes] | None = None) -> "Document":
        """Build from a replay report; ``overlay`` holds unsaved file contents."""
        import os

        from ..engine.replay import path_key

        ov = {path_key(k): v for k, v in (overlay or {}).items()}
        files = []
        for info in report.files:
            data = ov.get(path_key(info.path))
            sf = SourceFile.from_bytes(info.path, data) if data is not None else SourceFile.read(info.path)
            if sf.sha256 != info.sha256:
                raise StaleDocument(f"{info.path} changed on disk during loading")
            files.append(sf)
        return cls(report, files)

    # ---------------------------------------------------------------- access
    @property
    def master(self) -> SourceFile:
        return self.files[0]

    @property
    def statements(self) -> list[StatementRecord]:
        return self.report.statements

    def source(self, stmt: StatementRecord) -> SourceFile:
        return self.files[stmt.file]

    def line_bytes(self, stmt: StatementRecord) -> bytes:
        return self.files[stmt.file].line_bytes(stmt.line)

    def tokens(self, stmt: StatementRecord) -> list[Token]:
        return self.files[stmt.file].tokens(stmt.line)

    def head_tokens(self, stmt: StatementRecord, k: int = 2) -> list[Token]:
        return self.files[stmt.file].head_tokens(stmt.line, k)

    def location(self, stmt: StatementRecord) -> str:
        return f"{Path(self.files[stmt.file].path).name}:{stmt.line}"

    def children(self, file_index: int) -> list[int]:
        return [f.index for f in self.report.files if f.parent == file_index]

    # ----------------------------------------------------------------- save
    def file_bytes(self) -> dict[Path, bytes]:
        return {sf.path: sf.to_bytes() for sf in self.files}
