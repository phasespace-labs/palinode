"""A credential value is refused on every surface of ``save`` and ``session_end``.

The rule lives on the shared write path (``core/save.py`` and the session-end
route); the capability-level cases are in ``test_credentials_save.py``. This
file drives each first-party surface through its real entry point, with the MCP
and CLI HTTP hops answered by the real API in-process, and checks on each:

* a save or session-end holding a value is refused with the server's reason,
  naming the kind and position, and nothing is written;
* the reply never contains the value.

The plugin is a REST adapter whose half is in
``plugin/test/credential-refusal.test.ts``: it passes the server's refusal on.

Real SQLite under ``tmp_path``; lexical retrieval, so no model is contacted.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from unittest.mock import Mock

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
from tests.test_credentials import SAMPLES

SAVE = parity.by_name("save")
SESSION_END = parity.by_name("session_end")
TOKEN = SAMPLES[5][1]
REASON = "credential value refused: {field}: a GitHub token at line 1, column 12."


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "memory_dir", str(tmp_path))
    monkeypatch.setattr(config, "db_path", str(tmp_path / ".palinode.db"))
    monkeypatch.setattr(config.search, "retrieval_mode", "lexical")
    monkeypatch.setattr(config.git, "auto_commit", False)
    monkeypatch.delenv("PALINODE_SOURCE", raising=False)
    monkeypatch.setattr(embedder, "embed", Mock(side_effect=AssertionError("a model was contacted")))
    store.init_db()
    server._rate_counters.clear()
    with TestClient(server.app, raise_server_exceptions=False) as test_client:
        yield test_client
    server._rate_counters.clear()


def _mcp(app: TestClient, monkeypatch, tool: str, args: dict) -> str:
    monkeypatch.setattr(mcp, "_http_transport", httpx.ASGITransport(app=app.app))
    monkeypatch.setattr(mcp, "_http_client", None)
    monkeypatch.setattr(mcp, "_http_client_loop", None)

    async def call():
        try:
            return await mcp._dispatch_tool(tool, args)
        finally:
            await mcp._close_http()

    return asyncio.run(call())[0].text


def _cli(app: TestClient, monkeypatch, argv: list[str]) -> tuple[bool, str]:
    monkeypatch.setattr(api_client, "client", _cli_http_client(app))
    result = CliRunner().invoke(cli_main, argv)
    return result.exit_code == 0, " ".join(result.output.split())


# ── save ─────────────────────────────────────────────────────────────────────


def _save_api(app, monkeypatch, content):
    method, path = SAVE.api_endpoint
    response = app.request(method, path, json={"content": content, "type": "Insight", "slug": "n"})
    return response.status_code == 200, str(response.json().get("detail"))


def _save_mcp(app, monkeypatch, content):
    text = _mcp(app, monkeypatch, SAVE.mcp_tool, {"content": content, "type": "Insight", "slug": "n"})
    return not text.startswith("Save failed"), text


def _save_cli(app, monkeypatch, content):
    return _cli(app, monkeypatch, [
        SAVE.cli_command, content, "--type", "Insight", "--slug", "n", "--format", "text",
    ])


SAVE_SURFACES: dict[str, Callable[..., tuple[bool, str]]] = {
    "api": _save_api, "mcp": _save_mcp, "cli": _save_cli,
}


def test_every_first_party_save_surface_is_driven():
    assert set(SAVE_SURFACES) | {"plugin"} == set(parity.required_surfaces(SAVE))


@pytest.mark.parametrize("surface", SAVE_SURFACES)
def test_a_save_holding_a_credential_is_refused_on_every_surface(surface, app, monkeypatch, tmp_path):
    ok, reply = SAVE_SURFACES[surface](app, monkeypatch, f"The token: {TOKEN} was used.")

    assert not ok
    assert REASON.format(field="content") in reply
    assert "Nothing was written." in reply
    assert TOKEN not in reply
    assert list(tmp_path.rglob("*.md")) == []


@pytest.mark.parametrize("surface", SAVE_SURFACES)
def test_a_save_without_one_is_written_on_every_surface(surface, app, monkeypatch, tmp_path):
    ok, reply = SAVE_SURFACES[surface](app, monkeypatch, "The token lives in the vault.")
    assert ok, reply
    assert (tmp_path / "insights" / "n.md").exists()


# ── session-end ──────────────────────────────────────────────────────────────


def _end_api(app, monkeypatch, summary):
    method, path = SESSION_END.api_endpoint
    response = app.request(method, path, json={"summary": summary, "decisions": [], "blockers": []})
    return response.status_code == 200, str(response.json().get("detail"))


def _end_mcp(app, monkeypatch, summary):
    text = _mcp(app, monkeypatch, SESSION_END.mcp_tool,
                {"summary": summary, "decisions": [], "blockers": []})
    return not text.startswith("Session-end failed"), text


def _end_cli(app, monkeypatch, summary):
    return _cli(app, monkeypatch, [SESSION_END.cli_command, summary])


END_SURFACES: dict[str, Callable[..., tuple[bool, str]]] = {
    "api": _end_api, "mcp": _end_mcp, "cli": _end_cli,
}


def test_every_first_party_session_end_surface_is_driven():
    # The plugin calls /session-end only as an automatic capture, which is
    # redacted rather than refused (test_credentials_save.py).
    assert set(END_SURFACES) <= set(parity.required_surfaces(SESSION_END))


@pytest.mark.parametrize("surface", END_SURFACES)
def test_a_session_end_holding_a_credential_is_refused_on_every_surface(
    surface, app, monkeypatch, tmp_path,
):
    ok, reply = END_SURFACES[surface](app, monkeypatch, f"The token: {TOKEN} was used.")

    assert not ok
    assert REASON.format(field="summary") in reply
    assert TOKEN not in reply
    assert list(tmp_path.rglob("*.md")) == []
