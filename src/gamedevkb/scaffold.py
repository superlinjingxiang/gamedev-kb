"""``gdkb init`` scaffolding and agent rule snippets."""

from __future__ import annotations

import json
import pathlib
from typing import Any

from .adapters import scan_project, suggest_routes

__all__ = ["AGENT_RULES", "init_kb", "routes_yaml"]

AGENT_RULES = {
    "en": """<!-- GAMEDEVKB:START -->
## Project knowledge base (GameDevKB)
- Unsure where a feature, workflow or piece of team shorthand lives? Run one `kb_search` call
  (leave `domain="auto"`; include `path` when you are already looking at a file), then verify
  directly in the `code_refs` file and line ranges.
- Need values, rows, ids or enums from design/config tables? Use `kb_table_query`.
- Already looking at the exact file and lines (small fix, compiler error)? Read the code directly.
- Got `confidence: "low"`? Do not query the knowledge base again for that question; search the repo.
<!-- GAMEDEVKB:END -->
""",
    "zh": """<!-- GAMEDEVKB:START -->
## 项目工程知识库（GameDevKB）
- 不清楚某个功能、流程或项目术语在代码哪一处时：调用一次 `kb_search`（保持 `domain="auto"`，手头已有文件可带上 `path`），拿到 `code_refs` 后直接打开对应源码行范围确认。
- 需要查询配置表中的数值、行、ID 引用或枚举定义时：使用 `kb_table_query`。
- 已经定位到具体文件和行号（局部改动、编译错误等）：直接读代码，不必先查知识库。
- 若结果返回 `confidence: "low"`：说明知识库未收录该问题，不要重复检索知识库，直接搜索代码仓库。
<!-- GAMEDEVKB:END -->
""",
}

QUICKSTART_TEMPLATE = """---
title: {title}
description: Where to start in the {domain} domain - entry points, layering and the most asked questions.
tags: [quickstart, overview, 入门, {domain}]
---

# {title}

Start here. Replace this page with a short map of the {domain} code base:

## Entry points

- Describe the boot sequence and link the code, e.g. `[Boot](repo://path/to/Boot.cs#L1-L40)`.

## Layering and ownership

- Which folders / assemblies / modules own which responsibilities.

## Frequently asked questions

- Link to the pages that answer the questions new team members ask most.
"""

LEXICON_TEMPLATE = """# Project lexicon: merged on top of GameDevKB's built-in lexicon.
# Add your team's shorthand here so questions written in jargon still route correctly.
synonyms:
  # - [背包, inventory, bag]
generic_terms: []
intents:
  table: []
"""

TABLE_SCHEMA_TEMPLATE = """# Config table sources (see docs/tables.md). Uncomment and adapt.
sources: []
#  - id: design
#    format: xlsx
#    root: ../Tables
#    include: ["*.xlsx"]
#    header: {name_row: 1, type_row: 2, scope_row: 3, desc_row: 4, data_start_row: 5}
#    primary_key: auto
#    layers: {append: "_append/{table}/*.xlsx"}
enums: []
tables: {}
groups: {}
"""


def _yaml_list(items: list[str]) -> str:
    return "[" + ", ".join(json.dumps(i, ensure_ascii=False) for i in items) + "]"


def routes_yaml(routes: list[dict[str, Any]]) -> str:
    lines = ["routes:"] if routes else ["routes: []"]
    for r in routes:
        lines += [
            f"  - id: {r['id']}",
            f"    domain: {r['domain']}",
            f"    description: {json.dumps(r['description'], ensure_ascii=False)}",
            f"    aliases: {_yaml_list(r.get('aliases') or [])}",
            f"    search_terms: {_yaml_list(r.get('search_terms') or [])}",
            f"    code_prefixes: {_yaml_list(r.get('code_prefixes') or [])}",
            f"    pages: {_yaml_list(r.get('pages') or [])}",
        ]
    return "\n".join(lines) + "\n"


def init_kb(
    target: pathlib.Path,
    *,
    name: str = "",
    language: str = "en",
    project_root: pathlib.Path | None = None,
    engine: str = "auto",
    force: bool = False,
) -> list[pathlib.Path]:
    """Create a minimal knowledge base skeleton. Returns the files written."""
    target = target.resolve()
    if (target / "kb.yaml").exists() and not force:
        raise FileExistsError(f"{target / 'kb.yaml'} already exists (use --force)")
    target.mkdir(parents=True, exist_ok=True)
    project_root = (project_root or target.parent).resolve()
    scan = scan_project(project_root, engine)
    detected = scan["engine"]
    try:
        source_root = pathlib.Path("..") if project_root == target.parent else pathlib.Path(project_root.relative_to(target))
    except ValueError:
        source_root = project_root
    written: list[pathlib.Path] = []

    def write(rel: str, text: str) -> None:
        path = target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        written.append(path)

    client_hints = ["client", "客户端", detected] if detected != "generic" else ["client", "客户端"]
    write(
        "kb.yaml",
        f"""name: {name or target.parent.name}
language: {language}
source_root: {source_root.as_posix()}
routing_map: routing-map.yaml
lexicon: lexicon.yaml
domains:
  client:
    root: client
    description: "Game client runtime ({detected})"
    hints: {_yaml_list(client_hints)}
  server:
    root: server
    description: Game server and backend services
    hints: [server, 服务端, backend]
  tables:
    root: tables
    kind: tables
    description: Config tables, fields, keys and enums
    hints: [配置表, 配表, config table]
tables:
  schema: tables.schema.yaml
  database: .gdkb/tables.sqlite
""",
    )
    suggestions = suggest_routes(scan) if detected != "generic" else []
    for route in suggestions:
        route["pages"] = ["client/quickstart.md"]
    write("routing-map.yaml", "version: 1\n" + routes_yaml(suggestions) + "flows: []\n")
    write("lexicon.yaml", LEXICON_TEMPLATE)
    write("tables.schema.yaml", TABLE_SCHEMA_TEMPLATE)
    write("client/quickstart.md", QUICKSTART_TEMPLATE.format(title="Client quickstart", domain="client"))
    write("server/quickstart.md", QUICKSTART_TEMPLATE.format(title="Server quickstart", domain="server"))
    write("tables/index.md", "# Config tables\n\nRun `gdkb tables build` to generate table pages.\n")
    write("openwiki/client.openwikiignore", scan["ignore_template"])
    write("AGENT_RULES.md", AGENT_RULES.get(language, AGENT_RULES["en"]))
    write(".gitignore", ".gdkb/\n.state/*/build-meta.json\n")
    return written
