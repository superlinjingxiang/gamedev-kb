# GameDevKB

**Agent-ready Game Dev Knowledge Base for Unity & Unreal projects.**

[中文文档](README.zh-CN.md)

GameDevKB builds a team knowledge base for large Unity or Unreal projects. It is aimed at programmers, designers, QA and the AI coding agents they use (Codex, Claude Code, Cursor, Antigravity and other MCP clients). You write (or generate) Markdown pages. GameDevKB turns them into a retrieval layer that answers questions like these in about a millisecond:

- *"Where is the reconnect logic and why do players land on the login screen?"*
- *"技能释放到伤害结算的完整链路"* (the full chain from ability cast to damage resolution): a cross-domain flow from client to server to config table.
- *"Which config table defines crit chance, and which tables reference item 20003?"*

Each answer includes the exact wiki section **and** `path/to/File.cs#L35-L55` line ranges. It also comes with a `confidence` level and a `next_action` the agent can follow, which includes an explicit *stop, search the code yourself* signal when the knowledge base cannot help.

```text
$ gdkb --kb examples/unity-starfall/kb route "断线重连失败为什么回到登录界面" --compact
confidence: medium   domain: client (route_lead)   1.67 ms
next: 部分匹配：把 top_sections 当线索，必要时用 kb_read 再看一个候选章节，然后到源码中确认。
routes: client-net(17.76), client-ui(4.69)
code:
  Assets/Scripts/Net/NetSession.cs#L66-L86  [query_claim 10.38]  -> client/networking/net-session.md#reconnect-断线重连
  Assets/Scripts/Net/MessageRouter.cs#L27-L36  [query_claim 6.89]  -> client/networking/net-session.md#message-dispatch-协议分发
sections:
  client/networking/net-session.md#reconnect-断线重连  (44.26, cov 0.44)  Reconnect 断线重连
  client/networking/net-session.md#login-handshake-登录握手  (28.33, cov 0.44)  Login handshake 登录握手
```

(The example knowledge base sets `language: zh`, so the guidance text is in Chinese; `language: en` gives English messages.)

## Why another knowledge base tool?

Large game repositories break generic code search and RAG in specific ways:

| Pain | What GameDevKB does |
| --- | --- |
| Tens of thousands of binary assets, generated folders and third-party SDKs drown the code | Engine adapters ship **scan boundaries** for Unity (`Library/`, `*.meta`, serialized assets…) and Unreal (`Intermediate/`, `*.uasset`…) and read `.asmdef`, `.uproject` and `*.Build.cs` to draft routes |
| Behaviour lives in **config tables**, not code | A **table module** merges xlsx/csv tables (base + append split files + per-variant overrides), materializes them into read-only SQLite and generates searchable pages. It supports cross-table id lookup |
| Team jargon and Chinese questions get no hits in English code | A dependency-free **zh/en tokenizer** (CJK bigrams + identifier splitting), a **lexicon** of synonyms you extend with your team's shorthand, and **routing aliases** per module |
| A feature spans client, server and data | **Cross-domain flows** return both sides of a chain in one answer |
| Agents keep re-querying or grep the whole repo | Inline section text in the search response plus a **confidence and `next_action` signal** |
| Wiki line numbers rot | A **code index** that relocates cited line ranges after unrelated edits (compatible with OpenWiki `repo-lines-v1` fingerprints) and a **verifier** (`gdkb verify --strict`) that fails CI on broken links, missing files, out-of-range lines and stale indexes |

There is no vector database, no embedding model and no runtime LLM call. Search runs entirely in memory, is deterministic and is easy to explain. The core has **zero third-party dependencies** (Python ≥ 3.10); the MCP server is an optional extra.

## Architecture

```mermaid
flowchart LR
    subgraph Authoring
        MD["Markdown pages<br/>(hand-written or OpenWiki)"]
        RM["routing-map.yaml<br/>routes, aliases, flows"]
        LX["lexicon.yaml<br/>synonyms, jargon"]
        TB["Tables/*.xlsx, DataTable CSV"]
    end
    subgraph Build["gdkb build steps"]
        IDX["gdkb index<br/>code-index.json per domain"]
        TBL["gdkb tables build<br/>tables.sqlite + table pages"]
        VER["gdkb verify / eval<br/>CI quality gates"]
    end
    subgraph Serve
        SNAP["In-memory snapshot<br/>(hot reload)"]
        CLI["gdkb route / read"]
        MCP["MCP server<br/>kb_search, kb_read,<br/>kb_table_query, kb_status"]
    end
    MD --> IDX --> SNAP
    RM --> SNAP
    LX --> SNAP
    TB --> TBL --> SNAP
    SNAP --> CLI
    SNAP --> MCP --> AG["AI agents / IDEs"]
```

A knowledge base is split into **domains** that sit side by side (for example `client`, `server`, `tables`, `tools`). Each domain is a folder of Markdown pages plus its generated `code-index.json`. One small `routing-map.yaml` maps team vocabulary and source path prefixes to pages, and it describes the flows that cross domains. See [docs/architecture.md](docs/architecture.md).

## Quick start

```bash
git clone https://github.com/superlinjingxiang/gamedev-kb.git && cd gamedev-kb
pip install -e ".[mcp]"                 # or: uv sync

gdkb --kb examples/unity-starfall/kb tables build
gdkb --kb examples/unity-starfall/kb route "背包满了以后获得的物品去哪了"
gdkb --kb examples/unity-starfall/kb tables query --find-id 20003
gdkb --kb examples/unity-starfall/kb eval examples/unity-starfall/kb/evals.json
```

Start a knowledge base for your own project:

```bash
cd /path/to/YourGame                    # Unity or Unreal project root
gdkb init kb --language zh              # detects the engine, drafts routes per asmdef / module
gdkb scan . --scope                     # how many files the default scan boundary keeps
# write pages under kb/client, kb/server ... (see docs/authoring.md)
gdkb --kb kb index && gdkb --kb kb verify
```

## Connect your agent (MCP)

```bash
gdkb --kb /path/to/kb serve                                  # stdio, for a local agent
gdkb --kb /path/to/kb serve --transport http --host 0.0.0.0  # shared HTTP server on :8000/mcp (commercial use requires separate permission)
```

| Client | Configuration |
| --- | --- |
| Codex (`~/.codex/config.toml`) | `[mcp_servers.gamedevkb]`<br>`command = "gdkb"`<br>`args = ["--kb", "/path/to/kb", "serve"]` |
| Claude Code | `claude mcp add gamedevkb -- gdkb --kb /path/to/kb serve` |
| Cursor / Antigravity / others | `{"mcpServers": {"gamedevkb": {"command": "gdkb", "args": ["--kb", "/path/to/kb", "serve"]}}}` |

Then add the trigger rules from `gdkb agent-rules` (or `--language zh`) to `AGENTS.md`, `CLAUDE.md` or your IDE rules. This way agents query the knowledge base when they need it and stop as soon as it reports `low` confidence. Deployment, auth, audit logs and hot reload are covered in [docs/mcp.md](docs/mcp.md).

## Features

- **Search**: `gdkb route` and `kb_search` accept a question, a source path or a symbol. Domain resolution is automatic: a path anchors the domain, an explicit hint picks one, table intent goes to the tables domain, a dominant route wins, and a cross-domain flow keeps all domains.
- **Read**: `gdkb read` and `kb_read` return a whole page or one section by anchor or heading.
- **Tables**: `gdkb tables build|query` and `kb_table_query` support row by primary key, `where` filters (`Name~beacon; Level>=10`), `find_id` across tables, keyword search and enums ([docs/tables.md](docs/tables.md)).
- **Engines**: `gdkb scan` / `gdkb init` cover Unity (asmdef graph, packages, test assemblies) and Unreal (`.uproject`, plugins, `Build.cs` dependencies, targets). Both come with default scan-boundary templates ([docs/engines.md](docs/engines.md)).
- **Quality gates**: `gdkb verify` (and `--strict` for CI) checks front matter, relative links and anchors, `repo://` files and line ranges, the routing map and code-index parity / evidence status. `gdkb eval` measures domain, page and file hit rates and confidence calibration on your own question set ([docs/evaluation.md](docs/evaluation.md)).
- **Generation (optional)**: `gdkb openwiki <domain>` runs the [OpenWiki](https://www.npmjs.com/package/openwiki) generator safely. It builds in an isolated mirror, updates incrementally, publishes atomically and re-indexes ([docs/openwiki.md](docs/openwiki.md)).

## Project layout

```text
src/gamedevkb/     core library + CLI (router, code index, tables, verifier, MCP server, adapters)
examples/          unity-starfall (Unity client + server + xlsx tables) and unreal-starfall (UE5 + DataTable CSV)
docs/              architecture, authoring guide, tables, MCP, engines, OpenWiki, evaluation
tools/             leak_guard.py (pre-commit secret/denylist scanner), make_example_tables.py
tests/             pytest suite (runs against the examples)
```

All names in the examples ("Starfall", its classes and tables) are fictional.

## Contributing

Bug reports, issues, and feedback are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md). GameDevKB is source-available (not OSI open-source) under the PolyForm Strict License 1.0.0. Any voluntary patches or pull requests require agreeing to grant the project maintainers rights to use, modify, and license your contribution. Before sharing anything derived from a private project, run `python tools/leak_guard.py` with a private denylist.

## License

[PolyForm Strict License 1.0.0](LICENSE) — source-available for noncommercial purposes (including personal study, research, and hobby projects) and noncommercial organizations (see [LICENSE](LICENSE) for full terms). Distributing the software, making modifications or derivative works, and any commercial use are prohibited without separate written permission.

Unity, Unreal Engine, OpenWiki, and other third-party product names mentioned in the documentation are trademarks of their respective owners; GameDevKB is an independent project and is not affiliated with or endorsed by them.
