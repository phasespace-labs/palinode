"""A result list carries one hit per file.

A file with several matching sections used to come back as several hits, each
taking a slot and costing the reader tokens for nothing new. The ranker now
keeps each file's best section, folds the others into it as ``more_sections``
and ``more_section_headings``, and counts files against the limit. The
recency listing does the same in core search. MCP and the CLI render the fold
as ``+N more sections``.

Real SQLite under ``tmp_path`` throughout. The embedder is a deterministic
stand-in returning a fixed query vector, so the hybrid arm runs without a
model; the lexical arm never consults it.
"""
from __future__ import annotations

import asyncio
import math
from collections import Counter

import pytest
from fastapi.testclient import TestClient

import palinode.mcp as mcp
from palinode.api import server
from palinode.core import store
from palinode.core.config import config
from palinode.core.scoring import describe_more_sections
from tests._store_helpers import upsert_chunks

_DIM = 1024
QUERY = "orionledger retention window"

#: The case: an old status file whose three sections all match.
_STATUS = "projects/status-2026-03.md"
_STATUS_SECTIONS = [
    ("retention", "## Retention\nThe orionledger retention window is ninety days for audit exports."),
    ("open-items", "## Open items\nOrionledger retention window review is still open."),
    ("history", "## History\nThe retention window for orionledger was thirty days before March."),
]
_OTHERS = {
    "decisions/orionledger-retention.md":
        "The orionledger retention window was confirmed at ninety days.",
    "insights/retention-sizing.md":
        "Retention window sizing for orionledger is revisited each quarter.",
    "insights/audit-exports.md":
        "Audit exports carry the orionledger retention window in their header.",
    "projects/orionledger.md":
        "Orionledger keeps a retention window per tenant.",
}


def _vec(cosine: float, axis: int) -> list[float]:
    """A unit vector at ``cosine`` to the query vector (axis 0)."""
    v = [0.0] * _DIM
    v[0] = cosine
    v[1 + axis] = math.sqrt(1.0 - cosine * cosine)
    return v


_QUERY_VEC = [1.0] + [0.0] * (_DIM - 1)


def _seed(tmp_path) -> None:
    chunks = []
    for i, (section, body) in enumerate(_STATUS_SECTIONS):
        chunks.append({
            "id": f"status-{section}", "file_path": _STATUS, "section_id": section,
            "category": "projects", "content": body, "metadata": {},
            "embedding": _vec(0.99 - i * 0.005, i),
        })
    for j, (path, body) in enumerate(_OTHERS.items()):
        chunks.append({
            "id": path.rsplit("/", 1)[1].removesuffix(".md"), "file_path": path,
            "section_id": "root", "category": path.split("/", 1)[0], "content": body,
            "metadata": {}, "embedding": _vec(0.97 - j * 0.005, 10 + j),
        })
    upsert_chunks(chunks, skip_unchanged=False)
    for path in [_STATUS, *_OTHERS]:
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("placeholder\n", encoding="utf-8")


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "memory_dir", str(tmp_path))
    monkeypatch.setattr(config, "db_path", str(tmp_path / ".palinode.db"))
    monkeypatch.setattr(config.git, "auto_commit", False)
    monkeypatch.setattr("palinode.core.embedder.embed", lambda _text: list(_QUERY_VEC))
    store.init_db()
    _seed(tmp_path)
    server._rate_counters.clear()
    with TestClient(server.app, raise_server_exceptions=False) as client:
        yield client


@pytest.fixture(params=["lexical", "hybrid"])
def mode(request, monkeypatch):
    monkeypatch.setattr(config.search, "retrieval_mode", request.param)
    return request.param


def _search(client, **body) -> list[dict]:
    body.setdefault("query", QUERY)
    body.setdefault("threshold", 0.0)
    response = client.post("/search", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def _paths(rows: list[dict]) -> list[str]:
    return [r["file_path"] for r in rows]


def _no_file_twice(rows: list[dict]) -> None:
    counts = Counter(_paths(rows))
    assert all(n == 1 for n in counts.values()), counts


class TestOneHitPerFile:
    @pytest.mark.parametrize("limit", [1, 2, 3, 5, 15])
    def test_no_file_appears_twice_at_any_limit(self, api, mode, limit):
        rows = _search(api, limit=limit)
        assert rows
        _no_file_twice(rows)

    def test_the_limit_counts_files(self, api, mode):
        rows = _search(api, limit=3)
        assert len(rows) == 3
        assert len(set(_paths(rows))) == 3

    def test_the_best_section_and_its_score_are_kept(self, api, mode, monkeypatch):
        folded = {r["file_path"]: r for r in _search(api, limit=15)}[_STATUS]
        monkeypatch.setattr(config.search, "max_chunks_per_file", 0)
        unfolded = [r for r in _search(api, limit=15) if r["file_path"] == _STATUS]
        assert len(unfolded) == 3
        assert folded["id"] == unfolded[0]["id"]
        assert folded["score"] == pytest.approx(unfolded[0]["score"])

    def test_the_kept_hit_says_what_was_folded(self, api, mode):
        rows = {r["file_path"]: r for r in _search(api, limit=15)}
        status = rows[_STATUS]
        assert status["more_sections"] == 2
        assert len(status["more_section_headings"]) == 2
        assert set(status["more_section_headings"]) | {status["content"].split("\n")[0][3:]} == {
            "Retention", "Open items", "History",
        }
        for path in _OTHERS:
            if path in rows:
                assert "more_sections" not in rows[path]
                assert "more_section_headings" not in rows[path]

    def test_a_file_with_one_section_is_byte_identical_to_before(self, api, mode, monkeypatch):
        folded = {r["file_path"]: r for r in _search(api, limit=15)}
        monkeypatch.setattr(config.search, "max_chunks_per_file", 0)
        unfolded = {r["file_path"]: r for r in _search(api, limit=15)}
        for path in _OTHERS:
            assert set(folded[path]) == set(unfolded[path])

    def test_the_receipt_lists_each_file_once(self, api, mode):
        payload = _search(api, limit=15, receipt=True, resolve="linked")
        results = payload["results"]
        _no_file_twice(results)
        assert len(payload["receipt"]["supplied"]) == len(results)


class TestTheRegression:
    def test_an_old_status_file_takes_one_slot_not_three(self, api, monkeypatch):
        # Before: three sections of one status file came back as three
        # separate hits and pushed other records out of a short slate.
        monkeypatch.setattr(config.search, "retrieval_mode", "lexical")
        rows = _search(api, limit=5)
        assert _paths(rows).count(_STATUS) == 1
        assert len(rows) == 5
        assert set(_paths(rows)) == {_STATUS, *_OTHERS}


class TestAFileCannotStarveTheWindow:
    def test_a_limit_of_n_returns_n_files_behind_a_crowding_file(self, api, monkeypatch):
        # Eight sections of one file fill the first candidate window; the
        # window widens until the limit holds distinct files.
        monkeypatch.setattr(config.search, "retrieval_mode", "lexical")
        monkeypatch.setattr(config.search, "lexical_fts_threshold", 0.0)
        upsert_chunks([
            {"id": f"big-{i}", "file_path": "projects/big.md", "section_id": f"s{i}",
             "category": "projects", "metadata": {}, "embedding": _vec(0.5, 30 + i),
             "content": f"## Part {i}\norionledger retention window orionledger retention window"}
            for i in range(8)
        ], skip_unchanged=False)
        rows = _search(api, limit=3)
        assert len(rows) == 3
        _no_file_twice(rows)
        assert rows[0]["file_path"] == "projects/big.md"
        assert rows[0]["more_sections"] == 7


class TestRecency:
    def test_the_recency_listing_folds_too(self, api):
        rows = _search(api, query="", limit=15)
        _no_file_twice(rows)
        status = [r for r in rows if r["file_path"] == _STATUS]
        assert len(status) == 1
        assert status[0]["more_sections"] == 2


class TestRendering:
    def test_describe_more_sections(self):
        assert describe_more_sections({}) == ""
        assert describe_more_sections({"more_sections": 0}) == ""
        assert describe_more_sections({"more_sections": 1}) == "+1 more section"
        assert describe_more_sections(
            {"more_sections": 2, "more_section_headings": ["A", "B"]},
        ) == "+2 more sections: A, B"
        assert describe_more_sections(
            {"more_sections": 5, "more_section_headings": ["A", "B", "C", "D", "E"]},
        ) == "+5 more sections: A, B, C, …"

    def test_mcp_renders_the_fold(self, api, monkeypatch):
        monkeypatch.setattr(config.search, "retrieval_mode", "lexical")

        async def _post(path, json=None, timeout=30.0):  # noqa: A002 - mirrors mcp._post
            return api.post(path, json=json)

        monkeypatch.setattr(mcp, "_post", _post)
        text = asyncio.run(mcp._dispatch_tool("palinode_search", {"query": QUERY}))[0].text
        assert text.count(_STATUS.removesuffix(".md")) == 1
        assert "[+2 more sections: " in text

    def test_cli_renders_the_fold(self):
        from palinode.cli.search import _status_labels

        label = _status_labels({"more_sections": 2, "more_section_headings": ["A", "B"]})
        assert "+2 more sections: A, B" in label
        assert _status_labels({}) == ""

    def test_every_surface_delivers_the_same_files(self, api, monkeypatch):
        monkeypatch.setattr(config.search, "retrieval_mode", "lexical")
        from palinode.cli._api import PalinodeAPI

        rest = _search(api, limit=5, threshold=None)
        cli = PalinodeAPI(client=api).search(QUERY, limit=5)
        assert [r["id"] for r in cli] == [r["id"] for r in rest]
        assert [r.get("more_sections") for r in cli] == [r.get("more_sections") for r in rest]


class TestResolve:
    def test_the_prompt_bundle_selects_each_file_once(self, api, monkeypatch):
        monkeypatch.setattr(config.search, "retrieval_mode", "lexical")
        body = api.post("/resolve", json={"query": QUERY}).json()
        refs = [s["ref"] for s in body.get("selected", [])]
        assert refs
        assert len(refs) == len(set(refs))


class TestDailyEntries:
    """A daily note's entries are judged by the project each names, so they fold by project."""

    def _entry(self, tmp_path, section: str, project: str | None, score: float) -> dict:
        tag = f"**Project:** {project}\n" if project else ""
        return {
            "id": section, "file_path": str(tmp_path / "daily" / "2026-12-09.md"),
            "section_id": section, "score": score,
            "content": f"## Session End — {section}\n\n{tag}**Summary:** batch work\n",
        }

    def test_one_projects_entries_fold_and_anothers_stay_apart(self, tmp_path, monkeypatch):
        from palinode.core.ranker import fold_sections

        monkeypatch.setattr(config, "memory_dir", str(tmp_path))
        rows = [
            self._entry(tmp_path, "a1", "project/alpha", 0.9),
            self._entry(tmp_path, "b1", "project/beta", 0.8),
            self._entry(tmp_path, "a2", "project/alpha", 0.7),
        ]
        kept = fold_sections(rows)
        assert [r["id"] for r in kept] == ["a1", "b1"]
        assert kept[0]["more_sections"] == 1
        assert "more_sections" not in kept[1]
