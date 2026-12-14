"""Read-only MCP mode: a server for clients that read memory and never write it.

``PALINODE_MCP_READ_ONLY=1`` (or ``mcp_read_only: true``) makes the MCP server
list only the tools annotated read-only and refuse every other tool, even one
called by name. The annotation is the only list, so the last test here holds
it to its word: every tool that claims read-only is called against a real
store, and no memory file may change.

Real API app over ASGI and a real store under ``tmp_path``; no database mocks.
"""
from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from palinode import mcp
from palinode.api import server
from palinode.core import embedder, store
from palinode.core.config import config, parse_read_only_flag


@pytest.fixture
def read_only(monkeypatch):
    monkeypatch.setenv("PALINODE_MCP_READ_ONLY", "1")
    monkeypatch.setenv("PALINODE_MCP_SURFACE", "full")


def _names(tools) -> set[str]:
    return {t.name for t in tools}


def _all_names() -> set[str]:
    return {t.name for t in mcp._all_tools()}


def _write_names() -> set[str]:
    return _all_names() - mcp._read_only_tool_names()


# ── the flag ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("raw,expected", [
    ("1", True), ("true", True), ("ON", True), ("yes", True),
    ("0", False), ("false", False), ("off", False), ("No", False),
    # A typo in a flag whose job is to stop writes turns it on, not off.
    ("tru", True), ("", True), ("enabled", True),
])
def test_the_flag_fails_closed(raw, expected):
    assert parse_read_only_flag(raw) is expected


def test_the_config_value_applies_without_the_env(monkeypatch):
    monkeypatch.delenv("PALINODE_MCP_READ_ONLY", raising=False)
    monkeypatch.setattr(config, "mcp_read_only", True)
    assert mcp._resolve_read_only() is True
    monkeypatch.setattr(config, "mcp_read_only", False)
    assert mcp._resolve_read_only() is False


def test_the_env_overrides_the_config(monkeypatch):
    monkeypatch.setattr(config, "mcp_read_only", True)
    monkeypatch.setenv("PALINODE_MCP_READ_ONLY", "0")
    assert mcp._resolve_read_only() is False


# ── what is listed ──────────────────────────────────────────────────────────


def test_read_only_lists_only_read_only_tools(read_only):
    listed = asyncio.run(mcp.list_tools())
    assert listed, "read-only mode must still serve the read tools"
    assert all(mcp._is_read_only_tool(t) for t in listed)
    names = _names(listed)
    assert {"palinode_search", "palinode_read", "palinode_list", "palinode_session_init"} <= names
    assert not names & {"palinode_save", "palinode_session_end", "palinode_ingest", "palinode_push"}


def test_read_only_narrows_the_core_surface_too(read_only, monkeypatch):
    monkeypatch.setenv("PALINODE_MCP_SURFACE", "core")
    names = _names(asyncio.run(mcp.list_tools()))
    assert names <= mcp.CORE_TOOL_NAMES
    assert names <= mcp._read_only_tool_names()
    assert "palinode_save" not in names


def test_default_mode_lists_the_write_tools(monkeypatch):
    monkeypatch.delenv("PALINODE_MCP_READ_ONLY", raising=False)
    monkeypatch.setattr(config, "mcp_read_only", False)
    monkeypatch.setenv("PALINODE_MCP_SURFACE", "full")
    assert "palinode_save" in _names(asyncio.run(mcp.list_tools()))


# ── what is refused ─────────────────────────────────────────────────────────


@pytest.fixture
def no_network(monkeypatch):
    """Fail the test if a refused tool reaches the API at all."""
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"a refused tool reached the API: {request.method} {request.url}")

    monkeypatch.setattr(mcp, "_http_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(mcp, "_http_client", None)
    monkeypatch.setattr(mcp, "_http_client_loop", None)


@pytest.mark.parametrize("name", sorted(_write_names()))
def test_every_write_tool_is_refused_by_name(read_only, no_network, name):
    async def call():
        try:
            return await mcp._dispatch_tool(name, {})
        finally:
            await mcp._close_http()

    result = asyncio.run(call())
    text = result[0].text
    assert text.startswith("Error: read-only mode:"), text
    assert name in text
    assert mcp._is_error_result(result)


def test_there_are_write_tools_to_refuse():
    # Guards the parametrization above against an empty list.
    assert {"palinode_save", "palinode_session_end", "palinode_rollback"} <= _write_names()


# ── what the client is told ─────────────────────────────────────────────────


def test_read_only_instructions_drop_the_save_contract(read_only):
    text = mcp._instructions_for_client("some-bot")
    assert "read-only" in text
    assert "palinode_save" not in text
    assert "palinode_session_end" not in text
    assert "palinode_search" in text


def test_default_instructions_keep_the_save_contract(monkeypatch):
    monkeypatch.delenv("PALINODE_MCP_READ_ONLY", raising=False)
    monkeypatch.setattr(config, "mcp_read_only", False)
    assert "palinode_save" in mcp._instructions_for_client("some-bot")


# ── the annotation holds: read-only tools write no memory ──────────────────


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "memory_dir", str(tmp_path))
    monkeypatch.setattr(config, "db_path", str(tmp_path / ".palinode.db"))
    monkeypatch.setattr(config.search, "retrieval_mode", "lexical")
    monkeypatch.setattr(config.git, "auto_commit", False)
    monkeypatch.delenv("PALINODE_PROJECT", raising=False)
    monkeypatch.setattr(embedder, "embed", Mock(side_effect=RuntimeError("no model in this test")))
    store.init_db()
    for rel, body in {
        "decisions/orbit-retry.md": "---\ntype: Decision\ntitle: orbit retry\nentities: [project/orbit]\n---\n\nRetry three times. See [[orbit-gone]].\n",
        "insights/house-style.md": "---\ntype: Insight\ntitle: house style\ncore: true\n---\n\nShort sentences.\n",
        "projects/orbit.md": "---\ntype: ProjectSnapshot\ntitle: orbit\nentities: [project/orbit]\n---\n\nLeft off on retries.\n",
    }.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    server._rate_counters.clear()
    with TestClient(server.app, raise_server_exceptions=False):
        monkeypatch.setattr(mcp, "_http_transport", httpx.ASGITransport(app=server.app))
        monkeypatch.setattr(mcp, "_http_client", None)
        monkeypatch.setattr(mcp, "_http_client_loop", None)
        yield tmp_path
    server._rate_counters.clear()


def _memory_snapshot(root: Path) -> dict[str, str]:
    """Every markdown file under the store and its content hash."""
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*.md"))
        if ".git" not in p.parts
    }


def _plausible_arguments(tool) -> dict[str, Any]:
    """Required arguments filled with values that point at the seeded store."""
    schema = tool.input_schema or {}
    props: dict[str, Any] = schema.get("properties", {})
    args: dict[str, Any] = {}
    for key in schema.get("required", []):
        kind = (props.get(key) or {}).get("type")
        if kind == "integer":
            args[key] = 1
        elif kind == "number":
            args[key] = 0.5
        elif kind == "boolean":
            args[key] = False
        elif kind == "array":
            args[key] = ["decisions/orbit-retry.md"]
        elif kind == "object":
            args[key] = {}
        elif "path" in key or key in {"file", "ref", "target"}:
            args[key] = "decisions/orbit-retry.md"
        else:
            args[key] = "orbit"
    return args


def test_no_read_only_tool_changes_a_memory_file(api, read_only):
    before = _memory_snapshot(api)
    called = []
    for tool in mcp._all_tools():
        if not mcp._is_read_only_tool(tool):
            continue

        async def call(t=tool):
            try:
                return await mcp._dispatch_tool(t.name, _plausible_arguments(t))
            finally:
                await mcp._close_http()

        result = asyncio.run(call())
        assert not result[0].text.startswith("Error: read-only mode:"), tool.name
        called.append(tool.name)
    assert "palinode_search" in called and "palinode_read" in called
    assert _memory_snapshot(api) == before


def test_status_reports_the_mode(api, read_only):
    async def call():
        try:
            return await mcp._dispatch_tool("palinode_status", {})
        finally:
            await mcp._close_http()

    assert "MCP mode:       read-only" in asyncio.run(call())[0].text


# ── the read-only instance's own client token ──────────────────────────────


def test_the_client_token_gates_mcp_when_set(monkeypatch):
    monkeypatch.setenv("PALINODE_API_TOKEN", "operator-token")
    monkeypatch.setenv("PALINODE_MCP_CLIENT_TOKEN", "bot-token")
    assert mcp._mcp_gate_token() == "bot-token"
    # The process keeps the API token for its own calls to the API.
    assert mcp._client_headers()["Authorization"] == "Bearer operator-token"


def test_without_a_client_token_the_api_token_gates_mcp(monkeypatch):
    monkeypatch.setenv("PALINODE_API_TOKEN", "operator-token")
    monkeypatch.delenv("PALINODE_MCP_CLIENT_TOKEN", raising=False)
    monkeypatch.delenv("PALINODE_MCP_CLIENT_TOKEN_FILE", raising=False)
    assert mcp._mcp_gate_token() == "operator-token"


def test_an_unreadable_client_token_file_refuses_to_start(monkeypatch, tmp_path):
    monkeypatch.setenv("PALINODE_API_TOKEN", "operator-token")
    monkeypatch.delenv("PALINODE_MCP_CLIENT_TOKEN", raising=False)
    monkeypatch.setenv("PALINODE_MCP_CLIENT_TOKEN_FILE", str(tmp_path / "missing"))
    # Falling back to the API token would hand the bot's door the operator's key.
    with pytest.raises(SystemExit):
        mcp._mcp_gate_token()


def test_the_operator_token_does_not_open_a_bot_instance(monkeypatch):
    app = mcp._build_mcp_http_app("bot-token")
    with TestClient(app) as client:
        refused = client.post("/mcp/", headers={"Authorization": "Bearer operator-token"}, json={})
        assert refused.status_code == 401
        admitted = client.post("/mcp/", headers={"Authorization": "Bearer bot-token"}, json={})
        assert admitted.status_code != 401


# ── the core surface is enforced, not only advertised ──────────────────────


@pytest.fixture
def core_only(monkeypatch):
    monkeypatch.setenv("PALINODE_MCP_SURFACE", "core")
    monkeypatch.delenv("PALINODE_MCP_READ_ONLY", raising=False)
    monkeypatch.setattr(config, "mcp_read_only", False)


@pytest.mark.parametrize("name", sorted(_all_names() - mcp.CORE_TOOL_NAMES))
def test_core_refuses_every_full_surface_tool_by_name(core_only, no_network, name):
    async def call():
        try:
            return await mcp._dispatch_tool(name, {})
        finally:
            await mcp._close_http()

    result = asyncio.run(call())
    text = result[0].text
    assert text.startswith("Error: ") and "tool surface (core)" in text, text
    assert name in text
    assert mcp._is_error_result(result)


def test_core_still_runs_its_own_tools(api, core_only):
    async def call():
        try:
            return await mcp._dispatch_tool("palinode_search", {"query": "retry"})
        finally:
            await mcp._close_http()

    assert not asyncio.run(call())[0].text.startswith("Error: ")


def test_full_runs_a_full_surface_tool(api, monkeypatch):
    monkeypatch.setenv("PALINODE_MCP_SURFACE", "full")
    monkeypatch.delenv("PALINODE_MCP_READ_ONLY", raising=False)
    monkeypatch.setattr(config, "mcp_read_only", False)

    async def call():
        try:
            return await mcp._dispatch_tool("palinode_lint", {})
        finally:
            await mcp._close_http()

    assert "tool surface" not in asyncio.run(call())[0].text
