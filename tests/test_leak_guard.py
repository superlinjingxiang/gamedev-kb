from __future__ import annotations

import importlib.util
import pathlib
import sys
from typing import Any

from gamedevkb.tables.xlsx import write_workbook

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_leak_guard() -> Any:
    spec = importlib.util.spec_from_file_location("leak_guard", ROOT / "tools" / "leak_guard.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["leak_guard"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_short_camelcase_and_xlsx_scanning(tmp_path: pathlib.Path) -> None:
    lg = _load_leak_guard()
    terms = lg.compile_terms(["ABC", "NebulaStudio"], ["SecretItemTable"])

    sample = tmp_path / "code.cs"
    sample.write_text(
        "class ABCRes {}\nvar a = abc_view;\nvar ok1 = fluid;\nvar ok2 = abcd;\n// secretitemtable lower\nvar t = SecretItemTable;\n",
        encoding="utf-8",
    )
    wb = tmp_path / "data.xlsx"
    write_workbook(wb, {"Data": [["Id", "Owner"], [1, "NebulaStudioInternal"]]})

    findings = lg.scan([sample, wb], tmp_path, terms)
    blocking = [(f.path, f.line, f.match) for f in findings if f.blocking]
    review = [(f.path, f.line, f.match) for f in findings if not f.blocking]

    assert ("code.cs", 1, "ABC") in blocking
    assert ("code.cs", 2, "abc") in blocking
    assert all(f[1] not in (3, 4) for f in blocking)
    assert any("data.xlsx!" in p and m.lower() == "nebulastudio" for p, _, m in blocking)
    assert review == [("code.cs", 6, "SecretItemTable")]

    # Built-in windows-user-path rule catches both backslash and forward-slash user paths.
    win_probe = tmp_path / "paths.txt"
    win_probe.write_text("p1 = " + "C:/" + "Users/sample_dev/game\n", encoding="utf-8")
    win_hits = [f.rule for f in lg.scan([win_probe], tmp_path, [])]
    assert "windows-user-path" in win_hits
