"""Retrieval evaluation: measure whether the router finds the right domain, page and file.

Case file format (JSON list)::

    [
      {
        "id": "ui-open-panel",
        "query": "界面是怎么打开和关闭的",
        "expect": {
          "domain": "client",                      # optional: effective or resolved domain
          "pages": ["client/ui/ui-framework.md"],  # optional: any of these in top-k sections
          "files": ["Assets/Scripts/UI/UIRouter.cs"],  # optional: any of these in code_refs
          "confidence": ["high", "medium"],        # optional: allowed confidence values
          "tool": "kb_table_query"                 # optional: expect data_driven routing advice
        }
      }
    ]

Use ``"expect": {"confidence": ["low"]}`` for negative cases that should not match.
"""

from __future__ import annotations

import json
import pathlib
from typing import Any

from .router import search
from .wiki import Snapshot

__all__ = ["evaluate", "load_cases"]


def load_cases(path: pathlib.Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path}: expected a JSON list of cases")
    return data


def _check(case: dict[str, Any], result: dict[str, Any], k: int) -> dict[str, Any]:
    expect = case.get("expect") or {}
    # Only what the agent actually receives counts; withheld low-confidence candidates do not.
    sections = result.get("sections") or []
    refs = result.get("code_refs") or []
    checks: dict[str, bool] = {}
    if "domain" in expect:
        domains = {result.get("effective_domain"), *(result.get("answer_domains") or [])}
        checks["domain"] = expect["domain"] in domains
    if expect.get("pages"):
        top_pages = [s["page"] for s in sections[:k]]
        checks["page"] = any(p in top_pages for p in expect["pages"])
    if expect.get("files"):
        top_files = [r["file"] for r in refs[:k]]
        checks["file"] = any(f in top_files for f in expect["files"])
    if expect.get("confidence"):
        allowed = expect["confidence"] if isinstance(expect["confidence"], list) else [expect["confidence"]]
        checks["confidence"] = result.get("confidence") in allowed
    if expect.get("tool") == "kb_table_query":
        checks["tool"] = bool(result.get("data_driven"))
    return {
        "id": case.get("id") or case.get("query"),
        "passed": all(checks.values()) if checks else True,
        "checks": checks,
        "confidence": result.get("confidence"),
        "effective_domain": result.get("effective_domain"),
        "top_page": sections[0]["page"] if sections else None,
        "top_file": refs[0]["file"] if refs else None,
        "latency_ms": result.get("latency_ms"),
    }


def evaluate(snap: Snapshot, cases: list[dict[str, Any]], k: int = 3) -> dict[str, Any]:
    results = []
    for case in cases:
        result = search(
            snap,
            case.get("query", ""),
            domain=case.get("domain", "auto"),
            path=case.get("path", ""),
            symbol=case.get("symbol", ""),
        )
        results.append(_check(case, result, k))
    totals: dict[str, list[bool]] = {}
    for item in results:
        for name, ok in item["checks"].items():
            totals.setdefault(name, []).append(ok)
    latencies = sorted(r["latency_ms"] or 0.0 for r in results)
    return {
        "cases": len(results),
        "passed": sum(1 for r in results if r["passed"]),
        "pass_rate": round(sum(1 for r in results if r["passed"]) / len(results), 3) if results else 0.0,
        "metrics": {name: round(sum(v) / len(v), 3) for name, v in totals.items()},
        "latency_ms": {
            "p50": latencies[len(latencies) // 2] if latencies else 0.0,
            "p95": latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))] if latencies else 0.0,
        },
        "failures": [r for r in results if not r["passed"]],
        "results": results,
    }
