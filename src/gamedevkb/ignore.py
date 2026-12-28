"""gitignore-style path rules used to define what a wiki generator may read.

Large game repositories are dominated by binary assets and generated folders. A scan
boundary (``.openwikiignore`` or similar) keeps the generator on source code and contracts.
"""

from __future__ import annotations

import os
import pathlib
import re
from collections import Counter
from dataclasses import dataclass

__all__ = ["IgnoreRules", "scan_scope"]


@dataclass(frozen=True)
class _Rule:
    regex: re.Pattern[str]
    negate: bool
    dir_only: bool


def _translate(pattern: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("/**", i) and i + 3 == len(pattern):
            out.append("(?:/.*)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif ch == "*":
            out.append("[^/]*")
            i += 1
        elif ch == "?":
            out.append("[^/]")
            i += 1
        elif ch == "[":
            end = pattern.find("]", i + 1)
            if end < 0:
                out.append(re.escape(ch))
                i += 1
            else:
                body = pattern[i + 1 : end].replace("\\", "\\\\")
                if body.startswith("!"):
                    body = "^" + body[1:]
                out.append(f"[{body}]")
                i = end + 1
        else:
            out.append(re.escape(ch))
            i += 1
    return "".join(out)


class IgnoreRules:
    def __init__(self, lines: list[str] | str) -> None:
        if isinstance(lines, str):
            lines = lines.splitlines()
        self.rules: list[_Rule] = []
        for raw in lines:
            line = raw.rstrip()
            if not line or line.lstrip().startswith("#"):
                continue
            negate = line.startswith("!")
            if negate:
                line = line[1:]
            dir_only = line.endswith("/")
            line = line.rstrip("/")
            anchored = line.startswith("/") or "/" in line
            line = line.lstrip("/")
            body = _translate(line)
            regex = f"^{body}(?:/.*)?$" if anchored else f"^(?:.*/)?{body}(?:/.*)?$"
            self.rules.append(_Rule(re.compile(regex), negate, dir_only))

    @classmethod
    def from_file(cls, path: pathlib.Path) -> IgnoreRules:
        return cls(path.read_text(encoding="utf-8").splitlines())

    def ignored(self, rel_path: str, is_dir: bool = False) -> bool:
        path = rel_path.replace("\\", "/").strip("/")
        result = False
        for rule in self.rules:
            if rule.dir_only and not is_dir:
                # a dir-only rule still matches files below that directory
                parent = path.rsplit("/", 1)[0] if "/" in path else ""
                if not parent or not rule.regex.match(parent):
                    continue
            if rule.regex.match(path):
                result = not rule.negate
        return result


def scan_scope(root: pathlib.Path, rules: IgnoreRules, top: int = 12) -> dict[str, object]:
    """Count files inside / outside the scan boundary (``.git`` is always skipped)."""
    total = included = 0
    by_ext: Counter[str] = Counter()
    by_dir: Counter[str] = Counter()
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = pathlib.Path(dirpath).relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir
        kept = []
        for name in dirnames:
            if name == ".git":
                continue
            rel = f"{rel_dir}/{name}" if rel_dir else name
            if rules.ignored(rel, is_dir=True):
                total += sum(len(f) for _, _, f in os.walk(os.path.join(dirpath, name)))
                continue
            kept.append(name)
        dirnames[:] = kept
        for name in filenames:
            total += 1
            rel = f"{rel_dir}/{name}" if rel_dir else name
            if rules.ignored(rel):
                continue
            included += 1
            by_ext[pathlib.Path(name).suffix.lower() or "(none)"] += 1
            by_dir[rel.split("/", 1)[0] if "/" in rel else "(root)"] += 1
    return {
        "total_files": total,
        "included_files": included,
        "excluded_files": total - included,
        "excluded_ratio": round((total - included) / total, 3) if total else 0.0,
        "top_extensions": by_ext.most_common(top),
        "top_directories": by_dir.most_common(top),
    }
