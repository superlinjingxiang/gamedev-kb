from __future__ import annotations

from gamedevkb.lexicon import load_lexicon
from gamedevkb.textutil import Tokenizer, contains_term, github_slug


def tok() -> Tokenizer:
    return Tokenizer(load_lexicon())


def test_english_identifiers_are_split_and_kept_whole() -> None:
    terms = tok().terms("PlayerController.HandleAbilitySlot and HTTPServer_v2")
    assert {"player", "controller", "playercontroller", "handle", "ability", "slot"} <= terms
    assert {"http", "server"} <= terms
    assert "and" not in terms


def test_chinese_bigrams_and_filler_breaks() -> None:
    feats = tok().features("背包的物品同步")
    assert {"背包", "物品", "品同", "同步"} <= feats.terms
    assert "包的" not in feats.terms and "的物" not in feats.terms
    assert {"背包", "物品同步"} <= feats.chunks


def test_stop_bigrams_are_dropped() -> None:
    assert "怎么" not in tok().terms("怎么打开背包")


def test_query_synonym_expansion_tracks_groups() -> None:
    q = tok().query("界面怎么关闭")
    assert "panel" in q.expanded and "close" in q.expanded
    assert "panel" not in q.original
    assert any("界面" in member for member, _ in q.groups)


def test_contains_term_uses_word_boundaries_for_ascii() -> None:
    assert contains_term("open the ui panel", "ui")
    assert not contains_term("build guide", "ui")
    assert contains_term("打开界面", "界面")


def test_generic_terms_are_down_weighted() -> None:
    t = tok()
    assert t.generic_weight("系统") < 1.0
    assert t.generic_weight("背包") == 1.0


def test_github_slug() -> None:
    assert github_slug("Closing and back navigation 关闭与返回键") == "closing-and-back-navigation-关闭与返回键"
    assert github_slug("`Foo.Bar()` & [link](x)") == "foobar--link"
