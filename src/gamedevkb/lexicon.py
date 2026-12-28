"""Lexicon: every language- and project-specific word list used by the router.

Nothing in the routing code hard-codes vocabulary. Synonyms, stop words, generic
(down-weighted) terms, intent cues and data-driven markers all come from a lexicon,
which is the built-in ``data/lexicon.default.yaml`` merged with an optional project file.
"""

from __future__ import annotations

import pathlib
from dataclasses import dataclass, field
from importlib import resources
from typing import Any

from .miniyaml import loads

__all__ = ["INTENT_KINDS", "Lexicon", "load_lexicon"]

INTENT_KINDS = ("table", "code_behavior", "quickstart", "modify", "test")


@dataclass(frozen=True)
class Lexicon:
    synonyms: tuple[tuple[str, ...], ...] = ()
    stop_words_en: frozenset[str] = frozenset()
    stop_bigrams_zh: frozenset[str] = frozenset()
    filler_chars_zh: frozenset[str] = frozenset()
    generic_terms: frozenset[str] = frozenset()
    intents: dict[str, tuple[str, ...]] = field(default_factory=dict)
    data_driven_cues: tuple[str, ...] = ()
    boilerplate_headings: frozenset[str] = frozenset()

    def has_intent(self, kind: str, text: str) -> bool:
        from .textutil import contains_term

        low = text.lower()
        return any(contains_term(low, cue) for cue in self.intents.get(kind, ()))


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value if v is not None and str(v).strip()]


def _merge(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in extra.items():
        if key == "replace_defaults":
            continue
        if key == "intents" and isinstance(value, dict):
            intents = dict(merged.get("intents") or {})
            for kind, cues in value.items():
                intents[kind] = _as_list(intents.get(kind)) + _as_list(cues)
            merged["intents"] = intents
        elif key == "filler_chars_zh":
            merged[key] = str(merged.get(key) or "") + str(value or "")
        elif isinstance(value, list):
            merged[key] = list(merged.get(key) or []) + value
        else:
            merged[key] = value
    return merged


def _build(data: dict[str, Any]) -> Lexicon:
    groups: list[tuple[str, ...]] = []
    for group in data.get("synonyms") or []:
        members = tuple(dict.fromkeys(m.strip().lower() for m in _as_list(group) if m.strip()))
        if len(members) >= 2:
            groups.append(members)
    intents = {
        kind: tuple(c.lower() for c in _as_list(cues))
        for kind, cues in (data.get("intents") or {}).items()
    }
    return Lexicon(
        synonyms=tuple(groups),
        stop_words_en=frozenset(w.lower() for w in _as_list(data.get("stop_words_en"))),
        stop_bigrams_zh=frozenset(_as_list(data.get("stop_bigrams_zh"))),
        filler_chars_zh=frozenset(str(data.get("filler_chars_zh") or "")),
        generic_terms=frozenset(w.lower() for w in _as_list(data.get("generic_terms"))),
        intents=intents,
        data_driven_cues=tuple(c.lower() for c in _as_list(data.get("data_driven_cues"))),
        boilerplate_headings=frozenset(h.lower() for h in _as_list(data.get("boilerplate_headings"))),
    )


def _default_data() -> dict[str, Any]:
    text = resources.files("gamedevkb").joinpath("data/lexicon.default.yaml").read_text(encoding="utf-8")
    data = loads(text)
    return data if isinstance(data, dict) else {}


def load_lexicon(project_file: pathlib.Path | None = None) -> Lexicon:
    """Load the default lexicon, merged with ``project_file`` when it exists."""
    data = _default_data()
    if project_file is not None and project_file.is_file():
        extra = loads(project_file.read_text(encoding="utf-8")) or {}
        if not isinstance(extra, dict):
            raise ValueError(f"{project_file}: lexicon must be a mapping")
        data = _merge({} if extra.get("replace_defaults") else data, extra)
    return _build(data)
