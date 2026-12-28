"""Knowledge base snapshot: Markdown pages, sections, routing map and code indexes.

A :class:`Snapshot` is an immutable, fully in-memory view of a knowledge base. Queries never
touch the disk, which keeps search latency in the low milliseconds and makes atomic hot
reload trivial (build a new snapshot, swap the reference).
"""

from __future__ import annotations

import glob
import hashlib
import json
import math
import pathlib
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from .config import KbConfig
from .miniyaml import YamlError, loads
from .textutil import Tokenizer, clean_rel_path, github_slug

__all__ = [
    "Claim",
    "CodeIndex",
    "Flow",
    "FlowStep",
    "Heading",
    "Page",
    "Route",
    "Section",
    "Snapshot",
    "build_snapshot",
    "compute_fingerprint",
    "iter_page_files",
    "load_routing_map",
    "parse_page",
    "split_front_matter",
]

HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
FENCE_RE = re.compile(r"^[ \t]*(```|~~~)")
SKIP_PAGE_NAMES = frozenset({"INSTRUCTIONS.md", "log.md"})
INDEX_PAGE_NAMES = frozenset({"index.md"})
CODE_INDEX_FILENAME = "code-index.json"


# ---------------------------------------------------------------------------
# Markdown pages
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Heading:
    depth: int
    text: str
    anchor: str
    line: int  # 0-based line inside the page body


@dataclass
class Section:
    ref: str
    domain: str
    page: str
    anchor: str
    heading: str
    depth: int
    text: str
    start_line: int
    counts: Counter[str]
    heading_terms: frozenset[str]
    length: int
    boilerplate: bool = False


@dataclass
class Page:
    key: str
    domain: str
    path: pathlib.Path
    title: str
    description: str
    tags: tuple[str, ...]
    sources: tuple[str, ...]
    headings: list[Heading]
    sections: list[Section]
    body: str
    body_offset: int
    is_index: bool
    meta: dict[str, Any]
    title_terms: frozenset[str] = frozenset()

    def anchors(self) -> list[str]:
        return [h.anchor for h in self.headings]


def split_front_matter(text: str) -> tuple[dict[str, Any], str, int]:
    """Return (front matter mapping, body, number of lines consumed by front matter)."""
    text = text.lstrip("\ufeff")
    if not text.startswith("---"):
        return {}, text, 0
    lines = text.split("\n")
    if lines[0].strip() != "---":
        return {}, text, 0
    for idx in range(1, len(lines)):
        if lines[idx].strip() in ("---", "..."):
            raw = "\n".join(lines[1:idx])
            try:
                meta = loads(raw) or {}
            except (YamlError, ValueError):
                meta = {}
            if not isinstance(meta, dict):
                meta = {}
            return meta, "\n".join(lines[idx + 1 :]), idx + 1
    return {}, text, 0


def _source_entries(meta: dict[str, Any]) -> tuple[str, ...]:
    out: list[str] = []
    for item in meta.get("sources") or []:
        value = item.get("resource") or item.get("path") if isinstance(item, dict) else item
        if not value:
            continue
        ref = str(value).strip()
        if ref.startswith("repo://"):
            ref = ref[len("repo://") :]
        ref = clean_rel_path(ref.split("#", 1)[0])
        if ref:
            out.append(ref)
    return tuple(dict.fromkeys(out))


def _as_tags(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return tuple(t.strip() for t in value.split(",") if t.strip())
    return tuple(str(t) for t in value if str(t).strip())


def scan_headings(body: str) -> list[Heading]:
    """Find Markdown headings (outside code fences) with GitHub-style unique anchors."""
    headings: list[Heading] = []
    seen: Counter[str] = Counter()
    in_fence = False
    for idx, line in enumerate(body.split("\n")):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = HEADING_RE.match(line)
        if not match:
            continue
        text = match.group(2).strip()
        base = github_slug(text) or "section"
        anchor = base if seen[base] == 0 else f"{base}-{seen[base]}"
        seen[base] += 1
        headings.append(Heading(depth=len(match.group(1)), text=text, anchor=anchor, line=idx))
    return headings


def parse_page(
    path: pathlib.Path,
    key: str,
    domain: str,
    tokenizer: Tokenizer,
) -> Page:
    raw = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    meta, body, offset = split_front_matter(raw)
    headings = scan_headings(body)
    lines = body.split("\n")
    h1 = next((h for h in headings if h.depth == 1), None)
    title = str(meta.get("title") or (h1.text if h1 else path.stem))
    description = str(meta.get("description") or "")
    tags = _as_tags(meta.get("tags"))
    boilerplate = tokenizer.lexicon.boilerplate_headings

    # Split into a lead section + one section per H2 (H3+ stay inside their H2).
    cuts = [h for h in headings if h.depth <= 2 and h is not h1]
    sections: list[Section] = []
    bounds: list[tuple[Heading | None, int, int]] = []
    first_cut = cuts[0].line if cuts else len(lines)
    bounds.append((h1, 0, first_cut))
    for i, cut in enumerate(cuts):
        end = cuts[i + 1].line if i + 1 < len(cuts) else len(lines)
        bounds.append((cut, cut.line, end))

    for head, start, end in bounds:
        text = "\n".join(lines[start:end]).strip()
        if head is None or head is h1:
            content_wo_title = "\n".join(lines[(head.line + 1) if head else start : end]).strip()
            if not content_wo_title and cuts:
                continue  # no intro text before the first H2
            anchor = head.anchor if head else ""
            heading = title
            depth = 1
        else:
            anchor = head.anchor
            heading = head.text
            depth = head.depth
        feats = tokenizer.features(text)
        sections.append(
            Section(
                ref=f"{key}#{anchor}" if anchor else key,
                domain=domain,
                page=key,
                anchor=anchor,
                heading=heading,
                depth=depth,
                text=text,
                start_line=offset + start + 1,
                counts=feats.counts,
                heading_terms=tokenizer.terms(heading),
                length=max(1, sum(feats.counts.values())),
                boilerplate=heading.strip().lower() in boilerplate,
            )
        )

    title_terms = tokenizer.terms(" ".join([title, description, *tags]))
    return Page(
        key=key,
        domain=domain,
        path=path,
        title=title,
        description=description,
        tags=tags,
        sources=_source_entries(meta),
        headings=headings,
        sections=sections,
        body=body,
        body_offset=offset,
        is_index=path.name in INDEX_PAGE_NAMES,
        meta=meta,
        title_terms=title_terms,
    )


def iter_page_files(domain_root: pathlib.Path) -> list[pathlib.Path]:
    """All Markdown pages of a domain, skipping hidden folders and tool-owned files."""
    if not domain_root.is_dir():
        return []
    out: list[pathlib.Path] = []
    for path in sorted(domain_root.rglob("*.md")):
        rel = path.relative_to(domain_root)
        if any(part.startswith(".") for part in rel.parts) or path.name in SKIP_PAGE_NAMES:
            continue
        out.append(path)
    return out


# ---------------------------------------------------------------------------
# Routing map
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Route:
    id: str
    domain: str
    description: str
    aliases: tuple[str, ...]
    search_terms: tuple[str, ...]
    code_prefixes: tuple[str, ...]
    pages: tuple[str, ...]
    desc_terms: frozenset[str] = frozenset()
    term_set: frozenset[str] = frozenset()


@dataclass(frozen=True)
class FlowStep:
    domain: str
    routes: tuple[str, ...]
    pages: tuple[str, ...]
    note: str = ""


@dataclass(frozen=True)
class Flow:
    id: str
    description: str
    aliases: tuple[str, ...]
    steps: tuple[FlowStep, ...]


def _str_list(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    return tuple(str(v) for v in value if v is not None and str(v).strip())


def _expand_pages(root: pathlib.Path, pages: tuple[str, ...], warnings: list[str] | None = None) -> tuple[str, ...]:
    out: list[str] = []
    for page in pages:
        page = clean_rel_path(page)
        if any(ch in page for ch in "*?["):
            for hit in sorted(glob.glob(str(root / page), recursive=True)):
                try:
                    out.append(pathlib.Path(hit).resolve().relative_to(root).as_posix())
                except ValueError:
                    if warnings is not None:
                        warnings.append(f"routing map: page glob '{page}' matched '{hit}' outside the knowledge base")
        else:
            out.append(page)
    return tuple(dict.fromkeys(out))


def load_routing_map(config: KbConfig, tokenizer: Tokenizer) -> tuple[list[Route], list[Flow], list[str]]:
    """Parse ``routing-map.yaml`` into routes and cross-domain flows."""
    warnings: list[str] = []
    if config.routing_map_path is None:
        return [], [], warnings
    data = loads(config.routing_map_path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{config.routing_map_path}: top level must be a mapping")
    routes: list[Route] = []
    for item in data.get("routes") or []:
        if not isinstance(item, dict) or not item.get("id"):
            warnings.append(f"routing map: skipped route without id: {item!r}")
            continue
        domain = str(item.get("domain") or "")
        if domain not in config.domains:
            warnings.append(f"routing map: route '{item['id']}' has unknown domain '{domain}'")
        description = str(item.get("description") or "")
        search_terms = tuple(s.lower() for s in _str_list(item.get("search_terms")))
        term_set: set[str] = set()
        for term in search_terms:
            term_set |= tokenizer.terms(term)
        routes.append(
            Route(
                id=str(item["id"]),
                domain=domain,
                description=description,
                aliases=tuple(a.lower() for a in _str_list(item.get("aliases"))),
                search_terms=search_terms,
                code_prefixes=tuple(clean_rel_path(p) for p in _str_list(item.get("code_prefixes"))),
                pages=_expand_pages(config.root, _str_list(item.get("pages")), warnings),
                desc_terms=tokenizer.terms(f"{item['id']} {description}"),
                term_set=frozenset(term_set),
            )
        )
    by_id = {r.id: r for r in routes}
    flows: list[Flow] = []
    for item in data.get("flows") or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        steps: list[FlowStep] = []
        for step in item.get("steps") or []:
            if not isinstance(step, dict):
                continue
            route_ids = _str_list(step.get("routes"))
            pages = list(_expand_pages(config.root, _str_list(step.get("pages")), warnings))
            for rid in route_ids:
                if rid in by_id:
                    pages.extend(by_id[rid].pages)
                else:
                    warnings.append(f"routing map: flow '{item['id']}' references unknown route '{rid}'")
            steps.append(
                FlowStep(
                    domain=str(step.get("domain") or (by_id[route_ids[0]].domain if route_ids and route_ids[0] in by_id else "")),
                    routes=route_ids,
                    pages=tuple(dict.fromkeys(pages)),
                    note=str(step.get("note") or ""),
                )
            )
        flows.append(
            Flow(
                id=str(item["id"]),
                description=str(item.get("description") or ""),
                aliases=tuple(a.lower() for a in _str_list(item.get("aliases"))),
                steps=tuple(steps),
            )
        )
    return routes, flows, warnings


# ---------------------------------------------------------------------------
# Code index
# ---------------------------------------------------------------------------


@dataclass
class Claim:
    id: str
    domain: str
    page: str
    anchor: str
    statement: str
    evidence: tuple[str, ...]
    terms: frozenset[str]
    path_terms: frozenset[str]
    heading_terms: frozenset[str] = frozenset()
    page_terms: frozenset[str] = frozenset()


@dataclass
class CodeIndex:
    domain: str
    source_commit: str
    built_at: str
    stats: dict[str, Any]
    pages: dict[str, Any]
    claims: list[Claim]
    files: dict[str, list[dict[str, Any]]]
    dirs: dict[str, list[str]]
    claims_by_id: dict[str, Claim] = field(default_factory=dict)


def load_code_index(path: pathlib.Path, domain: str, tokenizer: Tokenizer) -> CodeIndex:
    data = json.loads(path.read_text(encoding="utf-8"))
    pages = dict(data.get("pages") or {})
    headings: dict[tuple[str, str], str] = {}
    for page_key, meta in pages.items():
        for sec in meta.get("sections") or []:
            headings[(page_key, str(sec.get("anchor") or ""))] = str(sec.get("heading") or "")
    claims: list[Claim] = []
    for raw in data.get("claims") or []:
        evidence = tuple(str(e) for e in raw.get("evidence") or [])
        path_text = " ".join(e.split("#", 1)[0].replace("/", " ").replace(".", " ") for e in evidence)
        page_key = str(raw.get("page") or "")
        anchor = str(raw.get("anchor") or "")
        meta = pages.get(page_key) or {}
        # A claim inherits the vocabulary of its section heading (strongly) and of its page title
        # and tags (weakly), which lets a Chinese question reach an English claim and vice versa.
        page_context = " ".join([str(meta.get("title") or ""), " ".join(meta.get("tags") or [])])
        claims.append(
            Claim(
                id=str(raw.get("id") or ""),
                domain=domain,
                page=page_key,
                anchor=anchor,
                statement=str(raw.get("statement") or ""),
                evidence=evidence,
                terms=tokenizer.terms(str(raw.get("statement") or "")),
                path_terms=tokenizer.terms(path_text),
                heading_terms=tokenizer.terms(headings.get((page_key, anchor), "")),
                page_terms=tokenizer.terms(page_context),
            )
        )
    index = CodeIndex(
        domain=domain,
        source_commit=str(data.get("sourceCommit") or ""),
        built_at=str(data.get("builtAtUtc") or ""),
        stats=dict(data.get("stats") or {}),
        pages=pages,
        claims=claims,
        files={k: list(v) for k, v in (data.get("files") or {}).items()},
        dirs={k: list(v) for k, v in (data.get("dirs") or {}).items()},
    )
    index.claims_by_id = {c.id: c for c in claims if c.id}
    return index


# ---------------------------------------------------------------------------
# Snapshot
# ---------------------------------------------------------------------------


@dataclass
class Snapshot:
    config: KbConfig
    tokenizer: Tokenizer
    pages: dict[str, Page]
    sections: list[Section]
    sections_by_ref: dict[str, Section]
    routes: list[Route]
    flows: list[Flow]
    indexes: dict[str, CodeIndex]
    section_df: Counter[str]
    claim_df: Counter[str]
    avg_section_len: float
    fingerprint: str
    loaded_at: float
    table_names: frozenset[str] = frozenset()
    warnings: list[str] = field(default_factory=list)

    def idf_section(self, term: str) -> float:
        n = max(1, len(self.sections))
        df = self.section_df.get(term, 0)
        return math.log(1.0 + (n - df + 0.5) / (df + 0.5))

    def idf_claim(self, term: str) -> float:
        n = max(1, sum(len(ix.claims) for ix in self.indexes.values()))
        df = self.claim_df.get(term, 0)
        return math.log(1.0 + (n - df + 0.5) / (df + 0.5))

    @property
    def claim_count(self) -> int:
        return sum(len(ix.claims) for ix in self.indexes.values())


def compute_fingerprint(root: pathlib.Path) -> str:
    """Cheap content fingerprint (path, size, mtime) of every knowledge base file."""
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if any(part.startswith(".") for part in rel.parts) or not path.is_file():
            continue
        if path.suffix.lower() not in (".md", ".json", ".yaml", ".yml"):
            continue
        stat = path.stat()
        digest.update(f"{rel.as_posix()}|{stat.st_size}|{stat.st_mtime_ns}\n".encode())
    return digest.hexdigest()[:16]


def build_snapshot(config: KbConfig) -> Snapshot:
    tokenizer = Tokenizer(config.lexicon)
    fingerprint = compute_fingerprint(config.root)
    pages: dict[str, Page] = {}
    sections: list[Section] = []
    indexes: dict[str, CodeIndex] = {}
    warnings: list[str] = []
    table_names: set[str] = set()

    for dom in config.domains.values():
        if not dom.root.is_dir():
            warnings.append(f"domain '{dom.name}': folder {dom.root} does not exist")
            continue
        for path in iter_page_files(dom.root):
            key = path.relative_to(config.root).as_posix()
            page = parse_page(path, key, dom.name, tokenizer)
            pages[key] = page
            if not page.is_index:
                sections.extend(page.sections)
            if dom.kind == "tables":
                table_names.update(h.text.strip("` ").lower() for h in page.headings if h.depth == 2)
        idx_path = dom.root / CODE_INDEX_FILENAME
        if idx_path.is_file():
            try:
                indexes[dom.name] = load_code_index(idx_path, dom.name, tokenizer)
            except (OSError, ValueError) as exc:
                warnings.append(f"domain '{dom.name}': cannot load {idx_path.name}: {exc}")

    routes, flows, route_warnings = load_routing_map(config, tokenizer)
    warnings.extend(route_warnings)

    section_df: Counter[str] = Counter()
    for sec in sections:
        section_df.update(set(sec.counts) | sec.heading_terms | pages[sec.page].title_terms)
    claim_df: Counter[str] = Counter()
    for ix in indexes.values():
        for claim in ix.claims:
            claim_df.update(claim.terms | claim.path_terms | claim.heading_terms | claim.page_terms)
    avg_len = sum(s.length for s in sections) / len(sections) if sections else 1.0

    return Snapshot(
        config=config,
        tokenizer=tokenizer,
        pages=pages,
        sections=sections,
        sections_by_ref={s.ref: s for s in sections},
        routes=routes,
        flows=flows,
        indexes=indexes,
        section_df=section_df,
        claim_df=claim_df,
        avg_section_len=avg_len,
        fingerprint=fingerprint,
        loaded_at=time.time(),
        table_names=frozenset(t for t in table_names if t),
        warnings=warnings,
    )
