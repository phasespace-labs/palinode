"""A date window keeps a record only when a date shows it is inside.

Real SQLite and real memory files under ``tmp_path``, lexical mode so no
model is involved. The window compares ``last_updated``, else ``created_at``;
a record with neither is undated, left out, and counted in the receipt.
"""
from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from palinode.api import server
from palinode.core import store
from palinode.core.config import config
from palinode.core.ranker import window_stamp
from palinode.core.scoring import describe_undated_withheld
from palinode.core.search import Caller, SearchQuery, search
from palinode.indexer.index_file import index_file


def _iso(days_ago: int) -> str:
    return (datetime.now(UTC) - timedelta(days=days_ago)).isoformat().replace("+00:00", "Z")


@pytest.fixture()
def records(monkeypatch):
    monkeypatch.setattr(config.search, "retrieval_mode", "lexical")
    store.init_db()
    root = config.memory_dir
    os.makedirs(os.path.join(root, "projects"), exist_ok=True)
    stamps = {
        # Old, with created_at only: the case a 14-day window let through.
        "orbit-old": f"created_at: '{_iso(200)}'\n",
        # No date at all.
        "orbit-undated": "",
        # Recent, with created_at only.
        "orbit-new": f"created_at: '{_iso(2)}'\n",
        # Old created_at, recently updated.
        "orbit-updated": f"created_at: '{_iso(200)}'\nlast_updated: '{_iso(1)}'\n",
        # A blank last_updated falls through to created_at.
        "orbit-blank": f"created_at: '{_iso(200)}'\nlast_updated: ''\n",
    }
    for name, stamp in stamps.items():
        path = os.path.join(root, "projects", f"{name}.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(
                "---\ntype: ProjectSnapshot\ncategory: projects\n"
                f"{stamp}---\n\nOrbit snapshot {name} with blockers and next steps.\n"
            )
        assert index_file(path)["indexed"], name
    return root


def _names(result) -> set[str]:
    return {os.path.basename(row["file_path"])[:-3] for row in result.rows}


def _search(**kw):
    return search(
        SearchQuery(query=kw.pop("query", "orbit snapshot"), limit=10, threshold=0.0, **kw),
        Caller(source="api", record=False),
    )


def test_since_days_excludes_old_created_at_only_and_undated_records(records):
    result = _search(since_days=14)
    assert _names(result) == {"orbit-new", "orbit-updated"}
    assert result.envelope()["receipt"]["retrieval"]["undated_withheld"] == 1


def test_the_recency_path_applies_the_same_rule(records):
    result = _search(query="", since_days=14)
    assert _names(result) == {"orbit-new", "orbit-updated"}
    assert result.undated_withheld == 1


def test_an_explicit_date_bound_applies_the_same_rule(records):
    result = _search(date_before=_iso(100))
    assert _names(result) == {"orbit-old", "orbit-blank"}
    assert result.undated_withheld == 1


def test_without_a_window_undated_records_are_kept_and_nothing_is_reported(records):
    result = _search()
    assert "orbit-undated" in _names(result)
    assert result.undated_withheld is None
    assert "undated_withheld" not in result.envelope()["receipt"]["retrieval"]


def test_a_filter_that_already_removes_the_row_does_not_count_it_as_undated(records):
    result = _search(since_days=14, types=["Decision"])
    assert not result.rows
    assert result.undated_withheld == 0


def test_rest_search_reports_the_count_in_the_receipt(records):
    server._rate_counters.clear()
    with TestClient(server.app) as client:
        response = client.post(
            "/search",
            json={"query": "orbit snapshot", "since_days": 14, "threshold": 0.0, "receipt": True},
        )
    assert response.status_code == 200, response.text
    body = response.json()
    names = {os.path.basename(row["file_path"])[:-3] for row in body["results"]}
    assert names == {"orbit-new", "orbit-updated"}
    assert body["receipt"]["retrieval"]["undated_withheld"] == 1


def test_mcp_text_says_how_many_were_withheld(records):
    from palinode.mcp import _format_results

    envelope = _search(since_days=14).envelope()
    text = _format_results(envelope["results"], receipt=envelope["receipt"])
    assert "1 undated record withheld by the date window" in text
    assert "orbit-new" in text
    assert describe_undated_withheld(3).startswith("3 undated records withheld")
    assert describe_undated_withheld(0) == ""
    assert describe_undated_withheld(None) == ""


def test_cli_text_says_how_many_were_withheld(records, monkeypatch):
    import importlib

    from click.testing import CliRunner

    # importlib: the package re-exports the Command under the module's name.
    cli_search = importlib.import_module("palinode.cli.search")
    envelope = _search(since_days=14).envelope()

    class _Fake:
        def search(self, query, **kwargs):
            assert kwargs.get("since_days") == 14
            return envelope["results"], envelope["receipt"], {}

    monkeypatch.setattr(cli_search, "api_client", _Fake())
    monkeypatch.setattr(cli_search, "_cli_resolve_context", lambda: None)
    out = CliRunner().invoke(
        cli_search.search, ["orbit snapshot", "--since-days", "14", "--format", "text"],
    )
    assert out.exit_code == 0, out.output
    assert "1 undated record withheld by the date window" in out.output


def test_window_stamp_reads_last_updated_then_created_at():
    assert window_stamp({"last_updated": "2026-11-01", "created_at": "2026-04-01"}) == "2026-11-01"
    assert window_stamp({"created_at": "2026-04-01"}) == "2026-04-01"
    assert window_stamp({"last_updated": "", "created_at": "2026-04-01"}) == "2026-04-01"
    assert window_stamp({"last_updated": "soon"}, "2026-04-02") == "2026-04-02"
    assert window_stamp({}) is None
    assert window_stamp(None, "") is None
