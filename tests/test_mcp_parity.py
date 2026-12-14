"""MCP-surface parity for ``palinode_blame``'s ``claims`` param.

ADR-010 parity requires the MCP surface to expose — and forward to the API — the
same capabilities as the REST/CLI surfaces. The operations that have a spec
(save, search, ...) get that from ``test_operation_spec.py``, which pins each
MCP schema to its spec and checks every param is forwarded. ``blame`` is pinned
here instead.

Two layers:
  - schema parity: `list_tools()` declares the param (catches a dropped/renamed
    schema field).
  - threading parity: `_dispatch_tool` forwards the param into the query sent
    to the API (catches a typo'd key or a missing forward).

The MCP layer is a thin async httpx wrapper over the REST API, so we mock
`mcp._get` to CAPTURE the forwarded query — no live server needed (mirrors the
timeout tests in test_mcp.py).
"""
from __future__ import annotations

from typing import Any

import pytest

import palinode.mcp as mcp
from palinode.mcp import _dispatch_tool, list_tools


class _FakeResp:
    """Minimal stand-in for an httpx.Response — only what the dispatch reads."""

    status_code = 200

    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def json(self) -> dict[str, Any]:
        return self._payload


# ── schema parity: the param is declared on the tool ─────────────────────────

@pytest.mark.asyncio
async def test_blame_schema_declares_claims():
    tools = {t.name: t for t in await list_tools()}
    props = tools["palinode_blame"].input_schema["properties"]
    assert "claims" in props, "palinode_blame schema dropped claims"
    assert props["claims"].get("type") == "boolean"


# ── threading parity: the param reaches the API query ────────────────────────


@pytest.mark.asyncio
async def test_blame_forwards_claims_param(monkeypatch):
    """blame threads claims=true into the GET query and renders the resolution."""
    captured: dict[str, Any] = {}

    async def _fake_get(path, params=None, timeout=30.0):
        captured["path"] = path
        captured["params"] = params or {}
        return _FakeResp({"blame": "blame text", "claims": []})

    monkeypatch.setattr(mcp, "_get", _fake_get)
    result = await _dispatch_tool("palinode_blame", {
        "file_path": "decisions/x.md",
        "claims": True,
    })
    assert captured["params"].get("claims") == "true"
    rendered = result[0].text
    assert "blame text" in rendered
    assert "Claims:" in rendered


@pytest.mark.asyncio
async def test_blame_omits_claims_param_by_default(monkeypatch):
    captured: dict[str, Any] = {}

    async def _fake_get(path, params=None, timeout=30.0):
        captured["params"] = params or {}
        return _FakeResp({"blame": "blame text"})

    monkeypatch.setattr(mcp, "_get", _fake_get)
    await _dispatch_tool("palinode_blame", {"file_path": "decisions/x.md"})
    assert "claims" not in captured["params"]


@pytest.mark.asyncio
async def test_blame_sessions_combines_with_claims_and_search(monkeypatch):
    captured = {}

    async def fake_get(path, params=None, timeout=30.0):
        captured.update(params or {})
        return _FakeResp({"blame": "blame text", "claims": [], "sessions": {
            "sessions": [], "deliveries_without_session_id": 2,
        }})

    monkeypatch.setattr(mcp, "_get", fake_get)
    result = await _dispatch_tool("palinode_blame", {
        "file_path": "note.md", "sessions": True, "claims": True, "search": "needle",
    })
    assert captured == {"sessions": "true", "claims": "true", "search": "needle"}
    assert "Claims:" in result[0].text
    assert "2 matching deliveries" in result[0].text
