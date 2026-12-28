# MCP server

```bash
pip install -e ".[mcp]"        # from a clone of this repository
gdkb --kb /srv/kb serve                                   # stdio (local agents)
gdkb --kb /srv/kb serve --transport http --host 0.0.0.0 --port 8000 --path /mcp \
     --audit-log /var/log/gdkb/audit.jsonl                 # Streamable HTTP (team server)
```

## Tools

| Tool | Use for | Key parameters |
| --- | --- | --- |
| `kb_search` | architecture, ownership, call chains, jargon, bug triage, path or symbol lookups | `query`, `domain="auto"`, `path`, `symbol`, `limit`, `include_section` |
| `kb_read` | expand a section returned by `kb_search` | `page` (accepts `page#anchor`), `section` |
| `kb_table_query` | rows, ids, fields, enums in merged config tables | `table`, `pk`, `where`, `columns`, `find_id`, `search`, `enum`, `limit` |
| `kb_status` | coverage and freshness (pages, claims, source commits, table build) | – |

All tools are annotated `readOnlyHint=true` and `idempotentHint=true`. A typical answer stays under
about 6 KB: the top refs plus one or two inline sections, capped at 3,000 characters total by default.

## Agent rules

Print ready-to-paste rules with `gdkb agent-rules [--language zh]` and add them to `AGENTS.md`,
`CLAUDE.md`, Cursor rules or Antigravity rules. In short:

1. Unfamiliar feature, workflow or team shorthand → call `kb_search` once, then inspect the `code_refs` line ranges.
2. Config table values, rows, ids or enums → call `kb_table_query`.
3. Exact file and line already in hand → read the code directly.
4. `confidence: "low"` → do not re-query the knowledge base for that question; search the repo.

## HTTP deployment

| Variable | Meaning |
| --- | --- |
| `GDKB_KB` | knowledge base folder (alternative to `--kb`) |
| `GDKB_TOKENS` / `GDKB_TOKENS_FILE` | comma-separated bearer tokens, or a file with one token per line; when unset, HTTP is unauthenticated |
| `GDKB_ADMIN_TOKEN` | enables `POST /admin/reload` (header `x-admin-token`) |
| `GDKB_ALLOWED_HOSTS` | comma-separated `Host` header values when DNS-rebinding protection is needed (for example behind a reverse proxy) |
| `GDKB_AUDIT_SALT` | optional secret key for HMAC-SHA256 `query_hash` in the audit log (a random per-process key is used when unset) |

Endpoints:

- `GET /healthz` is public and returns the snapshot fingerprint and page count.
- `POST /admin/reload` forces a reload and requires the admin token.
- `/mcp` is the Streamable HTTP endpoint. It is stateless and returns JSON responses.

For anything beyond static tokens (SSO, OAuth), put the server behind your gateway or wrap
`create_http_app()` with your own middleware. The server only reads the knowledge base folder and
the SQLite file, so mount both read-only.

### Docker

```bash
docker build -t gamedevkb .
docker run --rm -p 8000:8000 -v /srv/kb:/kb:ro -e GDKB_TOKENS=change-me gamedevkb
```

## Hot reload

The service checks a fingerprint of the knowledge base files at most every 10 seconds, on request.
When files change it builds a new snapshot in the request thread and swaps it in atomically. If the
new files cannot be parsed, the previous snapshot keeps serving and `kb_status.last_reload_error`
explains why. A typical update flow is `git pull` on the server (or a sidecar) followed by an
optional `POST /admin/reload`.

## Audit log

With `--audit-log`, each call appends a JSON line:

```json
{"ts": "2026-01-01T10:00:00Z", "tool": "kb_search", "query_hash": "9f2c4e1a7b3d08c1", "query_len": 14,
 "effective_domain": "client", "confidence": "low", "top_route": "client-net", "error": null, "latency_ms": 1.4}
```

`query_hash` is an HMAC-SHA256 digest keyed with `GDKB_AUDIT_SALT` (or a random key generated at
process start), so short questions cannot be reversed with a dictionary while identical questions in
the same process still group together. Query text, tokens and identities are never logged.
