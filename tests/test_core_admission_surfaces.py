"""Core admission holds on every surface of ``save``: REST, MCP and the CLI.

The rules live in the save path the surfaces share (``core/save.py``); the
capability-level cases are in ``test_core_admission.py``. This file drives each
first-party surface the parity registry names for ``save`` through its real
entry point, with the MCP and CLI HTTP hops answered by the real API in-process,
and checks the same three outcomes on each:

* a core save without ``expires_at`` is stamped, and the surface's reply says so;
* an oversized core body is refused with the remediation, and nothing is written;
* a core ``ProjectSnapshot`` is refused, and a ``core: false`` demotion is not.

The plugin is a REST adapter (ADR-019) whose half is in
``plugin/test/core-admission.test.ts``: it forwards the call unchanged, so what
it owes is passing the server's refusal and stamp on, which is what that file pins.

Real SQLite under ``tmp_path``; lexical retrieval, so no model is contacted.
"""
from __future__ import annotations

import asyncio
import os
from collections.abc import Callable
from unittest.mock import Mock

import frontmatter
import httpx
import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from palinode import mcp
from palinode.api import server
from palinode.cli import main as cli_main
from palinode.cli._api import api_client
from palinode.core import embedder, parity, store
from palinode.core.config import config
from palinode.core.lint import CORE_GIST_REMEDIATION

GIST_LIMIT = 300
SAVE = parity.by_name("save")


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "memory_dir", str(tmp_path))
    monkeypatch.setattr(config, "db_path", str(tmp_path / ".palinode.db"))
    monkeypatch.setattr(config.search, "retrieval_mode", "lexical")
    monkeypatch.setattr(config.git, "auto_commit", False)
    monkeypatch.setattr(config.context, "core_gist_max_chars", GIST_LIMIT)
    monkeypatch.setattr(config.context, "core_default_ttl_days", 180)
    monkeypatch.delenv("PALINODE_SOURCE", raising=False)
    no_model = Mock(side_effect=AssertionError("a model was contacted"))
    monkeypatch.setattr(embedder, "embed", no_model)
    store.init_db()
    server._rate_counters.clear()
    with TestClient(server.app, raise_server_exceptions=False) as test_client:
        yield test_client
    server._rate_counters.clear()


def _cli_http_client(test_client: TestClient) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        reply = test_client.request(
            request.method,
            request.url.raw_path.decode("ascii"),
            content=request.content,
            headers=dict(request.headers),
        )
        return httpx.Response(
            status_code=reply.status_code,
            headers=reply.headers.multi_items(),
            content=reply.content,
            request=request,
        )

    return httpx.Client(transport=httpx.MockTransport(handler), base_url="http://testserver")


# ── one driver per surface: (args) -> (ok, reply text) ──────────────────────


def _via_api(app: TestClient, monkeypatch, args: dict) -> tuple[bool, str]:
    method, path = SAVE.api_endpoint
    response = app.request(method, path, json=args)
    if response.status_code == 200:
        body = response.json()
        return True, str(body.get("core_expires_at_stamped") or "")
    return False, str(response.json().get("detail"))


def _via_mcp(app: TestClient, monkeypatch, args: dict) -> tuple[bool, str]:
    monkeypatch.setattr(mcp, "_http_transport", httpx.ASGITransport(app=app.app))
    monkeypatch.setattr(mcp, "_http_client", None)
    monkeypatch.setattr(mcp, "_http_client_loop", None)

    async def call():
        try:
            return await mcp._dispatch_tool(SAVE.mcp_tool, args)
        finally:
            await mcp._close_http()

    text = asyncio.run(call())[0].text
    return not text.startswith("Save failed"), text


def _via_cli(app: TestClient, monkeypatch, args: dict) -> tuple[bool, str]:
    monkeypatch.setattr(api_client, "client", _cli_http_client(app))
    argv = [SAVE.cli_command, args["content"], "--type", args["type"], "--format", "text"]
    if "slug" in args:
        argv += ["--slug", args["slug"]]
    if args.get("core") is True:
        argv.append("--core")
    elif args.get("core") is False:
        argv.append("--no-core")
    result = CliRunner().invoke(cli_main, argv)
    return result.exit_code == 0, " ".join(result.output.split())


SURFACES: dict[str, Callable[..., tuple[bool, str]]] = {
    "api": _via_api,
    "mcp": _via_mcp,
    "cli": _via_cli,
}


def test_every_first_party_save_surface_is_driven():
    """The drivers cover the surfaces the registry requires of ``save``, minus
    the plugin, whose half is the TypeScript test named in the docstring."""
    assert set(SURFACES) | {"plugin"} == set(parity.required_surfaces(SAVE))


@pytest.mark.parametrize("surface", SURFACES)
def test_a_core_save_without_expires_at_is_stamped_and_the_reply_says_so(
    surface, app, monkeypatch,
):
    ok, reply = SURFACES[surface](app, monkeypatch, {
        "content": "The gist. Detail: insights/full.md", "type": "Insight",
        "slug": f"stamp-{surface}", "core": True,
    })

    assert ok, reply
    meta = frontmatter.load(f"{config.memory_dir}/insights/stamp-{surface}.md").metadata
    assert meta["expires_at"]
    assert meta["expires_at"] in reply


@pytest.mark.parametrize("surface", SURFACES)
def test_an_oversized_core_body_is_refused_and_nothing_written(surface, app, monkeypatch):
    ok, reply = SURFACES[surface](app, monkeypatch, {
        "content": "x" * (GIST_LIMIT + 1), "type": "Decision",
        "slug": f"big-{surface}", "core": True,
    })

    assert not ok
    assert CORE_GIST_REMEDIATION in reply
    assert not os.path.exists(os.path.join(config.memory_dir, "decisions"))


@pytest.mark.parametrize("surface", SURFACES)
def test_a_core_project_snapshot_is_refused(surface, app, monkeypatch):
    ok, reply = SURFACES[surface](app, monkeypatch, {
        "content": "Today: shipped it.", "type": "ProjectSnapshot",
        "slug": f"snap-{surface}", "core": True,
    })

    assert not ok
    assert "ProjectSnapshot" in reply


@pytest.mark.parametrize("surface", SURFACES)
def test_core_false_demotion_always_succeeds(surface, app, monkeypatch):
    ok, reply = SURFACES[surface](app, monkeypatch, {
        "content": "x" * (GIST_LIMIT * 3), "type": "ProjectSnapshot",
        "slug": f"demote-{surface}", "core": False,
    })

    assert ok, reply
    meta = frontmatter.load(f"{config.memory_dir}/projects/demote-{surface}.md").metadata
    assert meta["core"] is False


# ── what an MCP agent is told at the moment of decision ──────────────────────


@pytest.mark.parametrize("variant", ["_SERVER_INSTRUCTIONS", "_SERVER_INSTRUCTIONS_NO_DIGEST"])
def test_the_server_instructions_name_the_three_kinds_that_may_be_core(variant):
    """The rule does not fit the ``core`` param's description under the save
    schema's budget, so it rides in the instructions every client is sent."""
    text = getattr(mcp, variant)
    assert "who the user is and how to work with them" in text
    assert "an active project, as a gist plus a pointer" in text
    assert "a standing rule that changes agent behaviour" in text


def test_the_core_param_points_at_the_instructions():
    [save_tool] = [t for t in mcp._all_tools() if t.name == SAVE.mcp_tool]
    assert "server instructions" in save_tool.input_schema["properties"]["core"]["description"]
