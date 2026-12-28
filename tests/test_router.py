from __future__ import annotations

from gamedevkb.evals import evaluate, load_cases
from gamedevkb.router import read_page, search
from gamedevkb.wiki import Snapshot

from .conftest import UNITY_EXAMPLE, UNREAL_EXAMPLE


def test_example_eval_suite_passes(unity_snapshot: Snapshot) -> None:
    report = evaluate(unity_snapshot, load_cases(UNITY_EXAMPLE / "kb" / "evals.json"))
    assert report["failures"] == []
    assert report["latency_ms"]["p95"] < 50


def test_unreal_eval_suite_passes() -> None:
    from gamedevkb.config import load_config
    from gamedevkb.wiki import build_snapshot

    snap = build_snapshot(load_config(UNREAL_EXAMPLE / "kb"))
    report = evaluate(snap, load_cases(UNREAL_EXAMPLE / "kb" / "evals.json"))
    assert report["failures"] == []


def test_cross_domain_flow_returns_both_sides(unity_snapshot: Snapshot) -> None:
    result = search(unity_snapshot, "技能释放到伤害结算的完整链路")
    assert result["routing_mode"] == "flow"
    assert result["flows"][0]["id"] == "cast-to-damage"
    domains = {r["domain"] for r in result["code_refs"]}
    assert {"client", "server"} <= domains
    assert len(result["top_sections"]) == 2


def test_low_confidence_hides_candidates(unity_snapshot: Snapshot) -> None:
    result = search(unity_snapshot, "公司年会抽奖名单")
    assert result["confidence"] == "low"
    assert result["code_refs"] == [] and result["top_sections"] == []
    assert "不要再查知识库" in result["next_action"]
    # Withheld low-confidence candidates must never count as page/file hits in evals.
    ev = evaluate(
        unity_snapshot,
        [{"id": "must-fail", "query": "公司年会抽奖名单", "expect": {"pages": ["client/quickstart.md", "tables/items.md"]}}],
    )
    assert ev["passed"] == 0


def test_path_anchor_and_symbol(unity_snapshot: Snapshot) -> None:
    by_path = search(unity_snapshot, path="Assets/Scripts/Net/NetSession.cs")
    assert by_path["routing_mode"] == "path"
    assert by_path["code_refs"][0]["match_type"] == "exact_file"
    by_symbol = search(unity_snapshot, symbol="InventoryService")
    assert by_symbol["code_refs"][0]["file"] == "Server/World/InventoryService.cs"


def test_data_driven_question_points_to_table_tool(unity_snapshot: Snapshot) -> None:
    result = search(unity_snapshot, "哪张表配置了暴击率")
    assert result["effective_domain"] == "tables"
    assert result["data_driven"] is True
    assert "kb_table_query" in result["next_action"]


def test_modify_intent_adds_read_only_notice(unity_snapshot: Snapshot) -> None:
    result = search(unity_snapshot, "帮我修改返回键关闭弹窗的规则")
    assert result["next_action"].startswith("提示：本工具只读")


def test_intent_word_boundaries_and_clean_rel_path(unity_snapshot: Snapshot) -> None:
    from gamedevkb.router import _ensure_domains
    from gamedevkb.textutil import clean_rel_path

    lex = unity_snapshot.config.lexicon
    assert not lex.has_intent("table", "how does battlefield fog work and how do we enumerate actors")
    assert not lex.has_intent("test", "what is the latest scene loader")
    assert not lex.has_intent("code_behavior", "enable debug overlay")
    assert lex.has_intent("table", "which enum or field controls rarity")
    assert clean_rel_path("./.github/workflows/ci.yml") == ".github/workflows/ci.yml"

    picked = [{"domain": "a", "id": 1}, {"domain": "a", "id": 2}, {"domain": "a", "id": 3}]
    ranked = [*picked, {"domain": "b", "id": 4}, {"domain": "c", "id": 5}]
    _ensure_domains(picked, ranked, ["a", "b", "c"], cap=3)
    assert {p["domain"] for p in picked} == {"a", "b", "c"}


def test_errors(unity_snapshot: Snapshot) -> None:
    assert search(unity_snapshot, "")["error"] == "empty_query"
    assert search(unity_snapshot, "x", domain="nope")["error"] == "unknown_domain"


def test_read_page_and_section(unity_snapshot: Snapshot) -> None:
    whole = read_page(unity_snapshot, "client/ui/ui-router.md")
    assert whole["title"].startswith("UI router") and "layers-and-opening-panels-层级与打开" in whole["anchors"]
    sec = read_page(unity_snapshot, "ui-router.md#closing-and-back-navigation-关闭与返回键")
    assert sec["page"] == "client/ui/ui-router.md"
    assert sec["content"].startswith("## Closing and back navigation")
    assert "Panel lifecycle" not in sec["content"]
    assert read_page(unity_snapshot, "client/ui/ui-router.md", "Panel lifecycle 面板生命周期")["anchor"]
    assert read_page(unity_snapshot, "client/missing.md")["error"] == "page_not_found"
    assert read_page(unity_snapshot, "client/ui/ui-router.md", "nope")["error"] == "section_not_found"
