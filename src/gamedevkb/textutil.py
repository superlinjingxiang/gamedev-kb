"""Tokenization for mixed Chinese/English game-dev text.

Two complementary term types share one namespace:

* English terms: identifiers split on camelCase / snake_case / digits, lower-cased, plus
  the full identifier itself (``PlayerController`` -> ``player``, ``controller``,
  ``playercontroller``).
* Chinese terms: character bigrams inside CJK runs, with filler characters acting as
  word breaks. Bigrams survive the lack of word segmentation in SQLite FTS-style search.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

from .lexicon import Lexicon

__all__ = ["Features", "QueryTerms", "Tokenizer", "clean_rel_path", "contains_term", "github_slug", "is_ascii_word"]

CJK_RUN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
IDENT_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]*|\d+")
CAMEL_PART_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
MD_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")


def is_ascii_word(text: str) -> bool:
    return all(ord(c) < 128 for c in text)


def clean_rel_path(path: str) -> str:
    """Normalize a repository-relative path: forward slashes, no leading ``./`` or ``/``.

    Unlike ``str.lstrip("./")`` this keeps dot-folders such as ``.github/`` intact.
    """
    path = path.strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path.lstrip("/")


def github_slug(heading: str) -> str:
    """GitHub-compatible heading anchor (without duplicate suffix handling)."""
    text = MD_LINK_RE.sub(r"\1", heading)
    text = re.sub(r"[`*~]", "", text).strip().lower()
    out: list[str] = []
    for ch in text:
        if ch == " ":
            out.append("-")
        elif ch in "-_" or (ch.isascii() and ch.isalnum()) or (not ch.isascii() and unicodedata.category(ch)[0] in ("L", "M", "N")):
            out.append(ch)
    return "".join(out)


@dataclass(frozen=True)
class Features:
    """Bag of terms extracted from a text."""

    counts: Counter[str]
    chunks: frozenset[str]

    @property
    def terms(self) -> frozenset[str]:
        return frozenset(self.counts)


@dataclass(frozen=True)
class QueryTerms:
    """Query terms with synonym bookkeeping for coverage computation."""

    original: frozenset[str]
    expanded: frozenset[str]
    chunks: frozenset[str]
    # (terms of the member found in the query, terms of the whole synonym group)
    groups: tuple[tuple[frozenset[str], frozenset[str]], ...]
    phrases: tuple[str, ...]


class Tokenizer:
    def __init__(self, lexicon: Lexicon) -> None:
        self.lexicon = lexicon
        self._cache: dict[str, Features] = {}

    # -- basic extraction ------------------------------------------------------
    def _english(self, text: str, out: Counter[str]) -> None:
        stop = self.lexicon.stop_words_en
        for ident in IDENT_RE.findall(text):
            low = ident.lower()
            parts = [p.lower() for p in CAMEL_PART_RE.findall(ident.replace("_", " "))]
            for part in parts:
                if len(part) >= 2 and part not in stop:
                    out[part] += 1
            if len(parts) > 1 and len(low) >= 3 and low not in stop:
                out[low.replace("_", "")] += 1

    def _chinese(self, text: str, out: Counter[str], chunks: set[str]) -> None:
        filler = self.lexicon.filler_chars_zh
        stop = self.lexicon.stop_bigrams_zh
        for run in CJK_RUN_RE.findall(text):
            start = 0
            for idx in range(len(run) + 1):
                if idx == len(run) or run[idx] in filler:
                    piece = run[start:idx]
                    if len(piece) >= 2:
                        chunks.add(piece)
                        for j in range(len(piece) - 1):
                            bigram = piece[j : j + 2]
                            if bigram not in stop:
                                out[bigram] += 1
                    start = idx + 1

    def features(self, text: str) -> Features:
        cached = self._cache.get(text)
        if cached is not None:
            return cached
        counts: Counter[str] = Counter()
        chunks: set[str] = set()
        if text:
            self._english(text, counts)
            self._chinese(text, counts, chunks)
        feats = Features(counts=counts, chunks=frozenset(chunks))
        if len(self._cache) < 50_000:
            self._cache[text] = feats
        return feats

    def terms(self, text: str) -> frozenset[str]:
        return self.features(text).terms

    def generic_weight(self, term: str) -> float:
        """Weight multiplier for a term (generic words are down-weighted)."""
        return 0.35 if term in self._generic_terms() else 1.0

    def _generic_terms(self) -> frozenset[str]:
        cached = getattr(self, "_generic_cache", None)
        if cached is None:
            bag: set[str] = set()
            for word in self.lexicon.generic_terms:
                bag |= self.terms(word)
                bag.add(word)
            cached = frozenset(bag)
            self._generic_cache = cached
        return cached

    # -- queries ------------------------------------------------------------------
    def query(self, text: str) -> QueryTerms:
        """Tokenize a query and expand it with lexicon synonym groups."""
        low = text.lower()
        original = self.terms(text)
        expanded: set[str] = set(original)
        groups: list[tuple[frozenset[str], frozenset[str]]] = []
        phrases: list[str] = []
        for group in self.lexicon.synonyms:
            hit = next((m for m in group if contains_term(low, m)), None)
            if hit is None:
                continue
            group_terms: set[str] = set()
            for member in group:
                group_terms |= self.terms(member)
                phrases.append(member)
            expanded |= group_terms
            groups.append((self.terms(hit), frozenset(group_terms)))
        return QueryTerms(
            original=original,
            expanded=frozenset(expanded),
            chunks=self.features(text).chunks,
            groups=tuple(groups),
            phrases=tuple(dict.fromkeys(phrases)),
        )


def contains_term(haystack_lower: str, needle_lower: str) -> bool:
    """Substring match for CJK needles; word-boundary match for ASCII needles."""
    if not needle_lower:
        return False
    if not is_ascii_word(needle_lower):
        return needle_lower in haystack_lower
    start = 0
    while True:
        idx = haystack_lower.find(needle_lower, start)
        if idx < 0:
            return False
        before = haystack_lower[idx - 1] if idx > 0 else " "
        end = idx + len(needle_lower)
        after = haystack_lower[end] if end < len(haystack_lower) else " "
        if not (before.isascii() and before.isalnum()) and not (after.isascii() and after.isalnum()):
            return True
        start = idx + 1
