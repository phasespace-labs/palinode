"""``list`` can answer "what is newest": ``sort=recent``, ``since_days`` and ``name``.

The recall step reads the newest hand-saved snapshot and the newest session-end
note, never a compaction checkpoint. Search ranks by relevance, so it is not a
dependable way to find either, and the classic listing compares
``last_updated`` as text, which misorders mixed offsets and ignores
``created_at``. A listing with ``sort=recent`` orders by the stamp search's date
window reads (``last_updated``, else ``created_at``); undated records follow
every dated one, newest mtime first among themselves; the path breaks ties.
``since_days`` is search's window over the same stamp, and an undated record is
left out of it and counted. ``name`` is a file-name glob.

Real files under ``tmp_path``, real SQLite; requests go through the real app.
"""
from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta

import pytest
import yaml
from click.testing import CliRunner
from fastapi.testclient import TestClient

import palinode.mcp as mcp
from palinode.api.routers.memory import collect_memory_files
from palinode.api.server import app
from palinode.cli._api import api_client
from palinode.cli.list_cmd import list_cmd
from palinode.core.config import config
from palinode.core.defaults import (
    LIST_OTHER_PROJECTS_WITHHELD_HEADER,
    LIST_UNDATED_WITHHELD_HEADER,
)
from tests import test_resolve_bundle as scenarios

mem = scenarios.mem

PROJECT = "project/palinode"


def _put(mem, rel: str, mtime: float | None = None, **meta) -> None:
    """A memory file with exactly this frontmatter; no save path stamps it."""
    path = mem / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    fm = yaml.safe_dump(meta, default_flow_style=False, sort_keys=False)
    path.write_text(f"---\n{fm}---\n\n{meta.get('summary', rel)}\n", encoding="utf-8")
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def _iso(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")


def _files(rows) -> list[str]:
    return [r["file"] for r in rows]


def _mcp_files(text: str) -> list[str]:
    """The file of each MCP row, in order; other lines (counts) are not rows."""
    return [line.split(" ")[0] for line in text.splitlines() if line.split(" ")[0].endswith(".md")]


@pytest.fixture()
def scoped(mem, monkeypatch):
    monkeypatch.setattr(config.context, "enabled", True)
    monkeypatch.setattr(config.context, "project_map", {})
    monkeypatch.setenv("PALINODE_PROJECT", "palinode")
    return mem


@pytest.fixture()
def ordered(mem):
    """Dated, created-only, tied, mixed-offset and undated records."""
    # The +05:00 stamp is 2026-11-04T20:00Z: older than 22:00Z, although it
    # sorts after it as text.
    _put(mem, "decisions/offset.md", last_updated="2026-11-05T01:00:00+05:00", summary="offset")
    _put(mem, "decisions/zulu.md", last_updated="2026-11-04T22:00:00Z", summary="zulu")
    _put(mem, "decisions/newest.md", last_updated="2026-11-09T08:00:00Z", summary="newest")
    # No last_updated: its created_at dates it.
    _put(mem, "decisions/created.md", created_at="2026-11-07T00:00:00Z", summary="created")
    # A blank last_updated falls through to created_at, as in search.
    _put(mem, "decisions/blank.md", last_updated="", created_at="2026-11-06T00:00:00Z",
         summary="blank")
    # One stamp, two files: the path decides.
    _put(mem, "decisions/tie-b.md", last_updated="2026-11-08T00:00:00Z", summary="tie b")
    _put(mem, "decisions/tie-a.md", last_updated="2026-11-08T00:00:00Z", summary="tie a")
    # Undated: after every dated record, newest mtime first, then path.
    _put(mem, "decisions/undated-old.md", mtime=1_000_000_000, summary="undated old")
    _put(mem, "decisions/undated-new.md", mtime=2_000_000_000, summary="undated new")
    _put(mem, "decisions/undated-same-b.md", mtime=1_500_000_000, summary="same b")
    _put(mem, "decisions/undated-same-a.md", mtime=1_500_000_000, summary="same a")
    return mem


RECENT_ORDER = [
    "decisions/newest.md",
    "decisions/tie-a.md",
    "decisions/tie-b.md",
    "decisions/created.md",
    "decisions/blank.md",
    "decisions/zulu.md",
    "decisions/offset.md",
    "decisions/undated-new.md",
    "decisions/undated-same-a.md",
    "decisions/undated-same-b.md",
    "decisions/undated-old.md",
]


# ── sort=recent ──────────────────────────────────────────────────────────────


def test_recent_is_strictly_newest_first_with_a_path_tie_break(ordered):
    with TestClient(app) as client:
        resp = client.get("/list", params={"sort": "recent"})
    assert resp.status_code == 200, resp.text
    assert _files(resp.json()) == RECENT_ORDER


def test_default_order_is_unchanged(ordered):
    """Without ``sort`` (or with ``default``) the classic text order stands."""
    classic = sorted(
        collect_memory_files(), key=lambda r: str(r.get("last_updated") or ""), reverse=True,
    )
    with TestClient(app) as client:
        unset = client.get("/list").json()
        default = client.get("/list", params={"sort": "default"}).json()
    assert _files(unset) == _files(default) == _files(classic)
    # The text order is the one that misreads the offset.
    assert _files(unset).index("decisions/offset.md") < _files(unset).index("decisions/zulu.md")


def test_an_unknown_sort_is_refused(ordered):
    with TestClient(app) as client:
        resp = client.get("/list", params={"sort": "oldest"})
    assert resp.status_code == 422


# ── since_days ───────────────────────────────────────────────────────────────


def test_since_days_keeps_the_window_and_counts_the_undated(mem):
    now = datetime.now(UTC)
    _put(mem, "insights/inside.md", last_updated=_iso(now - timedelta(days=3) + timedelta(minutes=5)))
    _put(mem, "insights/outside.md", last_updated=_iso(now - timedelta(days=3) - timedelta(minutes=5)))
    _put(mem, "insights/created-inside.md", created_at=_iso(now - timedelta(days=1)))
    # last_updated decides when it is readable, even with a newer created_at.
    _put(mem, "insights/stale-update.md", last_updated=_iso(now - timedelta(days=10)),
         created_at=_iso(now - timedelta(hours=1)))
    _put(mem, "insights/undated.md", summary="no stamp")
    # A private undated record is neither listed nor counted.
    _put(mem, "insights/undated-private.md", visibility="private")
    with TestClient(app) as client:
        windowed = client.get("/list", params={"since_days": 3, "sort": "recent"})
        unwindowed = client.get("/list")
        off = client.get("/list", params={"since_days": 0})
    assert _files(windowed.json()) == ["insights/created-inside.md", "insights/inside.md"]
    assert windowed.headers[LIST_UNDATED_WITHHELD_HEADER] == "1"
    # No window: nothing left out, nothing counted.
    assert len(unwindowed.json()) == 5
    assert LIST_UNDATED_WITHHELD_HEADER not in unwindowed.headers
    # Zero (or less) is no window, as on search.
    assert len(off.json()) == 5
    assert LIST_UNDATED_WITHHELD_HEADER not in off.headers


def test_a_date_only_stamp_counts_from_its_utc_midnight(mem):
    today = datetime.now(UTC).date()
    _put(mem, "insights/today.md", last_updated=today.isoformat())
    _put(mem, "insights/two-days.md", last_updated=(today - timedelta(days=2)).isoformat())
    with TestClient(app) as client:
        rows = client.get("/list", params={"since_days": 1}).json()
    assert _files(rows) == ["insights/today.md"]


# ── the recall scenario ──────────────────────────────────────────────────────


@pytest.fixture()
def recall(scoped):
    mem = scoped
    tag = {"type": "ProjectSnapshot", "entities": [PROJECT]}
    _put(mem, "projects/palinode-snapshot-2026-12-01.md",
         last_updated="2026-12-01T09:00:00Z", summary="older snapshot", **tag)
    _put(mem, "projects/palinode-snapshot-2026-12-08.md",
         last_updated="2026-12-08T09:00:00Z", summary="newest snapshot", **tag)
    _put(mem, "projects/session-end-2026-12-09-palinode-1a2b3c4d.md",
         last_updated="2026-12-09T18:00:00Z", summary="newest session end", **tag)
    _put(mem, "projects/session-end-2026-12-02-palinode-5e6f7a8b.md",
         last_updated="2026-12-02T18:00:00Z", summary="older session end", **tag)
    # The newest record of all, and never the answer.
    _put(mem, "projects/compaction-checkpoint-0f1e2d3c.md",
         last_updated="2026-12-10T07:00:00Z", source="claude-code-compaction",
         epistemic="inference", summary="checkpoint", **tag)
    # Another project's newer session end, which isolation keeps out.
    _put(mem, "projects/session-end-2026-12-10-beta-9a8b7c6d.md",
         last_updated="2026-12-10T08:00:00Z", summary="beta session end",
         type="ProjectSnapshot", entities=["project/beta"])
    return mem


@pytest.mark.asyncio
async def test_recall_finds_the_newest_snapshot_and_session_end(recall, monkeypatch):
    with TestClient(app) as client:
        monkeypatch.setattr(mcp, "_get", lambda path, params=None, **kw: _aget(client, path, params))
        snapshots = (await mcp._tool_list({"name": "*-snapshot-*", "sort": "recent"}))[0].text
        session_ends = (await mcp._tool_list({"name": "session-end-*", "sort": "recent"}))[0].text
    assert _mcp_files(snapshots) == [
        "projects/palinode-snapshot-2026-12-08.md",
        "projects/palinode-snapshot-2026-12-01.md",
    ]
    assert _mcp_files(session_ends) == [
        "projects/session-end-2026-12-09-palinode-1a2b3c4d.md",
        "projects/session-end-2026-12-02-palinode-5e6f7a8b.md",
    ]
    assert "compaction-checkpoint" not in snapshots + session_ends
    # Each row says its date, so "newest" can be checked by eye.
    first = snapshots.splitlines()[0]
    assert first == "projects/palinode-snapshot-2026-12-08.md (2026-12-08) — newest snapshot"


def test_a_name_glob_matches_with_or_without_md(recall):
    with TestClient(app) as client:
        bare = client.get("/list", params={"name": "compaction-checkpoint-*"}).json()
        suffixed = client.get("/list", params={"name": "*.md", "category": "projects"}).json()
        exact = client.get("/list", params={"name": "palinode-snapshot-2026-12-01"}).json()
    assert _files(bare) == ["projects/compaction-checkpoint-0f1e2d3c.md"]
    assert len(suffixed) == 6
    assert _files(exact) == ["projects/palinode-snapshot-2026-12-01.md"]


# ── scope and project isolation still apply ─────────────────────────────────


def test_isolation_and_access_control_apply_under_the_new_params(recall):
    mem = recall
    _put(mem, "projects/session-end-2026-12-09-palinode-private.md",
         last_updated="2026-12-09T23:00:00Z", visibility="private", scope="project/other",
         type="ProjectSnapshot", entities=[PROJECT])
    params = {"name": "session-end-*", "sort": "recent"}
    with TestClient(app) as client:
        scoped = client.get("/list", params={**params, "project": "palinode"})
        wide = client.get("/list", params={**params, "project": "palinode",
                                           "include_other_projects": "true"})
        unscoped = client.get("/list", params=params)
    assert _files(scoped.json()) == [
        "projects/session-end-2026-12-09-palinode-1a2b3c4d.md",
        "projects/session-end-2026-12-02-palinode-5e6f7a8b.md",
    ]
    # Only the name-matched beta note is counted as withheld.
    assert scoped.headers[LIST_OTHER_PROJECTS_WITHHELD_HEADER] == "1"
    assert _files(wide.json())[0] == "projects/session-end-2026-12-10-beta-9a8b7c6d.md"
    assert wide.json()[0]["other_project"] == ["project/beta"]
    for resp in (scoped, wide, unscoped):
        assert "projects/session-end-2026-12-09-palinode-private.md" not in _files(resp.json())


def test_a_record_outside_the_window_is_not_counted_as_withheld(scoped):
    mem = scoped
    now = datetime.now(UTC)
    _put(mem, "decisions/beta-old.md", last_updated=_iso(now - timedelta(days=30)),
         entities=["project/beta"])
    _put(mem, "decisions/beta-new.md", last_updated=_iso(now - timedelta(days=1)),
         entities=["project/beta"])
    with TestClient(app) as client:
        resp = client.get("/list", params={"project": "palinode", "since_days": 7})
    assert resp.json() == []
    assert resp.headers[LIST_OTHER_PROJECTS_WITHHELD_HEADER] == "1"


# ── one answer on every surface ─────────────────────────────────────────────


async def _aget(client, path, params=None):
    return client.get(path, params=params)


@pytest.mark.asyncio
async def test_mcp_api_and_cli_list_the_same_rows_in_the_same_order(recall, monkeypatch):
    now = datetime.now(UTC)
    _put(recall, "projects/palinode-snapshot-recent.md", last_updated=_iso(now - timedelta(hours=2)),
         type="ProjectSnapshot", entities=[PROJECT])
    _put(recall, "projects/palinode-snapshot-undated.md", type="ProjectSnapshot",
         entities=[PROJECT])
    args = {"name": "*-snapshot-*", "sort": "recent"}
    with TestClient(app) as client:
        monkeypatch.setattr(mcp, "_get", lambda path, params=None, **kw: _aget(client, path, params))
        monkeypatch.setattr(api_client, "client", client)
        api = client.get("/list", params={**args, "project": "palinode"}).json()
        via_mcp = (await mcp._tool_list(args))[0].text
        via_cli = CliRunner().invoke(list_cmd, [
            "--name", "*-snapshot-*", "--sort", "recent", "--project", "palinode",
            "--format", "json",
        ])
        windowed_mcp = (await mcp._tool_list({**args, "since_days": 1}))[0].text
        windowed_cli = CliRunner().invoke(list_cmd, [
            "--name", "*-snapshot-*", "--sort", "recent", "--since-days", "1",
            "--project", "palinode", "--format", "json",
        ])
        text_cli = CliRunner().invoke(list_cmd, [
            "--name", "*-snapshot-*", "--sort", "recent", "--project", "palinode",
            "--format", "text",
        ])
    assert via_cli.exit_code == 0 and windowed_cli.exit_code == 0, via_cli.output
    expected = [
        "projects/palinode-snapshot-recent.md",
        "projects/palinode-snapshot-2026-12-08.md",
        "projects/palinode-snapshot-2026-12-01.md",
        "projects/palinode-snapshot-undated.md",
    ]
    assert _files(api) == _mcp_files(via_mcp) == _files(json.loads(via_cli.stdout)) == expected
    # The window leaves the undated snapshot out, and both surfaces say so.
    assert _mcp_files(windowed_mcp) == _files(json.loads(windowed_cli.stdout)) == expected[:1]
    undated_line = "1 undated record withheld by the date window (no last_updated or created_at)."
    assert undated_line in windowed_mcp
    assert undated_line in windowed_cli.stderr
    # A person reading the terminal sees each row's date.
    assert "2026-12-08" in text_cli.output and "newest snapshot" in text_cli.output
