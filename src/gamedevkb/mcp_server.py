"""Read-only MCP server exposing the knowledge base to AI agents.

Tools:

* ``kb_search``      - question / path / symbol -> sections + exact source line ranges + decision
* ``kb_read``        - read a page or one section
* ``kb_table_query`` - query merged config tables (rows, ids, enums)
* ``kb_status``      - knowledge base freshness and coverage

Transports: ``stdio`` for local agents and Streamable HTTP for a shared team server
(optional bearer-token auth, ``/healthz``, ``/admin/reload``, JSONL audit log).
Requires the ``mcp`` extra: ``pip install "gamedevkb[mcp]"``.
"""

# No ``from __future__ import annotations`` here: FastMCP evaluates tool signatures, and the
# parameter descriptions reference values computed at runtime (the configured domain names).

import hashlib
import hmac
import json
import os
import pathlib
import secrets
import threading
import time
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field

from .config import KbConfig, load_config
from .router import read_page, search
from .tables.query import TableStore, TableStoreUnavailable
from .wiki import Snapshot, build_snapshot, compute_fingerprint

__all__ = ["KnowledgeBaseService", "create_http_app", "create_server", "serve"]

SERVER_INSTRUCTIONS = """Read-only map of a game project's code base and config data. Treat it as a guide; the source is the truth.
1. When you do not yet know which module, file or system a question belongs to (team shorthand included),
   ask kb_search, then confirm in the cited code_refs line ranges.
2. For numbers, rows, ids or enums from config tables, use kb_table_query.
3. If you already have the exact file and line, read the code instead.
4. A "low" confidence result means: leave the knowledge base out of this question and search the repository."""


class KnowledgeBaseService:
    """Holds the current immutable snapshot and reloads it when files change."""

    def __init__(self, kb_path: pathlib.Path | str | None = None, reload_interval: float = 10.0) -> None:
        self.kb_path = kb_path
        self.reload_interval = reload_interval
        self._lock = threading.Lock()
        self.config: KbConfig = load_config(kb_path)
        self.snapshot: Snapshot = build_snapshot(self.config)
        self.tables = TableStore(self.config.tables_db)
        self._last_check = time.monotonic()
        self.reloads = 0
        self.last_error = ""

    def current(self) -> Snapshot:
        self.maybe_reload()
        return self.snapshot

    def maybe_reload(self, force: bool = False) -> bool:
        now = time.monotonic()
        if not force and now - self._last_check < self.reload_interval:
            return False
        with self._lock:
            self._last_check = now
            try:
                if not force and compute_fingerprint(self.config.root) == self.snapshot.fingerprint:
                    return False
                config = load_config(self.kb_path or self.config.root)
                snapshot = build_snapshot(config)
            except Exception as exc:  # keep serving the previous snapshot
                self.last_error = f"{type(exc).__name__}: {exc}"
                return False
            self.config, self.snapshot = config, snapshot
            self.tables = TableStore(config.tables_db)
            self.reloads += 1
            self.last_error = ""
            return True

    def status(self) -> dict[str, Any]:
        snap = self.snapshot
        domains = {}
        for name, dom in snap.config.domains.items():
            index = snap.indexes.get(name)
            domains[name] = {
                "kind": dom.kind,
                "description": dom.description,
                "pages": sum(1 for p in snap.pages.values() if p.domain == name and not p.is_index),
                "claims": len(index.claims) if index else 0,
                "source_commit": index.source_commit if index else "",
                "index_built_at": index.built_at if index else "",
            }
        tables: dict[str, Any] = {"available": self.tables.available}
        if self.tables.available:
            try:
                tables.update(self.tables.meta())
            except TableStoreUnavailable as exc:
                tables["error"] = str(exc)
        return {
            "name": snap.config.name,
            "fingerprint": snap.fingerprint,
            "loaded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(snap.loaded_at)),
            "routes": len(snap.routes),
            "flows": len(snap.flows),
            "domains": domains,
            "tables": tables,
            "reloads": self.reloads,
            "last_reload_error": self.last_error or None,
            "warnings": snap.warnings[:20],
        }


class AuditLog:
    """Privacy-preserving JSONL audit log: keyed query hashes and lengths, never query text or tokens.

    Hashes are HMAC-SHA256 with ``$GDKB_AUDIT_SALT`` (or a random per-process key when unset), so
    short queries cannot be recovered from the log with a dictionary of common questions.
    """

    def __init__(self, path: pathlib.Path | None, salt: str | None = None) -> None:
        self.path = path
        self._lock = threading.Lock()
        key = salt if salt is not None else os.environ.get("GDKB_AUDIT_SALT", "")
        self._key = key.encode("utf-8") if key else secrets.token_bytes(32)

    def write(self, tool: str, query: str, payload: dict[str, Any], latency_ms: float) -> None:
        if self.path is None:
            return
        record = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "tool": tool,
            "query_hash": hmac.new(self._key, query.encode("utf-8"), hashlib.sha256).hexdigest()[:16] if query else "",
            "query_len": len(query),
            "effective_domain": payload.get("effective_domain"),
            "confidence": payload.get("confidence"),
            "top_route": (payload.get("matched_routes") or [{}])[0].get("id") if payload.get("matched_routes") else None,
            "error": payload.get("error"),
            "latency_ms": round(latency_ms, 2),
        }
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def create_server(
    service: KnowledgeBaseService,
    *,
    audit: AuditLog | None = None,
    host: str = "127.0.0.1",
    port: int = 8000,
    path: str = "/mcp",
) -> Any:
    audit = audit or AuditLog(None)
    read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
    domain_names = ", ".join(service.config.domains)
    allowed_hosts = [h.strip() for h in os.environ.get("GDKB_ALLOWED_HOSTS", "").split(",") if h.strip()]
    security = (
        TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=allowed_hosts, allowed_origins=[])
        if allowed_hosts
        else None
    )
    mcp = FastMCP(
        name=f"gamedevkb-{service.config.name}",
        instructions=SERVER_INSTRUCTIONS,
        host=host,
        port=port,
        streamable_http_path=path,
        stateless_http=True,
        json_response=True,
        transport_security=security,
    )

    @mcp.tool(
        annotations=read_only,
        description=(
            "Search the game project knowledge base with a natural-language question (Chinese or English), "
            "a source path or a symbol. Returns confidence, next_action, matched routes, exact source line "
            f"ranges (code_refs) and the best wiki section inline. Domains: auto, all, {domain_names}."
        ),
    )
    def kb_search(
        query: Annotated[str, Field(description="Question, jargon or keywords")] = "",
        domain: Annotated[str, Field(description=f"auto | all | {domain_names}")] = "auto",
        path: Annotated[str, Field(description="Optional source file or directory already in context")] = "",
        symbol: Annotated[str, Field(description="Optional class / function / file stem")] = "",
        limit: Annotated[int, Field(ge=1, le=10)] = 5,
        include_section: Annotated[bool, Field(description="Inline the best section body")] = True,
    ) -> dict[str, Any]:
        started = time.perf_counter()
        payload = search(service.current(), query, domain=domain, path=path, symbol=symbol, limit=limit, max_refs=limit, include_section=include_section)
        audit.write("kb_search", query or path or symbol, payload, (time.perf_counter() - started) * 1000)
        return payload

    @mcp.tool(annotations=read_only, description="Read a knowledge base page, or one section of it by anchor or heading.")
    def kb_read(
        page: Annotated[str, Field(description="Page key, e.g. client/ui/ui-framework.md (a '#anchor' suffix is accepted)")],
        section: Annotated[str, Field(description="Optional section anchor or heading")] = "",
    ) -> dict[str, Any]:
        started = time.perf_counter()
        payload = read_page(service.current(), page, section)
        audit.write("kb_read", page, payload, (time.perf_counter() - started) * 1000)
        return payload

    @mcp.tool(
        annotations=read_only,
        description=(
            "Query merged config tables (base + append/override layers). Use one mode: find_id (which tables define or "
            "reference an id), search (keyword in any row), enum, table+pk (one row), table+where "
            "(e.g. 'Name~beacon; Level>=10'), table alone (schema), or nothing (list tables)."
        ),
    )
    def kb_table_query(
        table: str = "",
        pk: str = "",
        where: str = "",
        columns: Annotated[str, Field(description="Comma separated column names to return")] = "",
        find_id: str = "",
        search: str = "",
        enum: str = "",
        limit: Annotated[int, Field(ge=1, le=200)] = 20,
    ) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            payload = service.tables.query(table=table, pk=pk, where=where, columns=columns, find_id=find_id, search=search, enum=enum, limit=limit)
        except TableStoreUnavailable as exc:
            payload = {"error": "table_store_unavailable", "message": str(exc)}
        audit.write("kb_table_query", table or find_id or search or enum, payload, (time.perf_counter() - started) * 1000)
        return payload

    @mcp.tool(annotations=read_only, description="Knowledge base coverage, freshness (source commits) and table database status.")
    def kb_status() -> dict[str, Any]:
        service.maybe_reload()
        return service.status()

    return mcp


class BearerAuthMiddleware:
    """Minimal ASGI bearer-token check. ``/healthz`` stays public."""

    def __init__(self, app: Any, tokens: list[str], public_paths: tuple[str, ...] = ("/healthz",)) -> None:
        self.app = app
        self.tokens = [t.encode() for t in tokens if t]
        self.public_paths = public_paths

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http" or not self.tokens or scope.get("path") in self.public_paths:
            await self.app(scope, receive, send)
            return
        header = dict(scope.get("headers") or []).get(b"authorization", b"")
        token = header[7:].strip() if header[:7].lower() == b"bearer " else b""
        if token and any(hmac.compare_digest(token, t) for t in self.tokens):
            await self.app(scope, receive, send)
            return
        body = b'{"error":"unauthorized"}'
        await send({"type": "http.response.start", "status": 401, "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")]})
        await send({"type": "http.response.body", "body": body})


def _tokens_from_env() -> list[str]:
    tokens = [t.strip() for t in os.environ.get("GDKB_TOKENS", "").split(",") if t.strip()]
    token_file = os.environ.get("GDKB_TOKENS_FILE")
    if token_file and pathlib.Path(token_file).is_file():
        tokens += [t.strip() for t in pathlib.Path(token_file).read_text(encoding="utf-8").splitlines() if t.strip() and not t.startswith("#")]
    return tokens


def create_http_app(
    service: KnowledgeBaseService,
    *,
    audit: AuditLog | None = None,
    host: str = "127.0.0.1",
    port: int = 8000,
    path: str = "/mcp",
    tokens: list[str] | None = None,
    admin_token: str | None = None,
) -> Any:
    from starlette.requests import Request
    from starlette.responses import JSONResponse

    mcp = create_server(service, audit=audit, host=host, port=port, path=path)
    admin = admin_token if admin_token is not None else os.environ.get("GDKB_ADMIN_TOKEN", "")

    @mcp.custom_route("/healthz", methods=["GET"])
    async def healthz(_: Request) -> JSONResponse:
        snap = service.snapshot
        return JSONResponse({"status": "ok", "name": snap.config.name, "fingerprint": snap.fingerprint, "pages": len(snap.pages)})

    @mcp.custom_route("/admin/reload", methods=["POST"])
    async def reload(request: Request) -> JSONResponse:
        given = request.headers.get("x-admin-token", "")
        if not admin or not hmac.compare_digest(given.encode(), admin.encode()):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        changed = service.maybe_reload(force=True)
        return JSONResponse({"reloaded": changed, "error": service.last_error or None, "fingerprint": service.snapshot.fingerprint})

    app = mcp.streamable_http_app()
    auth_tokens = tokens if tokens is not None else _tokens_from_env()
    if auth_tokens:
        app.add_middleware(BearerAuthMiddleware, tokens=auth_tokens)
    return app


def serve(
    kb_path: pathlib.Path | str | None,
    *,
    transport: str = "stdio",
    host: str = "127.0.0.1",
    port: int = 8000,
    path: str = "/mcp",
    audit_log: pathlib.Path | None = None,
) -> None:
    service = KnowledgeBaseService(kb_path)
    audit = AuditLog(audit_log)
    if transport == "stdio":
        create_server(service, audit=audit).run("stdio")
        return
    import uvicorn

    uvicorn.run(create_http_app(service, audit=audit, host=host, port=port, path=path), host=host, port=port, log_level="info")
