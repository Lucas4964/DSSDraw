"""Line-by-line replay of DSS scripts: a faithful clone of OpenDSS ``DoRedirect``.

Why not just send ``Compile master.dss``?  Because the engine keeps no record of
which file/line created or edited each object.  Replaying statement by
statement gives us provenance and per-line diagnostics while the engine still
interprets every statement itself.

Behaviour cloned from ``ExecHelper.DoRedirect`` / ``ExecCommands.ProcessCommand``
(reference tree 7.7, verified against DLL 11 by tests/compat):

* the first token is parsed with the engine's own parser; a Compile/Redirect
  command is resolved with the official abbreviation rule;
* the file name is expanded against the *current* directory; if opening fails
  and the expanded name has no '.', '.dss' is appended and retried;
* while a file runs, the current directory is the file's folder; Compile also
  sets the DataPath and does not change back; Redirect restores the previous
  directory;
* empty lines are skipped; ``/*`` only at column 1 starts a block comment,
  and every line up to and including the one containing ``*/`` is skipped;
* errors that set SolutionAbort/Redirect_Abort abort the rest of the script
  (emulated from the error number, see curated/commands.toml).

This module runs inside an engine worker (it needs the DLL).
"""

from __future__ import annotations

import hashlib
import os
import re
import time

from ..schema import curated
from .commands import CommandCatalog
from .ddll import DirectDLL, from_ansi
from .protocol import Action, Profile, ReplayReport, SourceFileInfo, StatementRecord
from .textfile import engine_lines
from ..dsl.lexer import tokenize
from ..dsl.params import edit_params, map_params

# Errors reported through DoErrorMsg ("Error N Reported From OpenDSS Intrinsic
# Function: ...") abort the rest of a native Compile/Redirect in engine 11.x
# (measured; e.g. 303 bad numeric value, 906 second circuit, 303 BusCoords file
# not found).  DoSimpleMsg errors (unknown command/property, duplicates) do not.
_DO_ERROR_MSG = re.compile(r"^Error \d+ Reported From OpenDSS Intrinsic Function")

_SKIP_BY_PROFILE = {
    Profile.FAITHFUL: frozenset(),
    Profile.MODEL: frozenset({"solve", "report", "ui"}),
}


def path_key(path: str) -> str:
    """Canonical key of a file path: absolute, 8.3 short names expanded, case-folded.

    The same file can be reached as C:\\Users\\LUCASM~1\\... or C:\\Users\\Lucas Maximus\\...;
    overlays (unsaved documents) must match it either way."""
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


class _Abort(Exception):
    pass


class Replayer:
    def __init__(self, dll: DirectDLL, catalog: CommandCatalog, watchdog=None, config=None,
                 guard: dict | None = None):
        self.dll = dll
        self.guard = guard or {}
        self._numeric_names = {n for info in self.guard.values()
                               for n, num in zip(info["props"], info["numeric"]) if num}
        self._active = ""
        self._overlay: dict[str, bytes] = {}
        self.catalog = catalog
        self.watchdog = watchdog
        self.short_limit = getattr(config, "statement_timeout", 30.0)
        self.long_limit = getattr(config, "long_timeout", 0.0)
        self.categories = curated.command_categories()
        self.abort_codes = curated.abort_error_codes()

    # ------------------------------------------------------------- parsing
    def first_tokens(self, line: bytes) -> tuple[str, str, str, str]:
        """(name1, value1, name2, value2) of a line.

        Our tokenizer is parity-tested against the engine's parser; the engine
        parser is still used when the line may hold an @variable (substituted
        by the engine only)."""
        if b"@" not in line:
            # Fast path: a plain first word followed by blank, ',' or end of line is
            # the command (name ''); anything else uses the full tokenizer.
            m = _FIRST_WORD.match(line)
            if m is not None:
                end = m.end(1)
                nxt = line[end:end + 1]
                # "kw = 5": an '=' after blanks still names the parameter (engine parser)
                after = line[end:].lstrip(b" \t")[:1]
                if nxt in (b"", b" ", b"\t", b",") and after != b"=":
                    word = m.group(1).decode("cp1252", "replace")
                    cmd = self.catalog.resolve(word)
                    if cmd is None or cmd.lower() not in ("compile", "redirect"):
                        return "", word, "", ""
            toks = tokenize(line, limit=2)
            t1 = toks[0] if toks else None
            t2 = toks[1] if len(toks) > 1 else None
            return (t1.name if t1 else "", t1.value if t1 else "",
                    t2.name if t2 else "", t2.value if t2 else "")
        d = self.dll
        d.S("Parser", 1, line)          # CmdString := line
        n1 = d.S("Parser", 2)           # NextParam -> name before '='
        v1 = d.S("Parser", 3)           # StrValue
        n2 = d.S("Parser", 2)
        v2 = d.S("Parser", 3)
        return n1, v1, n2, v2

    def active_object(self) -> str:
        """The object a following ``More``/``~`` would edit: the active element
        of the active class.

        ``ActiveDSSObject`` alone is not it: e.g. ``New Line.x linecode=lc``
        leaves ``LineCode.lc`` as ActiveDSSObject while the Line class (and the
        active circuit element) still point at ``Line.x``.  Returns
        ``"Class.?"`` when the engine does not expose it.
        """
        d = self.dll
        cls = d.S("ActiveClass", 2)
        if not cls:
            return ""
        low = cls.lower() + "."
        obj = d.S("DSSElement", 0)
        if obj.lower().startswith(low):
            return obj
        ce = d.S("CktElement", 0)
        if ce.lower().startswith(low):
            return ce
        return cls + ".?"

    # --------------------------------------------------------------- run
    def run(self, master: str, profile: Profile = Profile.FAITHFUL, *, is_compile: bool = True,
            overlay: dict[str, bytes] | None = None) -> ReplayReport:
        """Replay ``master``.

        ``overlay`` maps file paths to in-memory contents that replace the
        files on disk (an edited, unsaved document).  Paths are compared after
        ``os.path.normcase(os.path.abspath(...))``; directory semantics are
        unchanged, so relative references resolve exactly as on disk.
        """
        t0 = time.perf_counter()
        report = ReplayReport(master=os.path.abspath(master), profile=profile)
        self._skip = _SKIP_BY_PROFILE[profile]
        self._overlay = {path_key(k): v for k, v in (overlay or {}).items()}
        try:
            self._include(report, master, is_compile, parent=-1, parent_line=0, depth=0)
        except _Abort:
            pass
        if profile == Profile.MODEL and self.dll.I("DSS", 0) > 0:
            # The model profile skips solutions, which is where the engine
            # normally (re)builds its bus list.  MakeBusList keeps kV bases and
            # coordinates of existing buses (TDSSCircuit.RestoreBusInfo).
            self.dll.command("MakeBusList")
        report.elapsed = time.perf_counter() - t0
        report.final_cwd = os.getcwd()
        return report

    def _read(self, path: str) -> bytes:
        data = self._overlay.get(path_key(path)) if self._overlay else None
        if data is not None:
            return data
        with open(path, "rb") as f:
            return f.read()

    def _open(self, name: str) -> tuple[str, bytes] | None:
        path = os.path.abspath(name)           # ExpandFileName
        try:
            return path, self._read(path)
        except OSError:
            if "." not in path:
                try:
                    return path + ".dss", self._read(path + ".dss")
                except OSError:
                    return None
            return None

    def _include(self, report: ReplayReport, name: str, is_compile: bool, parent: int,
                 parent_line: int, depth: int) -> int:
        opened = self._open(name)
        if opened is None:
            return -1
        path, data = opened
        idx = len(report.files)
        report.files.append(SourceFileInfo(
            idx, path, hashlib.sha256(data).hexdigest(), len(data), parent, parent_line, is_compile))
        save_dir = os.getcwd()
        cur_dir = os.path.dirname(path)
        try:
            os.chdir(cur_dir)
        except OSError:
            pass
        if is_compile:
            self.dll.S("DSS", 3, cur_dir)      # SetDataPath
        try:
            self._run_lines(report, idx, data, depth)
        finally:
            if is_compile:
                self.dll.S("DSS", 3, cur_dir)
                self._set_var("@lastcompilefile", path)
            else:
                try:
                    os.chdir(save_dir)
                except OSError:
                    pass
                self._set_var("@lastredirectfile", path)
            self._set_var("@lastfile", path)
        return idx

    def _set_var(self, name: str, value: str) -> None:
        if '"' not in value:
            self.dll.command(f'var {name}="{value}"')

    def _run_lines(self, report: ReplayReport, file_idx: int, data: bytes, depth: int) -> None:
        in_block = False
        for pl in engine_lines(data):
            line = pl.content
            if not line:
                continue
            if not in_block and line[:2] == b"/*":
                in_block = True
            if not in_block:
                self._statement(report, file_idx, pl.number, line, depth)
            if in_block and b"*/" in line:
                in_block = False

    def _statement(self, report: ReplayReport, file_idx: int, line_no: int, line: bytes, depth: int) -> None:
        n1, v1, n2, v2 = self.first_tokens(line)
        if not v1:
            return                                   # blank / comment-only line
        cmd = self.catalog.resolve(v1) if not n1 else None
        command = cmd or ""
        category = self.categories.get(command.lower(), "model") if cmd else "model"

        if category == "include":
            is_compile = command.lower() == "compile"
            if not v2:
                report.statements.append(StatementRecord(file_idx, line_no, command, Action.INCLUDE_EMPTY))
                return
            rec = StatementRecord(file_idx, line_no, command, Action.INCLUDE)
            report.statements.append(rec)
            child = self._include(report, v2, is_compile, file_idx, line_no, depth + 1)
            if child < 0:
                rec.action = Action.INCLUDE_MISSING
                target = os.path.abspath(v2)
                rec.error = 242 if "." not in target else 243
                rec.message = f'Redirect File: "{target}" Not Found.'
                report.aborted = True
                report.abort_reason = rec.message
                raise _Abort()
            rec.include = child
            return

        if category == "external":
            report.statements.append(StatementRecord(file_idx, line_no, command, Action.SKIP_EXTERNAL))
            return
        if category in self._skip:
            report.statements.append(StatementRecord(file_idx, line_no, command, Action.SKIP_PROFILE))
            return

        bad = self._invalid_array(command, line) if self.guard else None
        if bad is not None:
            cut, prop, value = bad
            rec = StatementRecord(file_idx, line_no, command, Action.INVALID_ARRAY, 0,
                                  f"non-numeric value in numeric array {prop}=[{value}]: OpenDSS aborts "
                                  f"the script here; the statement was applied up to that parameter")
            if cut.strip():
                res = self.dll.command(cut)
                rec.error = res.error_code
                rec.active = self.active_object()
            report.statements.append(rec)
            report.aborted = True
            report.abort_reason = rec.message
            raise _Abort()
        if self.watchdog is not None:
            slow = category in ("solve", "model_solved")
            self.watchdog.limit = self.long_limit if slow else self.short_limit
            self.watchdog.set_context(f"(file {report.files[file_idx].path}, line {line_no})")
        res = self.dll.command(line)
        rec = StatementRecord(file_idx, line_no, command, Action.EXEC, res.error_code,
                              res.error_text if res.error_code else "", self.active_object())
        report.statements.append(rec)
        self._active = rec.active
        if res.error_code and (res.error_code in self.abort_codes
                               or _DO_ERROR_MSG.match(res.error_text)):
            report.aborted = True
            report.abort_reason = f"error {res.error_code} at file {file_idx} line {line_no}"
            raise _Abort()


    # ------------------------------------------------------ array guard
    def _groups_safe(self, line: bytes) -> bool:
        """True if no bracket/quote group can be an invalid numeric array:
        each group is numeric, or is named by a property that cannot be (even
        abbreviated) a numeric-array property of any class."""
        if _UNCLOSED.search(line):
            return False
        named = set()
        for m in _NAMED_GROUP.finditer(line):
            named.add(m.start(2))
            if _numeric_list(m.group(2)[1:-1].decode("cp1252", "replace")):
                continue
            name = m.group(1).decode("cp1252", "replace").lower()
            if any(n.startswith(name) for n in self._numeric_names):
                return False
        for m in _GROUP_SPANS.finditer(line):
            if m.start() not in named and not _numeric_list(m.group(0)[1:-1].decode("cp1252", "replace")):
                return False
        return True

    def _invalid_array(self, command: str, line: bytes):
        """Find a non-numeric element in a numeric array/matrix parameter.

        Returns (line truncated before that parameter, property, value) or None.
        Mirrors how the engine maps parameters to properties: Edit restarts
        at property 1, positional values advance from the last named one,
        names resolve exactly or by first prefix, an empty value ends the edit.
        """
        # A numeric array/matrix value with several elements needs brackets or
        # quotes; lines without any, or whose groups are all numeric, cannot
        # hold an invalid array (tokenizing every line is costly).
        if not any(c in line for c in (b"[", b"(", b'"', b"'", b"{")):
            return None
        if self._groups_safe(line):
            return None
        toks = tokenize(line)
        if not toks:
            return None
        cmd = command.lower()
        params = edit_params(cmd, toks)
        if params is None or cmd == "batchedit":
            return None
        active_cls = self._active.split(".", 1)[0].lower() if "." in self._active else ""
        if cmd in ("new", "edit") and len(toks) >= 2:
            spec = toks[1].value
            cls = spec.split(".", 1)[0].lower() if "." in spec else active_cls
        elif cmd == "":
            objname, _prop = parse_obj_name(toks[0].name)
            cls = (objname.split(".", 1)[0].lower() if "." in objname else active_cls) if objname else active_cls
        else:
            cls = active_cls
        info = self.guard.get(cls)
        if info is None:
            return None
        names, numeric = info["props"], info["numeric"]
        for k, tok, ptr in map_params(params, names):
            if numeric[ptr - 1] and not _numeric_list(tok.value):
                start = tok.name_span[0] if tok.name_span else tok.value_span[0]
                return line[:start], names[ptr - 1], tok.value
        return None


# Contents of bracket/quote groups, and a quote char left open (then the slow path runs).
_GROUPS = re.compile(rb"\[([^\]]*)\]|\(([^)]*)\)|\{([^}]*)\}|\"([^\"]*)\"|'([^']*)'")
_FIRST_WORD = re.compile(rb"[ \t]*([^ \t,=!/\"'(\[{]+)")
_GROUP_SPANS = re.compile(rb"\[[^\]]*\]|\([^)]*\)|\{[^}]*\}|\"[^\"]*\"|'[^']*'")
_NAMED_GROUP = re.compile(rb"([^\s,=\[\](){}\"']+)\s*=\s*(\[[^\]]*\]|\([^)]*\)|\{[^}]*\}|\"[^\"]*\"|'[^']*')")
_UNCLOSED = re.compile(rb"\[[^\]]*$|\([^)]*$|\{[^}]*$|\"[^\"]*$")

_RE_DELPHI_NUM = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$|^\$[0-9A-Fa-f]+$")


def _numeric_list(value: str) -> bool:
    """True if every element of an array/matrix value is a number.

    Anything with RPN parentheses, @variables or file=... indirections is
    left to the engine (treated as valid)."""
    if any(c in value for c in "(@=\"'{"):
        return True
    items = [x for x in re.split(r"[\s,|]+", value.strip()) if x]
    return all(_RE_DELPHI_NUM.match(x) for x in items)


def parse_obj_name(fullname: str) -> tuple[str, str]:
    d1 = fullname.find(".")
    if d1 < 0:
        return "", fullname
    prop = fullname[d1 + 1:]
    d2 = prop.find(".")
    if d2 < 0:
        return fullname[:d1], prop
    return fullname[:d1 + 1 + d2], prop[d2 + 1:]


def native_compile(dll: DirectDLL, master: str) -> tuple[int, str]:
    """Compile with the engine itself (reference behaviour for equivalence tests)."""
    res = dll.command(b'compile "' + os.path.abspath(master).encode("mbcs") + b'"')
    return res.error_code, res.error_text or res.result


__all__ = ["Replayer", "native_compile", "from_ansi"]
