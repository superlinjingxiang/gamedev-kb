"""Query routing: question / path / symbol -> wiki sections + exact source line ranges.

The search pipeline is deliberately simple and fully explainable:

1. **Routes** - score ``routing-map.yaml`` entries with aliases (business shorthand),
   search terms, descriptions and source path prefixes.
2. **Domain resolution** - in ``auto`` mode pick one domain (path anchor, explicit hint,
   table intent, dominant route) or keep all domains when a cross-domain flow matches.
3. **Code refs** - rank code-index claims and files (exact path, symbol, query terms).
4. **Sections** - BM25-style ranking of wiki H2 sections, boosted by routes and code refs.
5. **Decision** - ``confidence`` (high / medium / low) plus a ``next_action`` an agent can
   follow verbatim; low confidence explicitly tells the agent to stop retrying the KB.
"""

from __future__ import annotations

import difflib
import pathlib
import re
import time
from typing import Any

from .textutil import QueryTerms, clean_rel_path, contains_term, github_slug
from .wiki import Claim, Section, Snapshot

__all__ = ["read_page", "search"]

BM25_K1 = 1.2
BM25_B = 0.75
HIGH_COVERAGE = 0.6
MEDIUM_COVERAGE = 0.4

MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "empty": "Nothing to search: pass a question, a source path or a symbol.",
        "low": "No trustworthy match in the knowledge base. Do not query it again for this question; search the source code{tables} instead.",
        "low_path": "The knowledge base does not cover '{path}'. Do not query it again; inspect that path in the repository directly.",
        "tables_hint": " (table data: kb_table_query)",
        "data_driven": "The answer lives in data, not code: use kb_table_query for rows, ids, fields and enums, or open the config / asset locations the section names.",
        "high_flow": "Strong match on both sides of a cross-domain flow. Read top_sections, then open each code_refs range to confirm.",
        "high": "Strong match. Read top_sections, then open the code_refs ranges to confirm; a repository-wide search should not be necessary.",
        "medium": "Partial match. Use top_sections as a lead, optionally kb_read one more candidate section, and confirm in the source.",
        "read_only": "Note: this tool is read-only and changes nothing; use the references to find the code you want to edit. ",
    },
    "zh": {
        "empty": "没有可检索的内容：请传入问题、源码路径或符号。",
        "low": "知识库里没有可信的匹配。这个问题不要再查知识库了，请直接搜索源码{tables}。",
        "low_path": "知识库没有覆盖路径 '{path}'。不要再查知识库，请直接在仓库里查看该路径。",
        "tables_hint": "（配置表数据可用 kb_table_query）",
        "data_driven": "答案在数据里而不在代码里：具体的行、ID、字段、枚举请用 kb_table_query；也可以打开正文提到的配置或资产位置。",
        "high_flow": "跨域流程两侧都匹配良好：先看 top_sections，再逐个打开 code_refs 的行范围确认。",
        "high": "匹配良好：先看 top_sections，再打开 code_refs 的行范围确认，一般不需要再全仓搜索。",
        "medium": "部分匹配：把 top_sections 当线索，必要时用 kb_read 再看一个候选章节，然后到源码中确认。",
        "read_only": "提示：本工具只读，不会修改任何内容；请用下面的引用找到要改的代码。",
    },
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _msg(snap: Snapshot, key: str, **kwargs: str) -> str:
    table = MESSAGES.get(snap.config.language, MESSAGES["en"])
    return table[key].format(**kwargs)


def normalize_path(snap: Snapshot, raw: str) -> str:
    path = raw.strip().strip("\"'`").replace("\\", "/")
    if not path:
        return ""
    candidate = pathlib.Path(path)
    if candidate.is_absolute():
        roots = [d.source_root for d in snap.config.domains.values() if d.source_root] + [snap.config.source_root]
        for root in roots:
            if root is None:
                continue
            try:
                return candidate.resolve().relative_to(root).as_posix()
            except ValueError:
                continue
    while path.startswith("./"):
        path = path[2:]
    return path.lstrip("/")


def _term_weight(snap: Snapshot, term: str, kind: str) -> float:
    """IDF x generic weight. Terms unknown to the corpus (often bigrams that straddle two
    words) still count, but only a quarter, so they cannot sink coverage on their own."""
    if kind == "section":
        df, idf = snap.section_df.get(term, 0), snap.idf_section(term)
    else:
        df, idf = snap.claim_df.get(term, 0), snap.idf_claim(term)
    if df == 0:
        idf *= 0.25
    return idf * snap.tokenizer.generic_weight(term)


def _coverage(snap: Snapshot, q: QueryTerms, doc_terms: set[str] | frozenset[str], kind: str) -> float:
    total = sum(_term_weight(snap, t, kind) for t in q.original)
    if total <= 0:
        return 0.0
    matched = set(q.original & doc_terms)
    for member_terms, group_terms in q.groups:
        if doc_terms & group_terms:
            matched |= member_terms & q.original
    return min(1.0, sum(_term_weight(snap, t, kind) for t in matched) / total)


def _alias_match(query_low: str, query_terms: frozenset[str], alias: str, snap: Snapshot) -> float:
    """1.0 for an exact alias hit; for longer Chinese aliases the share of alias bigrams
    present in the query (so "技能释放到结算" still matches "技能释放到伤害结算")."""
    if contains_term(query_low, alias):
        return 1.0
    if len(alias) < 4 or alias.isascii():
        return 0.0
    alias_terms = snap.tokenizer.terms(alias)
    if not alias_terms:
        return 0.0
    return len(alias_terms & query_terms) / len(alias_terms)


def _hint_domains(snap: Snapshot, query_low: str) -> set[str]:
    return {
        dom.name
        for dom in snap.config.domains.values()
        if any(contains_term(query_low, hint) for hint in dom.hints)
    }


def _tables_domain(snap: Snapshot) -> str | None:
    return next((d.name for d in snap.config.domains.values() if d.kind == "tables"), None)


def _table_intent(snap: Snapshot, query_low: str) -> bool:
    if snap.config.lexicon.has_intent("table", query_low):
        return True
    return any(len(name) >= 4 and contains_term(query_low, name) for name in snap.table_names)


def _excerpt(text: str, terms: frozenset[str], snap: Snapshot, limit: int = 240) -> str:
    best, best_hits = "", -1
    for raw in re.split(r"\n+", text):
        line = raw.strip().lstrip("#>*- ").strip()
        if not line:
            continue
        hits = len(snap.tokenizer.terms(line) & terms)
        if hits > best_hits:
            best, best_hits = line, hits
    return best if len(best) <= limit else best[: limit - 3].rstrip() + "..."


def _link(snap: Snapshot, domain: str, file: str, lines: str | None) -> str:
    template = snap.config.link_template
    if not template:
        return ""
    index = snap.indexes.get(domain)
    start, end = "", ""
    if lines:
        match = re.match(r"L(\d+)-L?(\d+)", lines)
        if match:
            start, end = match.group(1), match.group(2)
    url = (
        template.replace("{path}", file)
        .replace("{commit}", index.source_commit if index and index.source_commit else "HEAD")
        .replace("{start}", start)
        .replace("{end}", end)
    )
    if not start:
        url = re.sub(r"#L?-?L?$", "", url)
    return url


# ---------------------------------------------------------------------------
# 1. routes and flows
# ---------------------------------------------------------------------------


def _score_routes(snap: Snapshot, q: QueryTerms, query_low: str, path: str, hints: set[str]) -> list[dict[str, Any]]:
    gw = snap.tokenizer.generic_weight
    generic = snap.config.lexicon.generic_terms
    scored: list[dict[str, Any]] = []
    for route in snap.routes:
        score = 0.0
        reasons: list[str] = []
        anchored = False
        for alias in route.aliases:
            frac = _alias_match(query_low, q.original, alias, snap)
            if frac >= 1.0:
                if alias in generic:
                    score += 1.5
                else:
                    score += 6.0 + min(len(alias), 8) * 0.5
                    anchored = True
                reasons.append(f"alias:{alias}")
            elif frac >= 0.66 and alias not in generic:
                score += (6.0 + min(len(alias), 8) * 0.5) * frac * 0.6
                reasons.append(f"alias~{alias}")
        for term in q.expanded & route.term_set:
            score += (3.0 if term in q.original else 1.5) * gw(term)
            reasons.append(f"term:{term}")
        desc = sum(snap.idf_section(t) * gw(t) for t in q.expanded & route.desc_terms)
        score += min(6.0, 0.4 * desc)
        if path:
            for prefix in route.code_prefixes:
                if prefix and path.startswith(prefix):
                    score += 25.0 + len(prefix) / 20.0
                    reasons.append(f"code_prefix:{prefix}")
                    anchored = True
        if score > 0 and route.domain in hints:
            score += 3.0
        if score >= 3.0:
            scored.append({"route": route, "score": round(score, 2), "reasons": reasons, "anchored": anchored})
    scored.sort(key=lambda r: (-r["score"], r["route"].id))
    return scored


def _score_flows(snap: Snapshot, q: QueryTerms, query_low: str, routes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    route_scores = {r["route"].id: r["score"] for r in routes}
    out: list[dict[str, Any]] = []
    for flow in snap.flows:
        alias_hits = [a for a in flow.aliases if _alias_match(query_low, q.original, a, snap) >= 0.75]
        step_scores = [max((route_scores.get(rid, 0.0) for rid in step.routes), default=0.0) for step in flow.steps]
        strong_domains = {step.domain for step, s in zip(flow.steps, step_scores, strict=True) if s >= 6.0}
        if not alias_hits and len(strong_domains) < 2:
            continue
        score = sum(8.0 + min(len(a), 8) * 0.5 for a in alias_hits) + 0.3 * sum(step_scores)
        out.append(
            {
                "id": flow.id,
                "description": flow.description,
                "score": round(score, 2),
                "matched_by": "alias" if alias_hits else "routes",
                "domains": sorted({s.domain for s in flow.steps}),
                "steps": [
                    {"domain": s.domain, "routes": list(s.routes), "pages": list(s.pages), "note": s.note}
                    for s in flow.steps
                ],
            }
        )
    out.sort(key=lambda f: -f["score"])
    return out


def _path_domains(snap: Snapshot, path: str, routes: list[dict[str, Any]]) -> set[str]:
    doms = {r["route"].domain for r in routes if any(x.startswith("code_prefix:") for x in r["reasons"])}
    for dom, ix in snap.indexes.items():
        if path in ix.files or any(f.endswith("/" + path) for f in ix.files):
            doms.add(dom)
        else:
            parts = path.rstrip("/").split("/")
            floor = min(2, len(parts))
            if any("/".join(parts[:i]) in ix.dirs for i in range(len(parts), floor - 1, -1)):
                doms.add(dom)
    return doms


def _resolve_domain(
    snap: Snapshot,
    requested: str,
    q: QueryTerms,
    query_low: str,
    path: str,
    routes: list[dict[str, Any]],
    flows: list[dict[str, Any]],
    hints: set[str],
) -> tuple[str, str]:
    if requested != "auto":
        return requested, "explicit"
    if path:
        doms = _path_domains(snap, path, routes)
        if len(doms) == 1:
            return doms.pop(), "path"
    if flows and len(hints) != 1:
        return "all", "flow"
    anchored = {r["route"].domain for r in routes if r["anchored"]}
    if len(hints) == 1:
        hint = next(iter(hints))
        if not anchored or hint in anchored:
            return hint, "hint"
        # e.g. "the bag display is out of sync with the server": the hint says server, the
        # curated alias says client - keep both sides instead of trusting either blindly.
        return "all", "hint_vs_alias"
    tables = _tables_domain(snap)
    lex = snap.config.lexicon
    if tables and _table_intent(snap, query_low) and not lex.has_intent("code_behavior", query_low):
        return tables, "tables"
    per_domain: dict[str, list[float]] = {}
    for r in routes:
        per_domain.setdefault(r["route"].domain, []).append(r["score"])
    totals = sorted(((sum(sorted(v, reverse=True)[:2]), d) for d, v in per_domain.items()), reverse=True)
    if totals and totals[0][0] >= 6.0 and (len(totals) == 1 or totals[0][0] >= 1.6 * totals[1][0]):
        return totals[0][1], "route_lead"
    return "all", "open"


# ---------------------------------------------------------------------------
# 2. code refs
# ---------------------------------------------------------------------------


def _claim_score(snap: Snapshot, q: QueryTerms, claim: Claim) -> tuple[float, float]:
    gw = snap.tokenizer.generic_weight
    matched = q.expanded & claim.terms
    path_only = (q.expanded & claim.path_terms) - matched
    heading_only = (q.expanded & claim.heading_terms) - matched - path_only
    page_only = (q.expanded & claim.page_terms) - matched - path_only - heading_only
    if not (matched or path_only or heading_only or page_only):
        return 0.0, 0.0

    def weigh(terms: frozenset[str] | set[str], factor: float) -> float:
        return factor * sum(snap.idf_claim(t) * gw(t) * (1.0 if t in q.original else 0.6) for t in terms)

    score = weigh(matched, 1.0) + weigh(path_only, 0.5) + weigh(heading_only, 0.8) + weigh(page_only, 0.3)
    cov = _coverage(snap, q, claim.terms | claim.path_terms | claim.heading_terms | claim.page_terms, "claim")
    return score * (0.5 + cov), cov


def _code_refs(
    snap: Snapshot,
    q: QueryTerms,
    domain: str,
    path: str,
    symbol: str,
    route_pages: dict[str, float],
    max_refs: int,
    flow_domains: list[str],
) -> list[dict[str, Any]]:
    cands: dict[tuple[str, str, str], dict[str, Any]] = {}

    def add(dom: str, file: str, entry: dict[str, Any], score: float, match: str, cov: float = 1.0) -> None:
        lines = entry.get("lines") or ""
        key = (dom, file, lines)
        claim = snap.indexes[dom].claims_by_id.get(entry.get("claim_id") or "")
        if key in cands and cands[key]["score"] >= score:
            return
        item = {
            "domain": dom,
            "file": file,
            "lines": lines or None,
            "ref": f"{file}#{lines}" if lines else file,
            "page": entry.get("page", ""),
            "anchor": entry.get("anchor", ""),
            "statement": claim.statement if claim else "",
            "score": round(score, 2),
            "match_type": match,
            "coverage": round(cov, 2),
        }
        if entry.get("status"):
            item["status"] = entry["status"]
        url = _link(snap, dom, file, lines or None)
        if url:
            item["url"] = url
        cands[key] = item

    sym = symbol.strip().lower()
    for dom, ix in snap.indexes.items():
        if domain != "all" and dom != domain:
            continue
        if path:
            exact = ix.files.get(path)
            suffix = [f for f in ix.files if f.endswith("/" + path)] if not exact else []
            if exact:
                for entry in exact:
                    add(dom, path, entry, 100.0, "exact_file")
            elif suffix:
                for file in suffix[:3]:
                    for entry in ix.files[file]:
                        add(dom, file, entry, 90.0, "exact_file")
            else:
                parts = path.rstrip("/").split("/")
                for depth in range(len(parts), 0, -1):
                    prefix = "/".join(parts[:depth])
                    if depth < min(2, len(parts)):
                        break  # a bare top-level folder (e.g. "Assets") is too broad to anchor on
                    if prefix in ix.dirs:
                        pages = set(ix.dirs[prefix])
                        for file, entries in ix.files.items():
                            if file.startswith(prefix + "/"):
                                for entry in entries:
                                    if entry.get("page") in pages:
                                        add(dom, file, entry, 50.0 + depth, "dir_prefix")
                        break
        if sym:
            for file, entries in ix.files.items():
                stem = file.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
                if stem == sym or (len(sym) >= 3 and sym in stem):
                    for entry in entries:
                        add(dom, file, entry, 80.0 if stem == sym else 40.0, "symbol_file")
            for claim in ix.claims:
                if sym in claim.statement.lower():
                    for ev in claim.evidence:
                        file, _, lines = ev.partition("#")
                        add(dom, file, {"page": claim.page, "anchor": claim.anchor, "claim_id": claim.id, "lines": lines}, 35.0, "symbol_claim")
        if q.original:
            for claim in ix.claims:
                score, cov = _claim_score(snap, q, claim)
                if score <= 0:
                    continue
                score += route_pages.get(claim.page, 0.0)
                for ev in claim.evidence:
                    file, _, lines = ev.partition("#")
                    add(dom, file, {"page": claim.page, "anchor": claim.anchor, "claim_id": claim.id, "lines": lines}, score, "query_claim", cov)

    ranked = sorted(cands.values(), key=lambda c: (-c["score"], c["ref"]))
    picked: list[dict[str, Any]] = []
    per_file: dict[str, int] = {}
    for limit in (1, 2):
        for cand in ranked:
            if len(picked) >= max_refs:
                break
            if cand in picked or per_file.get(cand["file"], 0) >= limit:
                continue
            picked.append(cand)
            per_file[cand["file"]] = per_file.get(cand["file"], 0) + 1
    picked.sort(key=lambda c: -c["score"])
    _ensure_domains(picked, ranked, flow_domains, max_refs)
    return picked


def _ensure_domains(
    picked: list[dict[str, Any]],
    ranked: list[dict[str, Any]],
    domains: list[str],
    cap: int,
    domain_of: Any = lambda item: item["domain"],
) -> None:
    """For cross-domain flows make sure every participating domain has at least one entry.

    When the list is full, the lowest-ranked entry of a domain that has more than one entry is
    replaced, so a domain added in an earlier iteration is never evicted again."""
    for dom in domains:
        if any(domain_of(p) == dom for p in picked):
            continue
        best = next((c for c in ranked if domain_of(c) == dom), None)
        if best is None:
            continue
        if len(picked) >= cap and picked:
            counts: dict[str, int] = {}
            for p in picked:
                counts[domain_of(p)] = counts.get(domain_of(p), 0) + 1
            victim = next((p for p in reversed(picked) if counts[domain_of(p)] > 1), None)
            if victim is None:
                continue
            picked.remove(victim)
        picked.append(best)


# ---------------------------------------------------------------------------
# 3. sections
# ---------------------------------------------------------------------------


def _section_score(snap: Snapshot, q: QueryTerms, sec: Section, title_terms: frozenset[str]) -> tuple[float, float]:
    gw = snap.tokenizer.generic_weight
    body_terms = sec.counts.keys()
    doc_terms = set(body_terms) | sec.heading_terms | title_terms
    matched = q.expanded & doc_terms
    if not matched:
        return 0.0, 0.0
    norm = 1.0 - BM25_B + BM25_B * sec.length / max(1.0, snap.avg_section_len)
    score = 0.0
    for term in matched:
        tf = sec.counts.get(term, 0)
        bm25 = tf * (BM25_K1 + 1.0) / (tf + BM25_K1 * norm) if tf else 0.0
        field = bm25 + (2.5 if term in sec.heading_terms else 0.0) + (1.2 if term in title_terms else 0.0)
        score += snap.idf_section(term) * gw(term) * (1.0 if term in q.original else 0.6) * field
    heading_low, text_low = sec.heading.lower(), sec.text.lower()
    bonus = 0.0
    for phrase in (*q.chunks, *q.phrases):
        if len(phrase) < 2 or phrase in snap.config.lexicon.generic_terms:
            continue
        if phrase.lower() in heading_low:
            bonus += 2.5
        elif phrase.lower() in text_low:
            bonus += 0.8
    score += min(bonus, 6.0)
    cov = _coverage(snap, q, doc_terms, "section")
    return score * (0.4 + cov), cov


def _sections(
    snap: Snapshot,
    q: QueryTerms,
    domain: str,
    route_pages: dict[str, float],
    refs: list[dict[str, Any]],
    limit: int,
    quickstart: bool,
    flow_domains: list[str],
) -> list[dict[str, Any]]:
    ref_pages: dict[str, float] = {}
    ref_anchors: dict[tuple[str, str], float] = {}
    for rank, ref in enumerate(refs[:5]):
        weight = 3.0 if ref["match_type"] in ("exact_file", "symbol_file", "dir_prefix") else 2.0
        weight *= 1.0 - rank * 0.12
        ref_pages[ref["page"]] = max(ref_pages.get(ref["page"], 0.0), weight)
        key = (ref["page"], ref["anchor"])
        ref_anchors[key] = ref_anchors.get(key, 0.0) + weight
    scored: list[dict[str, Any]] = []
    for sec in snap.sections:
        if domain != "all" and sec.domain != domain:
            continue
        page = snap.pages[sec.page]
        base, cov = _section_score(snap, q, sec, page.title_terms) if q.original else (0.0, 0.0)
        boost = route_pages.get(sec.page, 0.0) + ref_pages.get(sec.page, 0.0) + ref_anchors.get((sec.page, sec.anchor), 0.0)
        if base <= 0 and boost <= 0:
            continue
        score = base + boost
        if quickstart and page.path.stem.lower() in ("quickstart", "overview", "readme", "getting-started"):
            score += 4.0
        if sec.boilerplate:
            score *= 0.3
        scored.append({"sec": sec, "score": score, "coverage": cov})
    scored.sort(key=lambda s: (-s["score"], s["sec"].ref))

    picked: list[dict[str, Any]] = []
    per_page: dict[str, int] = {}
    for item in scored:
        if len(picked) >= limit:
            break
        page_key = item["sec"].page
        if per_page.get(page_key, 0) >= 2:
            continue
        picked.append(item)
        per_page[page_key] = per_page.get(page_key, 0) + 1
    _ensure_domains(picked, scored, flow_domains, limit, lambda item: item["sec"].domain)
    return [
        {
            "ref": item["sec"].ref,
            "domain": item["sec"].domain,
            "page": item["sec"].page,
            "anchor": item["sec"].anchor,
            "heading": item["sec"].heading,
            "score": round(item["score"], 2),
            "coverage": round(item["coverage"], 2),
            "excerpt": _excerpt(item["sec"].text, q.expanded, snap),
        }
        for item in picked
    ]


# ---------------------------------------------------------------------------
# 4. decision
# ---------------------------------------------------------------------------


def _decide(
    snap: Snapshot,
    query_low: str,
    path: str,
    routes: list[dict[str, Any]],
    flows: list[dict[str, Any]],
    refs: list[dict[str, Any]],
    sections: list[dict[str, Any]],
    inline: list[dict[str, Any]],
) -> tuple[str, bool, str]:
    anchored_ref = any(r["match_type"] in ("exact_file", "symbol_file") for r in refs) or (
        bool(path) and any(r["match_type"] == "dir_prefix" for r in refs)
    )
    path_missed = bool(path) and not anchored_ref and not any(r["anchored"] and any(x.startswith("code_prefix:") for x in r["reasons"]) for r in routes)
    sec_cov = sections[0]["coverage"] if sections else 0.0
    ref_cov = max((r["coverage"] for r in refs[:3] if r["match_type"] == "query_claim"), default=0.0)
    route_anchor = bool(routes) and routes[0]["anchored"]
    route_page = route_anchor and bool(sections) and sections[0]["page"] in routes[0]["route"].pages
    if flows and flows[0].get("matched_by") == "alias" and sections:
        flow_pages = {p for step in flows[0]["steps"] for p in step["pages"]}
        route_page = route_page or sections[0]["page"] in flow_pages
    best_cov = max(sec_cov, ref_cov)

    if anchored_ref or (best_cov >= HIGH_COVERAGE and (route_anchor or sec_cov >= 0.75)) or (route_page and best_cov >= 0.5):
        confidence = "high"
    elif best_cov >= MEDIUM_COVERAGE or (route_anchor and sec_cov >= 0.25) or (route_page and best_cov >= 0.15):
        confidence = "medium"
    else:
        confidence = "low"
    if path_missed and confidence == "high":
        confidence = "medium"

    lex = snap.config.lexicon
    tables = _tables_domain(snap)
    probe = " ".join([*(s.get("content", "")[:2000] for s in inline), *(r.get("statement", "") for r in refs[:3])]).lower()
    data_driven = any(contains_term(probe, cue) for cue in lex.data_driven_cues)
    if not data_driven and tables and _table_intent(snap, query_low):
        data_driven = any(s["domain"] == tables for s in sections[:3]) or not lex.has_intent("code_behavior", query_low)

    tables_hint = _msg(snap, "tables_hint") if snap.config.tables_db or tables else ""
    if confidence == "low":
        action = _msg(snap, "low_path", path=path) if path_missed else _msg(snap, "low", tables=tables_hint)
    elif data_driven and tables:
        action = _msg(snap, "data_driven")
    elif confidence == "high":
        action = _msg(snap, "high_flow" if flows else "high")
    else:
        action = _msg(snap, "medium")
    if confidence != "low" and lex.has_intent("modify", query_low):
        action = _msg(snap, "read_only") + action
    return confidence, data_driven, action


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------


def search(
    snap: Snapshot,
    query: str = "",
    *,
    domain: str = "auto",
    path: str = "",
    symbol: str = "",
    limit: int = 5,
    max_refs: int = 5,
    include_section: bool = True,
    max_section_chars: int = 3000,
) -> dict[str, Any]:
    """Run a knowledge base search and return a JSON-serializable decision payload."""
    started = time.perf_counter()
    query = (query or "").strip()
    domain = (domain or "auto").strip().lower()
    path = normalize_path(snap, path or "")
    symbol = (symbol or "").strip()
    if not (query or path or symbol):
        return {"error": "empty_query", "confidence": "low", "next_action": _msg(snap, "empty")}
    if domain not in ("auto", "all") and domain not in snap.config.domains:
        return {
            "error": "unknown_domain",
            "confidence": "low",
            "next_action": f"domain must be one of: auto, all, {', '.join(snap.config.domains)}",
        }

    query_low = query.lower()
    q = snap.tokenizer.query(f"{query} {symbol}".strip())
    hints = _hint_domains(snap, query_low)
    all_routes = _score_routes(snap, q, query_low, path, hints)
    flows = _score_flows(snap, q, query_low, all_routes)
    effective, mode = _resolve_domain(snap, domain, q, query_low, path, all_routes, flows, hints)
    routes = all_routes if effective == "all" else [r for r in all_routes if r["route"].domain == effective]
    if effective != "all":
        flows = []
    flow_domains = sorted({d for f in flows[:1] for d in f["domains"]})

    route_pages: dict[str, float] = {}
    top_score = routes[0]["score"] if routes else 0.0
    for rank, item in enumerate(routes[:4]):
        weight = (4.0 if rank == 0 else 2.0) * (item["score"] / top_score if top_score else 0.0)
        for page in item["route"].pages:
            route_pages[page] = max(route_pages.get(page, 0.0), weight)
    for flow in flows[:1]:
        for step in flow["steps"]:
            for page in step["pages"]:
                route_pages[page] = max(route_pages.get(page, 0.0), 2.5)

    refs = _code_refs(snap, q, effective, path, symbol, route_pages, max_refs, flow_domains)
    quickstart = snap.config.lexicon.has_intent("quickstart", query_low)
    sections = _sections(snap, q, effective, route_pages, refs, limit, quickstart, flow_domains)

    inline: list[dict[str, Any]] = []
    if include_section and sections:
        chosen = [sections[0]]
        if effective == "all" and flows:
            other = next((s for s in sections[1:] if s["domain"] != sections[0]["domain"]), None)
            if other:
                chosen.append(other)
        cap = max_section_chars if len(chosen) == 1 else max(1000, max_section_chars // len(chosen))
        for item in chosen:
            sec = snap.sections_by_ref[item["ref"]]
            body = sec.text
            truncated = len(body) > cap
            if truncated:
                body = body[:cap].rstrip() + "\n\n[section shortened; kb_read returns the full text]"
            inline.append(
                {"ref": sec.ref, "domain": sec.domain, "page": sec.page, "anchor": sec.anchor, "heading": sec.heading, "truncated": truncated, "content": body}
            )

    confidence, data_driven, action = _decide(snap, query_low, path, routes, flows, refs, sections, inline)
    payload: dict[str, Any] = {
        "query": query,
        "path": path or None,
        "symbol": symbol or None,
        "requested_domain": domain,
        "effective_domain": effective,
        "routing_mode": mode,
        "confidence": confidence,
        "data_driven": data_driven,
        "next_action": action,
        "matched_routes": [
            {
                "id": r["route"].id,
                "domain": r["route"].domain,
                "score": r["score"],
                "description": r["route"].description,
                "pages": list(r["route"].pages),
            }
            for r in routes[:4]
        ],
        "flows": flows[:2],
        "code_refs": refs,
        "sections": sections,
        "top_sections": inline,
    }
    if confidence == "low":
        payload["withheld"] = {"code_refs": refs[:3], "sections": sections[:3]}
        payload["code_refs"], payload["sections"], payload["top_sections"] = [], [], []
        payload["answer_domains"] = []
    else:
        resolved: list[str] = []
        for item in (*refs[:3], *sections[:3]):
            if item["domain"] not in resolved:
                resolved.append(item["domain"])
        payload["answer_domains"] = resolved
    payload["latency_ms"] = round((time.perf_counter() - started) * 1000.0, 2)
    return payload


def _resolve_page_key(snap: Snapshot, raw: str) -> tuple[str | None, list[str]]:
    key = clean_rel_path(raw)
    if key in snap.pages:
        return key, []
    candidates = [key, f"{key}.md"]
    for cand in candidates:
        if cand in snap.pages:
            return cand, []
    suffix = [k for k in snap.pages if any(k.endswith("/" + c) for c in candidates)]
    if len(suffix) == 1:
        return suffix[0], []
    pool = suffix or list(snap.pages)
    return None, difflib.get_close_matches(key, pool, n=5, cutoff=0.3) or pool[:5]


def read_page(snap: Snapshot, page: str, section: str = "", max_chars: int = 12000) -> dict[str, Any]:
    """Return a page (or one of its sections) as Markdown."""
    if "#" in page and not section:
        page, _, section = page.partition("#")
    key, suggestions = _resolve_page_key(snap, page)
    if key is None:
        return {"error": "page_not_found", "page": page, "suggestions": suggestions}
    rec = snap.pages[key]
    lines = rec.body.split("\n")
    anchor = ""
    if section:
        wanted = section.strip().lstrip("#")
        slug = github_slug(wanted)
        head = next(
            (h for h in rec.headings if h.anchor == wanted or h.anchor == slug or h.text.lower() == wanted.lower()),
            None,
        )
        if head is None:
            return {
                "error": "section_not_found",
                "page": key,
                "section": section,
                "anchors": [h.anchor for h in rec.headings if h.depth <= 3],
            }
        nxt = next((h for h in rec.headings if h.line > head.line and h.depth <= head.depth), None)
        content = "\n".join(lines[head.line : nxt.line if nxt else len(lines)]).strip()
        anchor = head.anchor
    else:
        content = rec.body.strip()
    truncated = len(content) > max_chars
    if truncated:
        content = content[:max_chars].rstrip() + "\n\n[page shortened; pass a section anchor to read one part]"
    return {
        "page": key,
        "domain": rec.domain,
        "title": rec.title,
        "anchor": anchor,
        "truncated": truncated,
        "content": content,
        "anchors": [h.anchor for h in rec.headings if h.depth <= 3],
        "sources": list(rec.sources),
    }
