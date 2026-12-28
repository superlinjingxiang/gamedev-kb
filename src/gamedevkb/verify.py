"""Knowledge base integrity checks (``gdkb verify``)."""

from __future__ import annotations

import pathlib
import re
from dataclasses import dataclass, field
from typing import Any

from .codeindex import REPO_LINK_RE, SourceTree
from .config import KbConfig
from .textutil import clean_rel_path
from .wiki import Snapshot, build_snapshot, scan_headings, split_front_matter

__all__ = ["VerifyReport", "verify"]

MD_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
FENCE_RE = re.compile(r"^[ \t]*(```|~~~)")


@dataclass
class VerifyReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "errors": self.errors, "warnings": self.warnings, "stats": self.stats}


def _links(body: str) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for idx, line in _prose_lines(body):
        out.extend((idx + 1, m.group(2)) for m in MD_LINK_RE.finditer(line))
    return out


def _prose_lines(body: str) -> list[tuple[int, str]]:
    """Lines outside code fences, with inline code spans removed."""
    out: list[tuple[int, str]] = []
    in_fence = False
    for idx, line in enumerate(body.split("\n")):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            out.append((idx, re.sub(r"`[^`]*`", "", line)))
    return out


def verify(config: KbConfig, *, strict: bool = False, min_pages: int = 0, snapshot: Snapshot | None = None) -> VerifyReport:
    """Check pages, links, source references, routing map and code indexes."""
    report = VerifyReport()
    snap = snapshot or build_snapshot(config)
    report.warnings.extend(snap.warnings)
    anchors_by_page = {key: set(page.anchors()) for key, page in snap.pages.items()}
    missing_meta = 0
    repo_refs = 0

    for dom in config.domains.values():
        count = sum(1 for p in snap.pages.values() if p.domain == dom.name and not p.is_index)
        report.stats[f"pages.{dom.name}"] = count
        if count < min_pages:
            report.errors.append(f"domain '{dom.name}' has {count} page(s), expected at least {min_pages}")
        elif count == 0:
            report.warnings.append(f"domain '{dom.name}' has no pages yet")

    for key, page in sorted(snap.pages.items()):
        if not page.is_index and (not page.meta.get("title") or not page.meta.get("description")):
            missing_meta += 1
            (report.errors if strict else report.warnings).append(f"{key}: front matter should define title and description")
        source = SourceTree(config.domains[page.domain].source_root)
        for line_no, target in _links(page.body):
            line_no += page.body_offset
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            if target.startswith("repo://"):
                continue
            path_part, _, anchor = target.partition("#")
            if not path_part:
                if anchor and anchor not in anchors_by_page.get(key, set()):
                    report.errors.append(f"{key}:{line_no}: anchor '#{anchor}' not found")
                continue
            resolved = (page.path.parent / path_part).resolve()
            try:
                rel = resolved.relative_to(config.root).as_posix()
            except ValueError:
                (report.errors if strict else report.warnings).append(
                    f"{key}:{line_no}: link '{target}' leaves the knowledge base (use repo:// for source files)"
                )
                continue
            if not resolved.exists():
                report.errors.append(f"{key}:{line_no}: broken link '{target}'")
            elif anchor and rel.endswith(".md"):
                anchors = anchors_by_page.get(rel)
                if anchors is None:
                    _, body, _ = split_front_matter(resolved.read_text(encoding="utf-8", errors="replace"))
                    anchors = {h.anchor for h in scan_headings(body)}
                if anchor not in anchors:
                    report.errors.append(f"{key}:{line_no}: anchor '#{anchor}' not found in {rel}")
        if source.root is not None:
            for _, prose in _prose_lines(page.body):
                for match in REPO_LINK_RE.finditer(prose):
                    repo_refs += 1
                    rel_file = clean_rel_path(match.group(1))
                    info = source.lines(rel_file)
                    if info is None:
                        report.errors.append(f"{key}: repo://{rel_file} does not exist under {source.root}")
                        continue
                    end = match.group(3) or match.group(2)
                    if end and int(end) > len(info.lines):
                        (report.errors if strict else report.warnings).append(
                            f"{key}: repo://{rel_file}#L{match.group(2)} exceeds file length {len(info.lines)}"
                        )
            for rel_file in page.sources:
                if not source.exists(rel_file):
                    (report.errors if strict else report.warnings).append(
                        f"{key}: front matter source '{rel_file}' does not exist"
                    )

    # routing map
    seen: set[str] = set()
    for route in snap.routes:
        if route.id in seen:
            report.errors.append(f"routing map: duplicate route id '{route.id}'")
        seen.add(route.id)
        if route.domain not in config.domains:
            report.errors.append(f"routing map: route '{route.id}' uses unknown domain '{route.domain}'")
        for page_key in route.pages:
            if page_key not in snap.pages:
                report.errors.append(f"routing map: route '{route.id}' points to missing page '{page_key}'")
        if not route.pages:
            report.warnings.append(f"routing map: route '{route.id}' lists no pages")
    for flow in snap.flows:
        for step in flow.steps:
            for rid in step.routes:
                if rid not in seen:
                    report.errors.append(f"routing map: flow '{flow.id}' references unknown route '{rid}'")
            if step.domain and step.domain not in config.domains:
                report.errors.append(f"routing map: flow '{flow.id}' uses unknown domain '{step.domain}'")

    # code indexes
    for dom in config.domains.values():
        index = snap.indexes.get(dom.name)
        pages = {k for k, p in snap.pages.items() if p.domain == dom.name and not p.is_index}
        if index is None:
            if pages:
                (report.errors if strict else report.warnings).append(
                    f"domain '{dom.name}': no code-index.json (run `gdkb index`)"
                )
            continue
        indexed = set(index.pages)
        if indexed != pages:
            stale = sorted(pages ^ indexed)[:5]
            report.errors.append(f"domain '{dom.name}': code-index.json is out of date ({', '.join(stale)}); run `gdkb index`")
        for claim in index.claims:
            if claim.page in snap.pages and claim.anchor and claim.anchor not in anchors_by_page[claim.page]:
                report.errors.append(f"domain '{dom.name}': claim {claim.id} anchor '#{claim.anchor}' missing in {claim.page}")
        evidence = index.stats.get("evidence") or {}
        for status in ("stale", "missing"):
            if evidence.get(status):
                (report.errors if strict else report.warnings).append(
                    f"domain '{dom.name}': {evidence[status]} {status} evidence reference(s)"
                )
        report.stats[f"claims.{dom.name}"] = len(index.claims)

    report.stats.update(
        {
            "pages": sum(1 for p in snap.pages.values() if not p.is_index),
            "sections": len(snap.sections),
            "routes": len(snap.routes),
            "flows": len(snap.flows),
            "repo_refs": repo_refs,
            "pages_missing_front_matter": missing_meta,
        }
    )
    return report


def verify_path(kb: pathlib.Path | str | None, **kwargs: Any) -> VerifyReport:
    from .config import load_config

    return verify(load_config(kb), **kwargs)
