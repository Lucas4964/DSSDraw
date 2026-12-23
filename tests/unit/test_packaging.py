"""The files of the program that are not code go along with it, in the wheel and in the executable."""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import PurePosixPath

import pytest

from conftest import BETA

PACKAGE = BETA / "src" / "dssdraw"


def _wheel() -> list[str]:
    return tomllib.loads((BETA / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]["package-data"]["dssdraw"]


def _executable() -> list[str]:
    spec = (BETA / "packaging" / "dssdraw.spec").read_text(encoding="utf-8")
    return ast.literal_eval(re.search(r'collect_data_files\("dssdraw", includes=(\[.*?\])\)', spec, re.S)[1])


@pytest.mark.parametrize("patterns", [_wheel, _executable])
def test_no_file_stays_behind(patterns):
    files = [p.relative_to(PACKAGE).as_posix() for p in PACKAGE.rglob("*")
             if p.is_file() and p.suffix != ".py" and "__pycache__" not in p.parts]
    assert any(f.endswith(".svg") for f in files)
    assert [f for f in files if not any(PurePosixPath(f).match(x) for x in patterns())] == []
