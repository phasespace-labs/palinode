"""A placeholder ref is refused on every surface of ``save``: REST, MCP and the CLI.

The rule lives in the save path the surfaces share (``core/save.py``); the
capability-level cases are in ``test_placeholder_refs.py``. This file drives
each first-party surface the parity registry names for ``save`` through its real
entry point, with the MCP and CLI HTTP hops answered by the real API in-process,
and checks the same outcomes on each:

* a save carrying ``project/repo`` is refused with the server's reason, and
  nothing is written;
* a real ref beside a placeholder is refused too, with the placeholder named;
* a save with real refs only is written as before.

The plugin is a REST adapter (ADR-019) whose half is in
``plugin/test/placeholder-refs.test.ts``: it forwards the call unchanged, so
what it owes is passing the server's refusal text on.

Real SQLite under ``tmp_path``; lexical retrieval, so no model is contacted.
"""
from __future__ import annotations

import asyncio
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
from tests.test_core_admission_surfaces import _cli_http_client

SAVE = parity.by_name("save")
REFUSAL = (
    "placeholder entity refused: project/repo names no particular project: "
    "pass the project's own name, as project/<name>, or leave it out. "
    "Nothing was written."
)


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "memory_dir", str(tmp_path))
    monkeypatch.setattr(config, "db_path", str(tmp_path / ".palinode.db"))
    monkeypatch.setattr(config.search, "retrieval_mode", "lexical")
    monkeypatch.setattr(config.git, "auto_commit", False)
    monkeypatch.setattr(config.write, "placeholder_refs", [])
    monkeypatch.delenv("PALINODE_SOURCE", raising=False)
    no_model = Mock(side_effect=AssertionError("a model was contacted"))
    monkeypatch.setattr(embedder, "embed", no_model)
    store.init_db()
    server._rate_counters.clear()
    with TestClient(server.app, raise_server_exceptions=False) as test_client:
        yield test_client
    server._rate_counters.clear()


# ── one driver per surface: (args) -> (ok, reply text) ──────────────────────


def _via_api(app: TestClient, monkeypatch, args: dict) -> tuple[bool, str]:
    method, path = SAVE.api_endpoint
    response = app.request(method, path, json=args)
    if response.status_code == 200:
        return True, ""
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
    argv = [
        SAVE.cli_command, args["content"], "--type", args["type"],
        "--slug", args["slug"], "--format", "text",
    ]
    for entity in args.get("entities", []):
        argv += ["--entity", entity]
    if "project" in args:
        argv += ["--project", args["project"]]
    result = CliRunner().invoke(cli_main, argv)
    return result.exit_code == 0, " ".join(result.output.split())


SURFACES: dict[str, Callable[..., tuple[bool, str]]] = {
    "api": _via_api,
    "mcp": _via_mcp,
    "cli": _via_cli,
}


def test_every_first_party_save_surface_is_driven():
    assert set(SURFACES) | {"plugin"} == set(parity.required_surfaces(SAVE))


@pytest.mark.parametrize("channel", ["entities", "project"])
@pytest.mark.parametrize("surface", SURFACES)
def test_a_save_carrying_project_repo_is_refused_and_nothing_is_written(
    surface, channel, app, monkeypatch, tmp_path,
):
    args = {"content": "A note about the build.", "type": "Insight", "slug": f"note-{surface}"}
    if channel == "entities":
        args["entities"] = ["project/repo"]
    else:
        args["project"] = "repo"

    ok, reply = SURFACES[surface](app, monkeypatch, args)

    assert not ok
    assert REFUSAL in reply
    assert list(tmp_path.rglob("*.md")) == []


@pytest.mark.parametrize("surface", SURFACES)
def test_a_real_ref_beside_a_placeholder_is_refused_with_the_placeholder_named(
    surface, app, monkeypatch, tmp_path,
):
    ok, reply = SURFACES[surface](app, monkeypatch, {
        "content": "A note about the build.", "type": "Insight", "slug": f"mixed-{surface}",
        "entities": ["project/harbor-notes", "project/test"],
    })

    assert not ok
    assert "project/test names no particular project" in reply
    assert list(tmp_path.rglob("*.md")) == []


@pytest.mark.parametrize("surface", SURFACES)
def test_a_save_with_real_refs_only_is_written(surface, app, monkeypatch, tmp_path):
    ok, reply = SURFACES[surface](app, monkeypatch, {
        "content": "A note about the build.", "type": "Insight", "slug": f"real-{surface}",
        "entities": ["project/harbor-notes"],
    })

    assert ok, reply
    meta = frontmatter.load(tmp_path / "insights" / f"real-{surface}.md").metadata
    assert meta["entities"] == ["project/harbor-notes"]
