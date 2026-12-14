"""Edges of ``where`` on search: each rule reaches search and the recency listing.

The rules themselves (timestamps as instants, a bare date as a UTC day, which
spellings are dates, whitespace around a date, extreme values, non-scalar values)
are checked exhaustively on the matcher in ``test_where_matcher.py``, against the
front matter as the listing reads it and as the index holds it. Search matches the
index's copy, where a YAML timestamp has become text. This file checks that
``POST /search``, with a query and with an empty one (the recency listing), hands
the matcher that copy, for the same cases and the same store that
``test_where_filter_edges.py`` checks on ``GET /list``: a value written as a YAML
timestamp and one a save wrote as text, a record whose extreme value would raise
in a matcher that did not guard it (the route swallows an error per record, so a
raise would drop it without a word), and several entries that must all hold.

The ``palinode_search`` ``where`` argument goes through the same handling as
``palinode_list``'s, whose full matrix of argument shapes is in
``test_where_filter_edges.py``; here, that search sends what it decodes, in the
request body, and refuses what it cannot decode before any request.

Real SQLite through ``TestClient`` in lexical retrieval mode, so no embedder is
involved. The store is built once per module and only read.
"""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from palinode import mcp
from palinode.api import server
from tests.test_where_filter_edges import (
    _KEYWORD,
    CASES,
    build_store,
    mismatches,
    point_config_at,
)

_SURFACES = ["search", "recent"]


@pytest.fixture(scope="module")
def edge_store(tmp_path_factory):
    root = tmp_path_factory.mktemp("search-where-edges")
    return root, build_store(root)


@pytest.fixture()
def api(edge_store, monkeypatch):
    point_config_at(edge_store[0], monkeypatch)
    server._rate_counters.clear()
    with TestClient(server.app, raise_server_exceptions=False) as client:
        yield client
    server._rate_counters.clear()


def _found(api, surface: str, entries: tuple[str, ...]) -> list[str]:
    """The paths the ``where`` entries select together on *surface*, asserting a 200."""
    query = _KEYWORD if surface == "search" else ""
    body = {"query": query, "limit": 100, "threshold": 0.0}
    if entries:
        body["where"] = list(entries)
    response = api.post("/search", json=body)
    assert response.status_code == 200, f"{surface} {entries!r}: {response.text}"
    payload = response.json()
    rows = payload["results"] if isinstance(payload, dict) else payload
    return [row["rel_path"] for row in rows]


@pytest.mark.parametrize("surface", _SURFACES)
@pytest.mark.parametrize("rule", CASES)
def test_search_selects_what_the_matcher_selects(api, edge_store, surface, rule):
    """Each rule holds on search and the recency listing: kills a search that reads
    a value other than the index's copy, drops a record whose value would raise,
    or joins entries by ``or``."""
    wrong = mismatches(lambda entries: _found(api, surface, entries), edge_store[1], rule)

    assert not wrong, "\n".join(wrong)


@pytest.mark.parametrize("surface", _SURFACES)
def test_the_store_holds_every_record(api, edge_store, surface):
    """A guard for the test above: a record that failed to index, or a limit that
    cut the answer short, would make an empty expectation pass."""
    paths = edge_store[1]

    assert set(paths.values()) <= set(_found(api, surface, ()))


# ── the MCP argument ────────────────────────────────────────────────────────

class _Recorder:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(200, json=[])


@pytest.fixture()
def wire(monkeypatch) -> _Recorder:
    recorder = _Recorder()
    monkeypatch.setattr(mcp, "_http_transport", httpx.MockTransport(recorder.handle))
    monkeypatch.setattr(mcp, "_http_client", None)
    monkeypatch.setattr(mcp, "_http_client_loop", None)
    return recorder


def _search_with(where) -> str:
    arguments = {"query": _KEYWORD, "where": where}
    return asyncio.run(mcp._dispatch_tool("palinode_search", arguments))[0].text


def _sent_where(wire: _Recorder) -> list[str]:
    return json.loads(wire.requests[-1].content).get("where", [])


@pytest.mark.parametrize(
    "where, sent",
    [
        ("status=open", ["status=open"]),
        ('["status=open", "kind=note"]', ["status=open", "kind=note"]),
    ],
    ids=["bare-string", "json-array"],
)
def test_search_sends_the_decoded_entries_in_the_body(wire, where, sent):
    """Kills the bare string being iterated into characters, or ``coerce_str_array``
    being dropped from search's where argument."""
    _search_with(where)

    assert _sent_where(wire) == sent


@pytest.mark.parametrize("empty", [None, "[]"], ids=["none", "json"])
def test_search_sends_no_filter_for_an_empty_where(wire, empty):
    """Kills an empty argument being sent, which would change the request key."""
    _search_with(empty)

    assert len(wire.requests) == 1
    assert _sent_where(wire) == []


@pytest.mark.parametrize(
    "where",
    [{"status": "open"}, '["status"]', ["status=open", 123]],
    ids=["object", "json-array-bare-key", "non-string-item"],
)
def test_search_refuses_a_where_it_cannot_decode_before_any_request(wire, where):
    """Kills search skipping the list check, the entry check or the item check."""
    text = _search_with(where)

    assert text.startswith("Error:")
    assert wire.requests == []
