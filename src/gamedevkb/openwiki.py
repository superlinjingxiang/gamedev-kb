"""Optional OpenWiki generator adapter (``gdkb openwiki <domain>``).

`OpenWiki <https://www.npmjs.com/package/openwiki>`_ generates grounded Markdown pages from a
source repository using an LLM. This module wraps the CLI so a generated domain can be refreshed
without disturbing active development: work happens in a separate mirror checkout, incomplete runs
are never published, source links are normalized to ``repo://`` (or ``link_template``), and the
domain folder is replaced atomically together with its rebuilt ``code-index.json``.

Configuration lives in ``kb.yaml``::

    openwiki:
      language: en
      concurrency: 3
      domains:
        client:
          repo: https://git.example.com/studio/game-client.git   # or a local path
          branch: origin/main
          reference: ../../game-client        # optional local clone to speed up cloning
          ignore: openwiki/client.openwikiignore
          instructions: openwiki/client.INSTRUCTIONS.md
          workdir: ../.gdkb/openwiki/client
"""

from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any

from .codeindex import SourceTree, build_code_index
from .config import KbConfig
from .ignore import IgnoreRules, scan_scope
from .textutil import Tokenizer
from .wiki import iter_page_files, parse_page

__all__ = ["OpenWikiError", "OpenWikiTarget", "load_target", "sync"]

STATE_ITEMS = (".claims", ".page-manifest.json", ".last-update.json")
SKIP_PUBLISH = {*STATE_ITEMS, ".run.json", ".langsmith.json", "INSTRUCTIONS.md", "log.md"}
MD_LINK_RE = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")


class OpenWikiError(RuntimeError):
    pass


@dataclass(frozen=True)
class OpenWikiTarget:
    domain: str
    repo: str
    branch: str
    reference: pathlib.Path | None
    ignore: pathlib.Path | None
    instructions: pathlib.Path | None
    workdir: pathlib.Path
    language: str
    concurrency: int


def load_target(config: KbConfig, domain: str) -> OpenWikiTarget:
    section = config.raw.get("openwiki") or {}
    spec = (section.get("domains") or {}).get(domain)
    if not isinstance(spec, dict) or not spec.get("repo"):
        raise OpenWikiError(f"kb.yaml: openwiki.domains.{domain}.repo is not configured")
    if domain not in config.domains:
        raise OpenWikiError(f"unknown domain '{domain}'")

    def path(key: str, default: str | None = None) -> pathlib.Path | None:
        value = spec.get(key, default)
        return (config.root / str(value)).resolve() if value else None

    workdir = path("workdir", f"../.gdkb/openwiki/{domain}")
    assert workdir is not None
    return OpenWikiTarget(
        domain=domain,
        repo=str(spec["repo"]),
        branch=str(spec.get("branch") or "origin/main"),
        reference=path("reference"),
        ignore=path("ignore"),
        instructions=path("instructions"),
        workdir=workdir,
        language=str(spec.get("language") or section.get("language") or "en"),
        concurrency=int(spec.get("concurrency") or section.get("concurrency") or 3),
    )


def _run(args: list[str], cwd: pathlib.Path | None = None, env: dict[str, str] | None = None) -> str:
    proc = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise OpenWikiError(f"{' '.join(args[:3])} failed ({proc.returncode}): {proc.stderr.strip()[-2000:]}")
    return proc.stdout


def _prepare_mirror(target: OpenWikiTarget, fetch: bool) -> str:
    env = {**os.environ, "GIT_LFS_SKIP_SMUDGE": "1"}
    if not (target.workdir / ".git").exists():
        target.workdir.parent.mkdir(parents=True, exist_ok=True)
        args = ["git", "clone", "--no-checkout"]
        if target.reference and (target.reference / ".git").exists():
            args += ["--reference-if-able", str(target.reference), "--dissociate"]
        _run([*args, target.repo, str(target.workdir)], env=env)
    if fetch:
        _run(["git", "-C", str(target.workdir), "fetch", "origin", "--prune"], env=env)
    _run(["git", "-C", str(target.workdir), "checkout", "--detach", target.branch], env=env)
    _run(["git", "-C", str(target.workdir), "reset", "--hard", target.branch], env=env)
    exclude = target.workdir / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    existing = exclude.read_text(encoding="utf-8") if exclude.is_file() else ""
    missing = [e for e in (".openwikiignore", "openwiki/") if e not in existing.splitlines()]
    if missing:
        with exclude.open("a", encoding="utf-8") as fh:
            fh.write("\n" + "\n".join(missing) + "\n")
    return _run(["git", "-C", str(target.workdir), "rev-parse", "HEAD"]).strip()


def _copy_tree_contents(src: pathlib.Path, dst: pathlib.Path, skip: set[str] | None = None) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        if skip and item.name in skip:
            continue
        target = dst / item.name
        if item.is_dir():
            shutil.copytree(item, target, dirs_exist_ok=True)
        else:
            shutil.copy2(item, target)


def _assert_complete(wiki_dir: pathlib.Path, commit: str) -> None:
    if (wiki_dir / ".run.json").exists():
        raise OpenWikiError("OpenWiki left an unfinished run (.run.json); re-run to resume. Nothing was published.")
    last = wiki_dir / ".last-update.json"
    if not last.is_file():
        raise OpenWikiError("OpenWiki did not write .last-update.json. Nothing was published.")
    meta = json.loads(last.read_text(encoding="utf-8"))
    if str(meta.get("status", "")).lower() != "complete":
        raise OpenWikiError(f"OpenWiki status is '{meta.get('status')}'. Nothing was published.")
    if str(meta.get("gitHead", "")).lower() != commit.lower():
        raise OpenWikiError(f"OpenWiki gitHead {meta.get('gitHead')} != expected {commit}. Nothing was published.")


def _rewrite_source_links(staging: pathlib.Path, wiki_dir: pathlib.Path, repo_root: pathlib.Path, url_template: str, commit: str) -> int:
    """Rewrite page-relative links that leave the wiki into ``repo://`` (or web) links."""
    count = 0
    for md in staging.rglob("*.md"):
        origin_parent = (wiki_dir / md.relative_to(staging)).parent

        def repl(match: re.Match[str], origin_parent: pathlib.Path = origin_parent) -> str:
            nonlocal count
            label, href = match.group(1), match.group(2)
            if href.startswith(("http://", "https://", "mailto:", "#", "repo://")):
                return match.group(0)
            rel, _, anchor = href.partition("#")
            if not rel:
                return match.group(0)
            resolved = (origin_parent / rel).resolve()
            try:
                repo_rel = resolved.relative_to(repo_root).as_posix()
            except ValueError:
                return match.group(0)
            if repo_rel.startswith("openwiki/"):
                return match.group(0)
            lines = re.match(r"L(\d+)(?:-L?(\d+))?$", anchor or "")
            count += 1
            if url_template:
                url = url_template.replace("{path}", repo_rel).replace("{commit}", commit)
                url = url.replace("{start}", lines.group(1) if lines else "").replace("{end}", (lines.group(2) or lines.group(1)) if lines else "")
                if not lines:
                    url = re.sub(r"#L?-?L?$", "", url)
                return f"[{label}]({url})"
            frag = f"#L{lines.group(1)}-L{lines.group(2) or lines.group(1)}" if lines else ""
            return f"[{label}](repo://{repo_rel}{frag})"

        text = md.read_text(encoding="utf-8")
        new = MD_LINK_RE.sub(repl, text)
        if new != text:
            md.write_text(new, encoding="utf-8", newline="\n")
    return count


def dry_run(target: OpenWikiTarget) -> dict[str, Any]:
    root = target.reference or (pathlib.Path(target.repo) if pathlib.Path(target.repo).is_dir() else None)
    result: dict[str, Any] = {"domain": target.domain, "openwiki": shutil.which("openwiki") or None}
    if root is not None and target.ignore is not None and target.ignore.is_file():
        result["scope"] = scan_scope(root, IgnoreRules.from_file(target.ignore))
    return result


def sync(config: KbConfig, domain: str, *, mode: str = "update", fetch: bool = True, model_id: str = "") -> dict[str, Any]:
    target = load_target(config, domain)
    exe = shutil.which("openwiki")
    if exe is None:
        raise OpenWikiError("`openwiki` CLI not found on PATH (npm install -g openwiki)")
    dom = config.domains[domain]
    state_dir = config.root / ".state" / domain
    commit = _prepare_mirror(target, fetch)
    wiki_dir = target.workdir / "openwiki"
    wiki_dir.mkdir(parents=True, exist_ok=True)
    if target.ignore and target.ignore.is_file():
        shutil.copy2(target.ignore, target.workdir / ".openwikiignore")

    resuming = (wiki_dir / ".run.json").exists()
    if mode == "update" and not resuming and (state_dir / ".page-manifest.json").is_file() and dom.root.is_dir():
        shutil.rmtree(wiki_dir)
        _copy_tree_contents(dom.root, wiki_dir, skip={"code-index.json"})
        for item in STATE_ITEMS:
            src = state_dir / item
            if src.is_dir():
                shutil.copytree(src, wiki_dir / item, dirs_exist_ok=True)
            elif src.is_file():
                shutil.copy2(src, wiki_dir / item)
    if target.instructions and target.instructions.is_file():
        shutil.copy2(target.instructions, wiki_dir / "INSTRUCTIONS.md")

    env = {**os.environ, "OPENWIKI_TELEMETRY_DISABLED": "1", "OPENWIKI_PAGE_CONCURRENCY": str(target.concurrency)}
    args = [exe, "code", "--init" if mode == "init" else "--update", "--print", "--language", target.language]
    if model_id:
        args += ["--modelId", model_id]
    started = dt.datetime.now(dt.timezone.utc)
    proc = subprocess.run(args, cwd=target.workdir, env=env)
    if proc.returncode != 0:
        raise OpenWikiError(f"openwiki exited with {proc.returncode}; previous domain pages were kept. Re-run to resume.")
    _assert_complete(wiki_dir, commit)

    staging = dom.root.with_name(dom.root.name + ".__staging__")
    backup = dom.root.with_name(dom.root.name + ".__backup__")
    for tmp in (staging, backup):
        if tmp.exists():
            shutil.rmtree(tmp)
    _copy_tree_contents(wiki_dir, staging, skip=SKIP_PUBLISH)
    rewritten = _rewrite_source_links(staging, wiki_dir, target.workdir.resolve(), config.link_template, commit)
    if not iter_page_files(staging):
        shutil.rmtree(staging)
        raise OpenWikiError("generated wiki has no pages; nothing was published")

    tokenizer = Tokenizer(config.lexicon)
    rel_root = dom.rel_root
    pages = [
        parse_page(p, f"{rel_root}/{p.relative_to(staging).as_posix()}", domain, tokenizer) for p in iter_page_files(staging)
    ]
    index = build_code_index(domain, pages, wiki_dir / ".claims", staging, SourceTree(target.workdir), tokenizer, commit)
    (staging / "code-index.json").write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")

    if dom.root.exists():
        dom.root.rename(backup)
    try:
        staging.rename(dom.root)
    except OSError:
        if backup.exists() and not dom.root.exists():
            backup.rename(dom.root)
        raise
    if backup.exists():
        shutil.rmtree(backup)

    state_dir.mkdir(parents=True, exist_ok=True)
    for item in STATE_ITEMS:
        src, dst = wiki_dir / item, state_dir / item
        if dst.is_dir():
            shutil.rmtree(dst)
        elif dst.exists():
            dst.unlink()
        if src.is_dir():
            shutil.copytree(src, dst)
        elif src.is_file():
            shutil.copy2(src, dst)
    meta = {
        "domain": domain,
        "repo": target.repo,
        "branch": target.branch,
        "commit": commit,
        "mode": mode,
        "pages": len(pages),
        "claims": index["stats"]["claims"],
        "evidence": index["stats"]["evidence"],
        "rewritten_links": rewritten,
        "started_at": started.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "published_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    (state_dir / "build-meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return meta
