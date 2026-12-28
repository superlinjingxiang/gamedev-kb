"""Build the per-domain code index (``code-index.json``).

Inputs per domain:

* Markdown pages, with optional ``repo://path#Lstart-Lend`` links in the body and
  ``sources:`` in the front matter.
* Optional OpenWiki-style grounded claims (``.claims/<page>.json``) whose evidence carries
  ``repo-lines-v1`` fingerprints. Line spans are relocated against the current source tree
  so the index survives unrelated edits above the cited code.

Output: a compact JSON file with ``pages``, ``claims``, ``files`` (exact file -> page anchors)
and ``dirs`` (directory prefix -> pages) tables, so a single lookup turns a question, a file
path or a symbol into ``file#Lstart-Lend`` plus the wiki section that explains it.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import pathlib
import re
import subprocess
from dataclasses import dataclass
from typing import Any

from .config import DomainConfig, KbConfig
from .textutil import Tokenizer, clean_rel_path
from .wiki import CODE_INDEX_FILENAME, Page, iter_page_files, parse_page

__all__ = [
    "REPO_LINK_RE",
    "SourceTree",
    "build_code_index",
    "build_domain_index",
    "write_code_index",
]

LINE_RANGE_PREFIX = "repo-lines-v1:sha256:"
RESOURCE_RE = re.compile(r"^repo://([^#]+?)(?:#L(\d+)(?:-L?(\d+))?)?$")
REPO_LINK_RE = re.compile(r"repo://([^\s)#\]>`\"']+)(?:#L(\d+)(?:-L?(\d+))?)?")
MD_LINK_TEXT_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
FENCE_RE = re.compile(r"^[ \t]*(```|~~~)")
STATUSES = ("exact", "relocated", "file", "stale", "unverified", "missing")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _split_keep_ends(source: str) -> list[str]:
    return source.splitlines(keepends=True)


def _decode_line_version(version: str | None) -> tuple[str, dict[str, Any]] | None:
    """Decode an OpenWiki ``repo-lines-v1`` evidence fingerprint."""
    if not version or not version.startswith(LINE_RANGE_PREFIX):
        return None
    rest = version[len(LINE_RANGE_PREFIX) :]
    content_hash, _, encoded = rest.partition(":")
    if len(content_hash) != 64 or not encoded:
        return None
    try:
        meta = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    keys = (
        "selectedLineCount",
        "firstSelectedLineHash",
        "lastSelectedLineHash",
        "precedingContextLineCount",
        "precedingContextHash",
        "followingContextLineCount",
        "followingContextHash",
    )
    if not isinstance(meta, dict) or any(k not in meta for k in keys):
        return None
    return content_hash, meta


@dataclass
class _FileLines:
    lines: list[str]
    hashes: list[str]


class SourceTree:
    """Read-only view of the source repository used to verify and relocate line spans."""

    def __init__(self, root: pathlib.Path | None) -> None:
        self.root = root.resolve() if root and root.is_dir() else None
        self._cache: dict[str, _FileLines | None] = {}

    def lines(self, rel_path: str) -> _FileLines | None:
        if self.root is None:
            return None
        if rel_path in self._cache:
            return self._cache[rel_path]
        target = (self.root / rel_path).resolve()
        result: _FileLines | None = None
        try:
            target.relative_to(self.root)
            if target.is_file():
                with target.open("r", encoding="utf-8", errors="replace", newline="") as fh:
                    lines = _split_keep_ends(fh.read())
                result = _FileLines(lines, [_sha(line) for line in lines])
        except (ValueError, OSError):
            result = None
        self._cache[rel_path] = result
        return result

    def exists(self, rel_path: str) -> bool:
        return self.lines(rel_path) is not None

    def resolve(self, rel_path: str, start: int | None, end: int | None, version: str | None) -> tuple[str | None, str]:
        """Return ``(span, status)`` for a cited range; ``span`` looks like ``L10-L20``."""
        end = end if end is not None else start
        hint = f"L{start}-L{end}" if start is not None else None
        if self.root is None:
            return hint, "unverified"
        info = self.lines(rel_path)
        if info is None:
            return hint, "missing"
        if start is None or end is None:
            return None, "file"
        count = len(info.lines)
        in_bounds = 1 <= start <= end <= count
        decoded = _decode_line_version(version)
        if decoded is None:
            return (hint if in_bounds else None), ("unverified" if in_bounds else "stale")
        content_hash, meta = decoded
        selected = int(meta["selectedLineCount"])

        # 1) unchanged at the cited position
        if in_bounds and end - start + 1 == selected and _sha("".join(info.lines[start - 1 : end])) == content_hash:
            return hint, "exact"

        # 2) unchanged block moved elsewhere in the file
        moved: list[tuple[int, int]] = []
        if 0 < selected <= count:
            first, last = meta["firstSelectedLineHash"], meta["lastSelectedLineHash"]
            for s in range(count - selected + 1):
                e = s + selected
                if info.hashes[s] == first and info.hashes[e - 1] == last and _sha("".join(info.lines[s:e])) == content_hash:
                    moved.append((s, e))
        if len(moved) > 1:
            moved = [m for m in moved if _context_matches(info.lines, m[0], m[1], meta)]
        if len(moved) == 1:
            return f"L{moved[0][0] + 1}-L{moved[0][1]}", "relocated"

        # 3) edited block still framed by its unchanged surrounding context
        starts = _context_positions(info.lines, int(meta["precedingContextLineCount"]), meta["precedingContextHash"], before=True)
        ends = _context_positions(info.lines, int(meta["followingContextLineCount"]), meta["followingContextHash"], before=False)
        candidates = [(s, e) for s in starts for e in ends if e > s]
        if len(candidates) == 1:
            s, e = candidates[0]
            return f"L{s + 1}-L{e}", "relocated"
        return (hint if in_bounds else None), "stale"


def _context_matches(lines: list[str], s: int, e: int, meta: dict[str, Any]) -> bool:
    pre, post = int(meta["precedingContextLineCount"]), int(meta["followingContextLineCount"])
    pre_ok = s == 0 if pre == 0 else s >= pre and _sha("".join(lines[s - pre : s])) == meta["precedingContextHash"]
    if not pre_ok:
        return False
    if post == 0:
        return e == len(lines)
    return e + post <= len(lines) and _sha("".join(lines[e : e + post])) == meta["followingContextHash"]


def _context_positions(lines: list[str], count: int, digest: str, *, before: bool) -> list[int]:
    if count == 0:
        return [0 if before else len(lines)]
    out: list[int] = []
    for idx in range(len(lines) - count + 1):
        if _sha("".join(lines[idx : idx + count])) == digest:
            out.append(idx + count if before else idx)
            if len(out) > 2:
                break
    return out


def _align_to_section(statement: str, page: Page, tokenizer: Tokenizer) -> str:
    """Pick the H2 section whose heading/body best matches a claim statement."""
    pool = [s for s in page.sections if s.depth == 2] or page.sections
    if not pool:
        return ""
    stmt = tokenizer.features(statement)
    best, best_score = pool[0].anchor, -1.0
    for sec in pool:
        score = 4.0 * len(stmt.terms & sec.heading_terms) + 1.5 * len(stmt.terms & set(sec.counts))
        score += sum(3.0 for chunk in stmt.chunks if len(chunk) >= 3 and chunk in sec.text)
        if score > best_score:
            best, best_score = sec.anchor, score
    return best


def _section_at_line(page: Page, body_line: int) -> str:
    anchor = page.sections[0].anchor if page.sections else ""
    for head in page.headings:
        if head.line > body_line:
            break
        if head.depth <= 2:
            anchor = head.anchor
    return anchor


def _markdown_claims(page: Page) -> list[tuple[str, str, list[tuple[str, int | None, int | None]], str]]:
    """Turn each paragraph / list item with ``repo://`` links into an inline claim."""
    out: list[tuple[str, str, list[tuple[str, int | None, int | None]], str]] = []
    in_fence = False
    for idx, line in enumerate(page.body.split("\n")):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence or "repo://" not in line:
            continue
        prose = re.sub(r"`[^`]*`", "", line)  # examples inside inline code are not citations
        refs = [(clean_rel_path(m.group(1)), _int(m.group(2)), _int(m.group(3))) for m in REPO_LINK_RE.finditer(prose)]
        if not refs:
            continue
        statement = MD_LINK_TEXT_RE.sub(r"\1", line)
        statement = REPO_LINK_RE.sub("", statement)
        statement = re.sub(r"^[\s>*\-+\d.]+", "", statement).replace("`", "").strip(" :：-")
        if not statement:
            statement = ", ".join(r[0] for r in refs)
        claim_id = "md-" + _sha(f"{page.key}|{idx}|{line}")[:16]
        out.append((claim_id, statement, refs, _section_at_line(page, idx)))
    return out


def _int(value: str | None) -> int | None:
    return int(value) if value else None


def build_code_index(
    domain: str,
    pages: list[Page],
    claims_dir: pathlib.Path | None,
    domain_root: pathlib.Path,
    source: SourceTree,
    tokenizer: Tokenizer,
    source_commit: str = "",
) -> dict[str, Any]:
    pages_out: dict[str, Any] = {}
    claims_out: list[dict[str, Any]] = []
    files: dict[str, list[dict[str, Any]]] = {}
    dirs: dict[str, set[str]] = {}
    stats = dict.fromkeys(STATUSES, 0)
    stats["total"] = 0

    def add_dirs(rel_file: str, page_key: str) -> None:
        parts = rel_file.split("/")[:-1]
        for depth in range(1, len(parts) + 1):
            dirs.setdefault("/".join(parts[:depth]), set()).add(page_key)

    def add_file(rel_file: str, entry: dict[str, Any]) -> None:
        bucket = files.setdefault(rel_file, [])
        sig = (entry["page"], entry["anchor"], entry.get("lines"), entry.get("claim_id"))
        if any((e["page"], e["anchor"], e.get("lines"), e.get("claim_id")) == sig for e in bucket):
            return
        bucket.append(entry)
        add_dirs(rel_file, entry["page"])

    def add_claim(claim_id: str, page: Page, anchor: str, statement: str, refs: list[tuple[str, str | None, str]]) -> None:
        evidence: list[str] = []
        for rel_file, span, status in refs:
            stats["total"] += 1
            stats[status] = stats.get(status, 0) + 1
            ref = f"{rel_file}#{span}" if span else rel_file
            if ref not in evidence:
                evidence.append(ref)
            entry: dict[str, Any] = {"page": page.key, "anchor": anchor, "claim_id": claim_id}
            if span:
                entry["lines"] = span
            if status in ("relocated", "stale", "missing"):
                entry["status"] = status
            add_file(rel_file, entry)
        claims_out.append(
            {"id": claim_id, "page": page.key, "anchor": anchor, "statement": statement, "evidence": evidence}
        )

    for page in pages:
        if page.is_index:
            continue
        pages_out[page.key] = {
            "title": page.title,
            "description": page.description,
            "tags": list(page.tags),
            "sections": [{"anchor": h.anchor, "heading": h.text, "depth": h.depth} for h in page.headings],
        }
        cited: set[str] = set()

        # 1) OpenWiki grounded claims
        if claims_dir is not None:
            rel_page = pathlib.Path(page.path).resolve().relative_to(domain_root.resolve())
            claim_file = claims_dir / rel_page.with_suffix(".json")
            if claim_file.is_file():
                raw = json.loads(claim_file.read_text(encoding="utf-8"))
                for item in raw.get("claims") or []:
                    statement = str(item.get("statement") or "").strip()
                    if not statement:
                        continue
                    anchor = _align_to_section(statement, page, tokenizer)
                    refs: list[tuple[str, str | None, str]] = []
                    for ev in item.get("evidence") or []:
                        match = RESOURCE_RE.match(str(ev.get("resource") or "").strip())
                        if not match:
                            continue
                        rel_file = clean_rel_path(match.group(1))
                        span, status = source.resolve(rel_file, _int(match.group(2)), _int(match.group(3)), ev.get("version"))
                        refs.append((rel_file, span, status))
                        cited.add(rel_file)
                    if refs:
                        add_claim(str(item.get("id") or _sha(statement)[:16]), page, anchor, statement, refs)

        # 2) inline repo:// links in Markdown
        for claim_id, statement, raw_refs, anchor in _markdown_claims(page):
            md_refs: list[tuple[str, str | None, str]] = []
            for rel_file, start, end in raw_refs:
                span, status = source.resolve(rel_file, start, end, None)
                if status == "unverified" and source.root is not None:
                    status = "exact" if span else "file"
                md_refs.append((rel_file, span, status))
                cited.add(rel_file)
            add_claim(claim_id, page, anchor, statement, md_refs)

        # 3) front matter sources not cited elsewhere
        default_anchor = page.sections[0].anchor if page.sections else ""
        for rel_file in page.sources:
            if rel_file in cited:
                add_dirs(rel_file, page.key)
                continue
            add_file(rel_file, {"page": page.key, "anchor": default_anchor, "claim_id": None})

    return {
        "schemaVersion": 1,
        "domain": domain,
        "sourceCommit": source_commit or _git_head(source.root),
        "builtAtUtc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "stats": {
            "pages": len(pages_out),
            "claims": len(claims_out),
            "files": len(files),
            "dirs": len(dirs),
            "evidence": stats,
        },
        "pages": pages_out,
        "claims": claims_out,
        "files": {k: files[k] for k in sorted(files)},
        "dirs": {k: sorted(v) for k, v in sorted(dirs.items())},
    }


def _git_head(root: pathlib.Path | None) -> str:
    if root is None:
        return ""
    try:
        return subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def build_domain_index(
    config: KbConfig,
    domain: DomainConfig,
    claims_dir: pathlib.Path | None = None,
    source_commit: str = "",
) -> dict[str, Any]:
    tokenizer = Tokenizer(config.lexicon)
    pages = [
        parse_page(path, path.relative_to(config.root).as_posix(), domain.name, tokenizer)
        for path in iter_page_files(domain.root)
    ]
    if claims_dir is None:
        default_claims = domain.root / ".claims"
        claims_dir = default_claims if default_claims.is_dir() else None
    return build_code_index(
        domain.name,
        pages,
        claims_dir,
        domain.root,
        SourceTree(domain.source_root),
        tokenizer,
        source_commit=source_commit,
    )


def write_code_index(domain_root: pathlib.Path, index: dict[str, Any]) -> pathlib.Path:
    out = domain_root / CODE_INDEX_FILENAME
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    return out
