from __future__ import annotations

import pytest

from gamedevkb.miniyaml import YamlError, loads_mini


def test_nested_mappings_and_sequences() -> None:
    text = """
name: demo   # comment
count: 3
ratio: 0.5
enabled: true
nothing: ~
domains:
  client:
    root: client
    hints: [client, "客户端", 'it''s']
routes:
  - id: a
    pages:
      - x.md
      - y.md
  - id: b
    aliases: []
"""
    data = loads_mini(text)
    assert data["name"] == "demo"
    assert data["count"] == 3 and data["ratio"] == 0.5 and data["enabled"] is True
    assert data["nothing"] is None
    assert data["domains"]["client"]["hints"] == ["client", "客户端", "it's"]
    assert data["routes"][0] == {"id": "a", "pages": ["x.md", "y.md"]}
    assert data["routes"][1] == {"id": "b", "aliases": []}


def test_sequence_at_same_indent_as_key() -> None:
    data = loads_mini("items:\n- a\n- b\nnext: 1\n")
    assert data == {"items": ["a", "b"], "next": 1}


def test_multiline_flow_and_flow_mapping() -> None:
    data = loads_mini("words: [\n  a, b,\n  c\n]\nheader: {name_row: 2, data_start_row: 5}\n")
    assert data["words"] == ["a", "b", "c"]
    assert data["header"] == {"name_row": 2, "data_start_row": 5}


def test_block_scalars() -> None:
    data = loads_mini("lit: |\n  line one\n  line two\nfold: >-\n  a\n  b\n")
    assert data["lit"] == "line one\nline two\n"
    assert data["fold"] == "a b"


def test_quotes_colons_and_hashes() -> None:
    data = loads_mini('url: "https://x.example/a#b"\ntext: \'a: b\'\nplain: value # trailing\n')
    assert data == {"url": "https://x.example/a#b", "text": "a: b", "plain": "value"}


def test_front_matter_style_document() -> None:
    data = loads_mini("---\ntitle: T\ngenerated: { by: \"tool\", at: 2026-01-01 }\n---\n")
    assert data["title"] == "T"
    assert data["generated"]["by"] == "tool"


def test_bad_indentation_raises() -> None:
    with pytest.raises(YamlError):
        loads_mini("a: 1\n   b: 2\n")


def test_yaml11_boolean_words_stay_strings() -> None:
    from gamedevkb.miniyaml import loads

    data = loads("words: [on, off, yes, no, true, false]\n")
    assert data["words"] == ["on", "off", "yes", "no", True, False]
