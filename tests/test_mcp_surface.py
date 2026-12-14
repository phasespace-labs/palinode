"""The MCP tool surface: core by default, narrowable per client, never widened.

``core`` is the shipped default. The operator sets an instance's surface
(config or ``PALINODE_MCP_SURFACE``). An HTTP client can ask for a smaller one
with the ``X-Palinode-Surface`` header; a request for a larger one is ignored,
because the surface is enforced at dispatch and a client-chosen widening on a
shared server would undo it.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import httpx
import pytest
from starlette.datastructures import Headers

from palinode import mcp
from palinode.core.config import Config, config


def test_core_is_the_shipped_default():
    assert Config().tool_surface == "core"


def _as_http_client(headers: dict[str, str]):
    """Publish a request context the way the HTTP transport does."""
    ctx = SimpleNamespace(request=SimpleNamespace(headers=Headers(headers)))
    return mcp._request_ctx.set(ctx)


def _listed(headers: dict[str, str] | None) -> set[str]:
    token = _as_http_client(headers) if headers is not None else None
    try:
        return {t.name for t in asyncio.run(mcp.list_tools())}
    finally:
        if token is not None:
            mcp._request_ctx.reset(token)


@pytest.fixture
def instance(monkeypatch):
    def set_surface(surface: str) -> None:
        monkeypatch.setenv("PALINODE_MCP_SURFACE", surface)
    return set_surface


def test_a_client_narrows_a_full_instance_to_core(instance):
    instance("full")
    assert _listed({mcp.SURFACE_HEADER: "core"}) == set(mcp.CORE_TOOL_NAMES)
    assert len(_listed({})) > len(mcp.CORE_TOOL_NAMES)


def test_a_client_cannot_widen_a_core_instance(instance):
    instance("core")
    assert _listed({mcp.SURFACE_HEADER: "full"}) == set(mcp.CORE_TOOL_NAMES)


@pytest.mark.parametrize("value", ["", "everything", "CORE ", "Core"])
def test_header_values(instance, value):
    instance("full")
    narrowed = value.strip().lower() == "core"
    listed = _listed({mcp.SURFACE_HEADER: value})
    assert (listed == set(mcp.CORE_TOOL_NAMES)) is narrowed


def test_stdio_has_no_header_and_gets_the_instance_surface(instance):
    # No request context: the instance's surface, as a stdio client sets it.
    instance("full")
    assert len(_listed(None)) > len(mcp.CORE_TOOL_NAMES)


def test_a_narrowed_client_is_refused_a_full_tool(instance, monkeypatch):
    instance("full")

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("a refused tool reached the API")

    monkeypatch.setattr(mcp, "_http_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(mcp, "_http_client", None)
    monkeypatch.setattr(mcp, "_http_client_loop", None)

    async def call():
        try:
            return await mcp._dispatch_tool("palinode_lint", {})
        finally:
            await mcp._close_http()

    token = _as_http_client({mcp.SURFACE_HEADER: "core"})
    try:
        text = asyncio.run(call())[0].text
    finally:
        mcp._request_ctx.reset(token)
    assert text.startswith("Error: palinode_lint is not on this server's tool surface (core)")


def test_doctor_reports_the_schema_cost_of_each_surface(monkeypatch):
    from palinode.diagnostics.checks.mcp_surface import mcp_tool_surface

    monkeypatch.setattr(config, "tool_surface", "core")
    result = mcp_tool_surface(SimpleNamespace(config=config))
    assert result.passed and result.severity == "info"
    assert "MCP tool surface: core (config), 12 tools" in result.message
    assert "full: " in result.message and "core: " in result.message

    monkeypatch.setenv("PALINODE_MCP_SURFACE", "full")
    assert "MCP tool surface: full (PALINODE_MCP_SURFACE)" in mcp_tool_surface(
        SimpleNamespace(config=config)).message
