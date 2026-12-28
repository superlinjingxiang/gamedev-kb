from __future__ import annotations

import json
import pathlib

import pytest

from gamedevkb.cli import main

from .conftest import UNITY_EXAMPLE, UNREAL_EXAMPLE


def test_route_read_verify_eval(capsys: pytest.CaptureFixture[str]) -> None:
    kb = str(UNITY_EXAMPLE / "kb")
    assert main(["--kb", kb, "route", "断线重连", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["confidence"] in ("high", "medium")
    assert main(["route", "--kb", kb, "boot", "order"]) == 0
    assert "confidence:" in capsys.readouterr().out
    assert main(["--kb", kb, "read", "client/quickstart.md", "--section", "where-to-start-从哪开始"]) == 0
    assert "Where to start" in capsys.readouterr().out
    assert main(["--kb", kb, "verify"]) == 0
    assert main(["--kb", kb, "eval", str(UNITY_EXAMPLE / "kb" / "evals.json"), "--min-pass-rate", "1.0"]) == 0


def test_tables_build_and_query(unity_copy: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    kb = str(unity_copy / "kb")
    assert main(["--kb", kb, "tables", "build"]) == 0
    capsys.readouterr()
    assert main(["--kb", kb, "tables", "query", "--find-id", "1003"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["defined_in"][0]["table_id"] == "AbilityDef"
    assert (unity_copy / "kb" / "tables" / "combat.md").is_file()


def test_scan_and_init(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    routes = tmp_path / "routes.yaml"
    assert main(["scan", str(UNREAL_EXAMPLE), "--emit-routes", str(routes), "--scope"]) == 0
    assert "game-" not in routes.read_text(encoding="utf-8")
    assert "client-ability-kit" in routes.read_text(encoding="utf-8")
    capsys.readouterr()

    project = tmp_path / "proj"
    for part in ("Assets/Scripts", "ProjectSettings"):
        (project / part).mkdir(parents=True)
    (project / "Assets/Scripts/Game.asmdef").write_text('{"name": "Game.Runtime"}', encoding="utf-8")
    assert main(["init", str(project / "kb"), "--language", "zh"]) == 0
    kb = project / "kb"
    assert "client-game-runtime" in (kb / "routing-map.yaml").read_text(encoding="utf-8")
    assert main(["--kb", str(kb), "index"]) == 0
    assert main(["--kb", str(kb), "verify"]) == 0
    assert main(["init", str(kb)]) == 2  # refuses to overwrite


def test_agent_rules(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["agent-rules", "--language", "zh"]) == 0
    assert "kb_search" in capsys.readouterr().out
    kb = str(UNITY_EXAMPLE / "kb")
    assert main(["--kb", kb, "index", "--domain", "no-such-domain"]) == 2
    assert main(["--kb", kb, "index", "--claims-dir", "x"]) == 2
