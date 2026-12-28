from __future__ import annotations

import base64
import hashlib
import json
import pathlib

from gamedevkb.codeindex import SourceTree, build_domain_index
from gamedevkb.config import load_config


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _version(lines: list[str], start: int, end: int, ctx: int = 2) -> str:
    """Build an OpenWiki-compatible repo-lines-v1 fingerprint for lines[start-1:end]."""
    sel = lines[start - 1 : end]
    pre = lines[max(0, start - 1 - ctx) : start - 1]
    post = lines[end : end + ctx]
    meta = {
        "selectedLineCount": len(sel),
        "firstSelectedLineHash": _sha(sel[0]),
        "lastSelectedLineHash": _sha(sel[-1]),
        "precedingContextLineCount": len(pre),
        "precedingContextHash": _sha("".join(pre)),
        "followingContextLineCount": len(post),
        "followingContextHash": _sha("".join(post)),
    }
    encoded = base64.urlsafe_b64encode(json.dumps(meta).encode()).decode().rstrip("=")
    return f"repo-lines-v1:sha256:{_sha(''.join(sel))}:{encoded}"


def test_relocation_exact_moved_and_edited(tmp_path: pathlib.Path) -> None:
    original = [f"line {i}\n" for i in range(1, 21)]
    version = _version(original, 8, 10)
    src = tmp_path / "a.cs"

    src.write_bytes(("".join(original)).encode("utf-8"))
    assert SourceTree(tmp_path).resolve("a.cs", 8, 10, version) == ("L8-L10", "exact")

    moved = ["// new header\n"] * 4 + original
    src.write_bytes(("".join(moved)).encode("utf-8"))
    assert SourceTree(tmp_path).resolve("a.cs", 8, 10, version) == ("L12-L14", "relocated")

    edited = [*original[:7], "line 8 changed\n", "line 9\n", "extra\n", "line 10\n", *original[10:]]
    src.write_bytes(("".join(edited)).encode("utf-8"))
    assert SourceTree(tmp_path).resolve("a.cs", 8, 10, version) == ("L8-L11", "relocated")

    src.write_bytes(("completely different\n" * 5).encode("utf-8"))
    span, status = SourceTree(tmp_path).resolve("a.cs", 8, 10, version)
    assert status == "stale" and span is None


def test_missing_and_unverified(tmp_path: pathlib.Path) -> None:
    assert SourceTree(tmp_path).resolve("nope.cs", 1, 2, None) == ("L1-L2", "missing")
    assert SourceTree(None).resolve("x.cs", 3, 4, None) == ("L3-L4", "unverified")


def test_markdown_claims_and_openwiki_claims(unity_copy: pathlib.Path) -> None:
    config = load_config(unity_copy / "kb")
    dom = config.domains["server"]
    claims_dir = dom.root / ".claims" / "gateway"
    claims_dir.mkdir(parents=True)
    lines = (unity_copy / "Server/Gateway/LoginHandler.cs").read_bytes().decode("utf-8").splitlines(keepends=True)
    claims_dir.joinpath("login.json").write_text(
        json.dumps(
            {
                "claims": [
                    {
                        "id": "claim_dup_login",
                        "statement": "Duplicate logins close the previous connection (newest login wins, 顶号).",
                        "evidence": [{"resource": "repo://Server/Gateway/LoginHandler.cs#L31-L36", "version": _version(lines, 31, 36)}],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    index = build_domain_index(config, dom)
    ids = {c["id"] for c in index["claims"]}
    assert "claim_dup_login" in ids
    dup = next(c for c in index["claims"] if c["id"] == "claim_dup_login")
    assert dup["anchor"] == "one-session-per-account-顶号"
    assert dup["evidence"] == ["Server/Gateway/LoginHandler.cs#L31-L36"]
    assert index["stats"]["evidence"]["exact"] >= 2
    assert "Server/Gateway" in index["dirs"]
    md_claims = [c for c in index["claims"] if c["id"].startswith("md-")]
    assert md_claims and all(c["anchor"] for c in md_claims)
    # Inline backticked identifiers must be preserved inside Markdown claim statements.
    assert any("CritMultiplier" in c["statement"] and "CritChance" in c["statement"] for c in md_claims)
