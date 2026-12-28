from __future__ import annotations

import asyncio
import json
import pathlib
from typing import Any

import pytest

pytest.importorskip("mcp")

from starlette.testclient import TestClient

from gamedevkb.mcp_server import AuditLog, KnowledgeBaseService, create_http_app, create_server

from .conftest import UNITY_EXAMPLE


def _payload(result: Any) -> dict[str, Any]:
    """FastMCP.call_tool returns (content, structured) or content blocks depending on version."""
    if isinstance(result, tuple):
        result = result[1] if isinstance(result[1], dict) else result[0]
    if isinstance(result, dict):
        return result.get("result", result)
    return json.loads(result[0].text)


@pytest.fixture()
def service(unity_copy: pathlib.Path) -> KnowledgeBaseService:
    return KnowledgeBaseService(unity_copy / "kb", reload_interval=0)


def test_tools_over_mcp(service: KnowledgeBaseService, tmp_path: pathlib.Path) -> None:
    audit = tmp_path / "audit.jsonl"
    mcp = create_server(service, audit=AuditLog(audit))

    async def run() -> None:
        names = {t.name for t in await mcp.list_tools()}
        assert names == {"kb_search", "kb_read", "kb_table_query", "kb_status"}
        found = _payload(await mcp.call_tool("kb_search", {"query": "顶号逻辑"}))
        assert found["effective_domain"] == "server" and found["confidence"] in ("high", "medium")
        page = _payload(await mcp.call_tool("kb_read", {"page": "server/gateway/login.md", "section": "resume-after-disconnect-会话恢复"}))
        assert "ResumeAsync" in page["content"]
        tables = _payload(await mcp.call_tool("kb_table_query", {"table": "ItemDef"}))
        assert tables["error"] == "table_store_unavailable"
        status = _payload(await mcp.call_tool("kb_status", {}))
        assert status["domains"]["client"]["pages"] == 7

    asyncio.run(run())
    lines = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
    assert lines[0]["tool"] == "kb_search" and "query" not in lines[0] and lines[0]["query_len"] == 4
    assert len(lines[0]["query_hash"]) == 16


def test_hot_reload_keeps_serving(service: KnowledgeBaseService, unity_copy: pathlib.Path) -> None:
    before = service.snapshot.fingerprint
    page = unity_copy / "kb" / "client" / "quickstart.md"
    page.write_text(page.read_text(encoding="utf-8") + "\n## Added\n\nNew section about warp drives.\n", encoding="utf-8")
    assert service.maybe_reload(force=True)
    assert service.snapshot.fingerprint != before
    (unity_copy / "kb" / "kb.yaml").write_text("domains: 3\n", encoding="utf-8")
    assert not service.maybe_reload(force=True)
    assert service.last_error and service.snapshot.pages


def test_http_auth_and_health(service: KnowledgeBaseService, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GDKB_ALLOWED_HOSTS", "testserver")
    app = create_http_app(service, tokens=["secret-token"], admin_token="admin")
    with TestClient(app) as client:
        assert client.get("/healthz").json()["status"] == "ok"
        headers = {"accept": "application/json, text/event-stream", "content-type": "application/json"}
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        assert client.post("/mcp", json=body, headers=headers).status_code == 401
        ok = client.post("/mcp", json=body, headers={**headers, "authorization": "Bearer secret-token"})
        assert ok.status_code == 200
        assert "kb_search" in ok.text
        assert client.post("/admin/reload", headers={"authorization": "Bearer secret-token"}).status_code == 403
        reload = client.post("/admin/reload", headers={"authorization": "Bearer secret-token", "x-admin-token": "admin"})
        assert reload.status_code == 200


def test_unity_example_path() -> None:
    assert (UNITY_EXAMPLE / "kb" / "kb.yaml").is_file()
