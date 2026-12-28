"""Leak guard: block commits that contain private names, internal hosts or secrets.

Publishing tooling that was born inside a studio is risky: project code names, internal
domains and colleagues' names hide in comments, fixtures, file names and even inside xlsx
cells. This script scans every tracked (or staged) file - including the XML inside Office
files - plus file paths and the git author identity.

Rules come from two places:

* built-in generic rules (private IPs, user home paths, credentials, non-example e-mails);
* a **private denylist kept outside the repository** (default ``~/.gamedevkb-denylist.txt``,
  or ``--denylist`` / ``$GDKB_DENYLIST``). One entry per line; ``soft:`` prefix = warning only.

Usage::

    python tools/leak_guard.py              # scan tracked + untracked files (not ignored)
    python tools/leak_guard.py --staged     # pre-commit mode
    python tools/leak_guard.py --path some/dir

Exit code 1 when a blocking finding exists. False positives can be allowlisted with regexes
in ``.leakguard-allow`` (one per line, matched against ``path:line:match``).
"""

from __future__ import annotations

import argparse
import os
import pathlib
import re
import subprocess
import sys
import zipfile
from dataclasses import dataclass

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_DENYLIST = pathlib.Path.home() / ".gamedevkb-denylist.txt"
SKIP_DIRS = {".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", "node_modules", "dist", "build"}
TEXT_SUFFIXES = {
    ".py", ".md", ".txt", ".yaml", ".yml", ".json", ".toml", ".cfg", ".ini", ".cs", ".cpp", ".h", ".hpp",
    ".csv", ".asmdef", ".uproject", ".uplugin", ".xml", ".html", ".js", ".ts", ".sh", ".ps1", ".bat", ".gitignore",
    ".dockerignore", ".env", ".lock", "",
}
OFFICE_SUFFIXES = {".xlsx", ".xlsm", ".docx", ".pptx"}
EXAMPLE_EMAIL_DOMAINS = ("example.com", "example.org", "example.net", "example.invalid", "users.noreply.github.com")

BUILTIN_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("private-ipv4", re.compile(r"\b(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2})\b")),
    ("windows-user-path", re.compile(r"[A-Za-z]:(?:\\\\?|/)Users(?:\\\\?|/)(?!Public\b|Default\b|<)[A-Za-z0-9._-]+", re.I)),
    ("unix-home-path", re.compile(r"/(?:home|Users)/(?!runner\b|user\b|<)[a-z][a-z0-9._-]+/", re.I)),
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("token-like", re.compile(r"\b(?:ghp|gho|glpat|xox[bpa])[-_][A-Za-z0-9_-]{16,}\b|\bsk-[A-Za-z0-9]{24,}\b")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("internal-host", re.compile(r"\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:corp|internal|intranet|lan)\b", re.I)),
]


@dataclass
class Finding:
    path: str
    line: int
    rule: str
    match: str
    blocking: bool

    def key(self) -> str:
        return f"{self.path}:{self.line}:{self.match}"


def load_denylist(path: pathlib.Path | None) -> tuple[list[str], list[str], list[str]]:
    if path is None or not path.is_file():
        return [], [], []
    hard, soft, allow = [], [], []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("soft:"):
            soft.append(line[5:].strip())
        elif line.startswith("allow:"):
            allow.append(line[6:].strip())
        else:
            hard.append(line)
    return hard, soft, allow


def _ascii(text: str) -> bool:
    return all(ord(c) < 128 for c in text)


def compile_terms(hard: list[str], soft: list[str]) -> list[tuple[str, re.Pattern[str], bool]]:
    patterns: list[tuple[str, re.Pattern[str], bool]] = []
    for term in hard:
        if not _ascii(term):
            patterns.append((f"deny:{term}", re.compile(re.escape(term)), True))
        elif len(term) >= 5:
            # long ASCII entries: case-insensitive substring (catches CamelCase compounds)
            patterns.append((f"deny:{term}", re.compile(re.escape(term), re.I), True))
        else:
            # short entries: case-insensitive prefix at an identifier boundary, so "ABC" catches
            # "ABC", "abc", "ABCRes" and "abc_view" without matching inside unrelated lowercase words.
            patterns.append((f"deny:{term}", re.compile(rf"(?<![A-Za-z0-9])(?i:{re.escape(term)})(?![a-z])"), True))
    for term in soft:
        if _ascii(term):
            patterns.append((f"soft:{term}", re.compile(rf"(?<![A-Za-z0-9_]){re.escape(term)}(?![A-Za-z0-9_])"), False))
        else:
            patterns.append((f"soft:{term}", re.compile(re.escape(term)), False))
    return patterns


def list_files(root: pathlib.Path, staged: bool, sub: pathlib.Path | None) -> list[pathlib.Path]:
    if sub is not None:
        base = sub.resolve()
        return [p for p in base.rglob("*") if p.is_file() and not (set(p.relative_to(base).parts) & SKIP_DIRS)]
    try:
        if staged:
            out = subprocess.run(["git", "-C", str(root), "diff", "--cached", "--name-only", "--diff-filter=ACMR"], capture_output=True, text=True, check=True).stdout
        else:
            out = subprocess.run(["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard"], capture_output=True, text=True, check=True).stdout
        return [root / line for line in out.splitlines() if line and (root / line).is_file()]
    except (OSError, subprocess.CalledProcessError):
        return [p for p in root.rglob("*") if p.is_file() and not (set(p.relative_to(root).parts) & SKIP_DIRS)]


def read_texts(path: pathlib.Path) -> list[tuple[str, str]]:
    """Return (label, text) chunks to scan for one file."""
    suffix = path.suffix.lower()
    if suffix in OFFICE_SUFFIXES:
        chunks = []
        try:
            with zipfile.ZipFile(path) as zf:
                for name in zf.namelist():
                    if name.endswith((".xml", ".rels")):
                        chunks.append((f"!{name}", zf.read(name).decode("utf-8", errors="replace")))
        except zipfile.BadZipFile:
            return [("", "")]
        return chunks
    if suffix in TEXT_SUFFIXES or path.name.startswith("."):
        try:
            return [("", path.read_text(encoding="utf-8"))]
        except UnicodeDecodeError:
            return []
    return []


def scan(files: list[pathlib.Path], root: pathlib.Path, terms: list[tuple[str, re.Pattern[str], bool]]) -> list[Finding]:
    findings: list[Finding] = []
    self_path = pathlib.Path(__file__).resolve()
    for path in files:
        rel = path.resolve().relative_to(root).as_posix() if path.resolve().is_relative_to(root) else path.as_posix()
        for name, pattern, blocking in terms:
            for m in pattern.finditer(rel):
                findings.append(Finding(rel, 0, f"path {name}", m.group(0), blocking))
        if path.resolve() == self_path:
            continue  # the rule definitions themselves
        for label, text in read_texts(path):
            for lineno, line in enumerate(text.splitlines(), start=1):
                for name, pattern, blocking in terms:
                    for m in pattern.finditer(line):
                        findings.append(Finding(rel + label, lineno, name, m.group(0), blocking))
                for name, pattern in BUILTIN_RULES:
                    for m in pattern.finditer(line):
                        value = m.group(0)
                        if name == "email" and value.lower().endswith(EXAMPLE_EMAIL_DOMAINS):
                            continue
                        findings.append(Finding(rel + label, lineno, name, value, True))
    return findings


def check_git_identity(root: pathlib.Path, terms: list[tuple[str, re.Pattern[str], bool]]) -> list[Finding]:
    out: list[Finding] = []

    def check_value(source: str, value: str, is_email: bool) -> None:
        for name, pattern, blocking in terms:
            if blocking and pattern.search(value):
                out.append(Finding(source, 0, name, value, True))
        if is_email and not value.lower().endswith(EXAMPLE_EMAIL_DOMAINS):
            out.append(Finding(source, 0, "identity", value, False))

    for key in ("user.name", "user.email"):
        try:
            value = subprocess.run(["git", "-C", str(root), "config", key], capture_output=True, text=True).stdout.strip()
        except OSError:
            return out
        if value:
            check_value(f"git config {key}", value, is_email=(key == "user.email"))

    log = subprocess.run(["git", "-C", str(root), "log", "--format=%an%x00%ae"], capture_output=True, text=True)
    if log.returncode == 0:
        seen: set[tuple[str, str]] = set()
        for entry in log.stdout.splitlines():
            author, _, email = entry.partition("\x00")
            if (author, email) in seen:
                continue
            seen.add((author, email))
            if author:
                check_value("git log author.name", author, is_email=False)
            if email:
                check_value("git log author.email", email, is_email=True)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--denylist", default=os.environ.get("GDKB_DENYLIST") or str(DEFAULT_DENYLIST))
    parser.add_argument("--staged", action="store_true")
    parser.add_argument("--path", default=None)
    parser.add_argument("--show-soft", action="store_true", help="print soft (review) findings too")
    args = parser.parse_args(argv)

    deny = pathlib.Path(args.denylist).expanduser()
    hard, soft, deny_allow = load_denylist(deny)
    if not hard:
        print(f"note: private denylist not found or empty ({deny}); only built-in rules apply", file=sys.stderr)
    terms = compile_terms(hard, soft)
    allow_file = ROOT / ".leakguard-allow"
    allow = [re.compile(p) for p in deny_allow if p]
    if allow_file.is_file():
        allow += [re.compile(line.strip()) for line in allow_file.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]

    files = list_files(ROOT, args.staged, pathlib.Path(args.path) if args.path else None)
    findings = scan(files, ROOT, terms) + check_git_identity(ROOT, terms)
    findings = [f for f in findings if not any(a.search(f.key()) for a in allow)]
    blocking = [f for f in findings if f.blocking]
    review = [f for f in findings if not f.blocking]
    for f in blocking:
        print(f"BLOCK  {f.path}:{f.line}  [{f.rule}]  {f.match}")
    if args.show_soft:
        for f in review:
            print(f"REVIEW {f.path}:{f.line}  [{f.rule}]  {f.match}")
    print(f"scanned {len(files)} files: {len(blocking)} blocking, {len(review)} review finding(s)")
    return 1 if blocking else 0


if __name__ == "__main__":
    raise SystemExit(main())
