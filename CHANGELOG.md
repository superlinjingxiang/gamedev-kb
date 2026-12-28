# Changelog

## 0.1.0

First public release.

- Multi-domain knowledge base (`kb.yaml`) with a routing map (routes, aliases, code prefixes, cross-domain flows) and per-domain code indexes.
- Dependency-free zh/en tokenizer, lexicon-driven synonyms, intents and generic-term weighting.
- `gdkb route|read|index|verify|eval|scan|init|agent-rules`.
- Code index builder with `repo://` inline claims, front matter sources and OpenWiki grounded claims, including `repo-lines-v1` line relocation.
- Config tables: xlsx/csv sources, multi-row headers, scope filtering, append and override layers, key/value tables, enums, read-only SQLite and generated table pages.
- Read-only MCP server (stdio and Streamable HTTP) with bearer auth, hot reload, health and reload endpoints, and a privacy-preserving audit log.
- Unity and Unreal adapters with default scan boundaries.
- Optional OpenWiki generation adapter with isolated mirrors and atomic publishing.
- Fictional Unity and Unreal example projects with evaluation suites.
