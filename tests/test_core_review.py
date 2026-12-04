"""The weekly core review: one advisory proposal per ``core: true`` memory.

What is pinned here:

* **Acceptance.** A store with a stale, expiry-less, oversized core memory in
  ``decisions/`` (outside the consolidation sources) gets a proposal for it from
  the weekly entry point, and no memory file changes: the bytes and the git
  HEAD are the same afterwards.
* **Selector.** Every core memory wherever it lives (``archive/`` excepted);
  never a non-core one.
* **One op per memory,** chosen from the signals in a fixed order: SUPERSEDE,
  DEMOTE, TRIM_TO_GIST, SET_EXPIRY, KEEP.
* **Shared predicates.** What core admission refuses on save is what the review
  proposes to demote or trim, because both call ``core_admission``.
* **Delivery.** The report lands under ``logs/``, which is not memory, and the
  session-start digest carries a one-line pointer to it on every surface that
  renders the digest. The report is never a core row or a snapshot row.
* **Surfaces.** ``review`` with ``core`` on REST, MCP and the CLI.

Real files, real git and real SQLite under ``tmp_path``; lexical retrieval, so
no model is contacted.
"""
from __future__ import annotations

import asyncio
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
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
from palinode.core import core_review, embedder, parity, store
from palinode.core.config import config
from palinode.core.context_prime import build_context_digest, format_context_digest
from palinode.core.save import SaveValidationError, save_memory

GIST_LIMIT = 300


def _iso(days_ago: int) -> str:
    return (datetime.now(UTC) - timedelta(days=days_ago)).isoformat()


def _write(root: Path, rel: str, *, body: str = "The gist. Detail: insights/full.md",
           days_old: int = 5, **meta) -> Path:
    meta.setdefault("core", True)
    meta.setdefault("type", "Insight")
    meta.setdefault("last_updated", _iso(days_old))
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(frontmatter.dumps(frontmatter.Post(body, **meta)) + "\n")
    return path


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=root, check=True, capture_output=True, text=True,
    ).stdout.strip()


def _memory_bytes(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in sorted(root.rglob("*.md"))
        if ".git" not in p.parts and "logs" not in p.parts
    }


def _ops(review: dict) -> dict[str, dict]:
    return {p["file"]: p for p in review["proposed_ops"]}


@pytest.fixture()
def mem(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "memory_dir", str(tmp_path))
    monkeypatch.setattr(config, "db_path", str(tmp_path / ".palinode.db"))
    monkeypatch.setattr(config.search, "retrieval_mode", "lexical")
    monkeypatch.setattr(config.git, "auto_commit", False)
    monkeypatch.setattr(config.context, "core_gist_max_chars", GIST_LIMIT)
    monkeypatch.setattr(config.context, "core_default_ttl_days", 180)
    monkeypatch.delenv("PALINODE_SOURCE", raising=False)
    monkeypatch.setattr(embedder, "embed", Mock(side_effect=AssertionError("a model was contacted")))
    return tmp_path


# ── acceptance ──────────────────────────────────────────────────────────────


def test_the_weekly_run_proposes_for_a_stale_expiryless_oversized_decision_and_changes_no_memory(mem):
    target = _write(mem, "decisions/old-rule.md", type="Decision", days_old=200, body="x" * 2000)
    _write(mem, "insights/fine.md", expires_at=_iso(-100))
    _write(mem, "insights/plain.md", core=False)
    _git(mem, "init", "-q")
    _git(mem, "add", "-A")
    _git(mem, "commit", "-qm", "seed")
    head, before = _git(mem, "rev-parse", "HEAD"), _memory_bytes(mem)

    assert core_review.main([]) == 0

    day = datetime.now(UTC).date().isoformat()
    report = mem / "logs" / f"core-review-{day}.md"
    assert report.is_file()
    text = report.read_text()
    assert "`decisions/old-rule.md`" in text and "Nothing was applied" in text
    assert _memory_bytes(mem) == before
    assert _git(mem, "rev-parse", "HEAD") == head
    # The report is the only new file, and it is not committed.
    assert _git(mem, "status", "--porcelain") == "?? logs/"
    assert target.read_bytes() == before["decisions/old-rule.md"]

    review = core_review.run_core_review()
    proposal = _ops(review)["decisions/old-rule.md"]
    assert proposal["op"] == core_review.DEMOTE
    assert {"quiet", "no_expiry", "oversized"} <= set(proposal["signals"])
    assert _ops(review)["insights/fine.md"]["op"] == core_review.KEEP
    assert "insights/plain.md" not in _ops(review)


def test_a_dry_run_prints_the_report_and_writes_nothing(mem, capsys):
    _write(mem, "decisions/old-rule.md", days_old=200)
    before = _memory_bytes(mem)

    assert core_review.main(["--dry-run"]) == 0

    assert "`decisions/old-rule.md`" in capsys.readouterr().out
    assert not (mem / "logs").exists()
    assert _memory_bytes(mem) == before


def test_the_entry_point_refuses_an_unknown_flag(mem):
    with pytest.raises(SystemExit) as exc:
        core_review.main(["--apply"])
    assert exc.value.code == 2
    assert not (mem / "logs").exists()


# ── selector ────────────────────────────────────────────────────────────────


def test_every_core_memory_is_reviewed_wherever_it_lives_and_only_core(mem):
    for rel in ("decisions/d.md", "people/p.md", "projects/r.md", "insights/i.md",
                "research/nested/deep.md"):
        _write(mem, rel)
    _write(mem, "decisions/not-core.md", core=False)
    _write(mem, "archive/retired.md")
    _write(mem, "logs/core-review-2026-01-01.md")

    reviewed = set(_ops(core_review.run_core_review()))

    assert reviewed == {"decisions/d.md", "people/p.md", "projects/r.md",
                        "insights/i.md", "research/nested/deep.md"}


def test_a_project_narrows_the_review_to_its_tagged_core_memories(mem):
    _write(mem, "decisions/a.md", entities=["project/alpha"])
    _write(mem, "decisions/b.md", entities=["project/beta"])

    out = core_review.run_core_review(project="project/alpha")

    assert set(_ops(out)) == {"decisions/a.md"}
    assert out["project"] == "project/alpha"


# ── one op per memory ───────────────────────────────────────────────────────


def test_each_signal_maps_to_its_op(mem):
    fresh = {"expires_at": _iso(-100)}
    _write(mem, "decisions/new.md", days_old=1, **fresh)
    _write(mem, "decisions/old.md", days_old=30, contradicts=["decisions/new"], **fresh)
    _write(mem, "decisions/replaced.md", superseded_by="decisions/new", **fresh)
    _write(mem, "insights/lapsed.md", expires_at=_iso(3))
    _write(mem, "insights/long.md", body="y" * (GIST_LIMIT + 1), **fresh)
    _write(mem, "insights/forever.md")
    _write(mem, "insights/fits.md", body="z" * GIST_LIMIT, **fresh)

    ops = _ops(core_review.run_core_review(now=datetime.now(UTC)))

    assert ops["decisions/replaced.md"]["op"] == core_review.SUPERSEDE
    assert ops["decisions/old.md"]["op"] == core_review.SUPERSEDE
    assert ops["decisions/old.md"]["by"] == ["decisions/new"]
    # The newer side of the same contradiction is not told to give way to the older.
    assert ops["decisions/new.md"]["op"] == core_review.KEEP
    assert "contradicted" in ops["decisions/new.md"]["signals"]
    assert ops["insights/lapsed.md"]["op"] == core_review.DEMOTE
    assert ops["insights/long.md"]["op"] == core_review.TRIM_TO_GIST
    assert ops["insights/fits.md"]["op"] == core_review.KEEP

    forever = ops["insights/forever.md"]
    assert forever["op"] == core_review.SET_EXPIRY
    delta = datetime.fromisoformat(forever["expires_at"]) - datetime.now(UTC)
    assert timedelta(days=179) < delta <= timedelta(days=180)


def test_the_review_lists_ops_most_consequential_first_and_counts_them(mem):
    _write(mem, "insights/forever.md")
    _write(mem, "decisions/replaced.md", superseded_by="decisions/x", expires_at=_iso(-9))

    out = core_review.run_core_review()

    assert [p["op"] for p in out["proposed_ops"]] == [core_review.SUPERSEDE, core_review.SET_EXPIRY]
    assert out["summary"]["by_op"][core_review.SUPERSEDE] == 1
    assert out["summary"]["proposed_op_count"] == 2


def test_a_recent_read_keeps_an_old_core_memory_from_reading_as_quiet(mem):
    store.init_db()
    save_memory(content="A gist.", type="Insight", slug="read", core=True, source="claude-code")
    save_memory(content="A gist.", type="Insight", slug="unread", core=True, source="claude-code")
    for slug in ("read", "unread"):
        path = mem / "insights" / f"{slug}.md"
        post = frontmatter.load(path)
        post.metadata["last_updated"] = _iso(200)
        path.write_text(frontmatter.dumps(post) + "\n")
    store.record_recall_for_paths([str(mem / "insights" / "read.md")])

    out = core_review.run_core_review()
    ops = _ops(out)

    assert out["access_recorded"] is True
    assert ops["insights/unread.md"]["op"] == core_review.DEMOTE
    assert "quiet" in ops["insights/unread.md"]["signals"]
    assert "quiet" not in ops["insights/read.md"]["signals"]


def test_with_no_index_the_review_says_access_is_not_recorded(mem):
    _write(mem, "insights/old.md", days_old=200)

    out = core_review.run_core_review()

    assert out["access_recorded"] is False
    assert out["access_error"] == "no index database"
    assert "last access not recorded" in _ops(out)["insights/old.md"]["reason"]


# ── shared with core admission ──────────────────────────────────────────────


@pytest.mark.parametrize(("slug", "type_", "source", "meta"), [
    ("dated", "ProjectSnapshot", "claude-code", {}),
    ("unknown-kind", "ProjectSnapshot", "claude-code", {"record_kind": "project-list"}),
    ("probe-index", "ProjectSnapshot", "deploy-probe", {"record_kind": "project-index"}),
    ("session-end-2026-05-27", "Insight", "claude-code", {}),
    ("probe", "Insight", "deploy-probe", {}),
])
def test_what_admission_refuses_the_review_proposes_to_demote(mem, slug, type_, source, meta):
    store.init_db()
    with pytest.raises(SaveValidationError, match="core refused"):
        save_memory(content="A gist.", type=type_, slug=slug, core=True, source=source, metadata=meta)
    saved = save_memory(content="A gist.", type=type_, slug=slug, core=False, source=source, metadata=meta)
    path = mem / saved["file_path"] if not Path(saved["file_path"]).is_absolute() else Path(saved["file_path"])
    post = frontmatter.load(path)
    post.metadata["core"] = True
    path.write_text(frontmatter.dumps(post) + "\n")

    proposal = _ops(core_review.run_core_review())[str(path.relative_to(mem))]

    assert proposal["op"] == core_review.DEMOTE
    assert "inadmissible_kind" in proposal["signals"]


def test_a_project_record_is_not_demoted_for_its_kind(mem):
    _write(mem, "projects/alpha.md", type="ProjectSnapshot", record_kind="project-record",
           expires_at=_iso(-100))

    proposal = _ops(core_review.run_core_review())["projects/alpha.md"]

    assert proposal["op"] == core_review.KEEP


def test_a_project_index_admission_accepts_the_review_keeps(mem):
    store.init_db()
    save_memory(content="- alpha: projects/alpha.md", type="ProjectSnapshot", slug="index",
                core=True, source="claude-code", metadata={"record_kind": "project-index"})

    proposal = _ops(core_review.run_core_review())["projects/index.md"]

    assert proposal["op"] == core_review.KEEP
    assert proposal["signals"] == []


def test_the_gist_limit_is_the_one_admission_enforces(mem):
    store.init_db()
    with pytest.raises(SaveValidationError, match="core_gist_max_chars"):
        save_memory(content="y" * (GIST_LIMIT + 1), type="Insight", slug="big", core=True,
                    source="claude-code")
    save_memory(content="y" * GIST_LIMIT, type="Insight", slug="edge", core=True, source="claude-code")
    _write(mem, "insights/big.md", body="y" * (GIST_LIMIT + 1), expires_at=_iso(-9))

    ops = _ops(core_review.run_core_review())

    assert ops["insights/big.md"]["op"] == core_review.TRIM_TO_GIST
    assert "oversized" not in ops["insights/edge.md"]["signals"]


# ── delivery ────────────────────────────────────────────────────────────────


def test_the_next_session_start_points_at_the_report(mem):
    _write(mem, "decisions/old-rule.md", days_old=200, entities=["project/alpha"])
    _write(mem, "projects/snap.md", type="ProjectSnapshot", core=False, entities=["project/alpha"])
    core_review.main([])
    rel = core_review.report_path(datetime.now(UTC).date().isoformat())

    digest = build_context_digest(project="alpha")

    assert digest["core_review"]["file"] == rel
    assert "1 of 1 core memories have a proposed action (1 demote)" in digest["core_review"]["summary"]
    rows = [r["file"] for key in ("core_memories", "recent_snapshots") for r in digest[key]]
    assert rel not in rows and "projects/snap.md" in rows
    text = format_context_digest(digest)
    assert f"### Core review\n- [{rel}] " in text


def test_a_report_is_never_core_even_when_it_says_so(mem):
    _write(mem, "logs/core-review-2026-11-01.md", type="ProjectSnapshot",
           entities=["project/alpha"], actionable=3, core_count=3, by_op={"PROPOSE_DEMOTE": 3})

    digest = build_context_digest(project="alpha")

    assert digest["core_memories"] == [] and digest["recent_snapshots"] == []
    assert digest["core_review"]["file"] == "logs/core-review-2026-11-01.md"


def test_no_pointer_when_the_newest_report_proposes_nothing(mem):
    _write(mem, "insights/fine.md", expires_at=_iso(-100))
    core_review.main([])

    digest = build_context_digest()

    assert "core_review" not in digest
    assert "Core review" not in format_context_digest(digest)


def test_the_pointer_follows_the_newest_report(mem):
    for day, actionable in (("2026-11-01", 4), ("2026-11-08", 2)):
        (mem / "logs").mkdir(exist_ok=True)
        meta = {"kind": core_review.REPORT_KIND, "actionable": actionable, "core_count": 5,
                "by_op": {"PROPOSE_TRIM_TO_GIST": actionable}}
        (mem / "logs" / f"core-review-{day}.md").write_text(
            frontmatter.dumps(frontmatter.Post("report", **meta)) + "\n")

    pointer = core_review.latest_report_pointer(str(mem))

    assert pointer["file"] == "logs/core-review-2026-11-08.md"
    assert pointer["summary"].startswith("2 of 5 core memories have a proposed action (2 trim to gist)")


# ── surfaces ────────────────────────────────────────────────────────────────

REVIEW = parity.by_name("review")


@pytest.fixture()
def app(mem):
    store.init_db()
    server._rate_counters.clear()
    with TestClient(server.app, raise_server_exceptions=False) as test_client:
        yield test_client
    server._rate_counters.clear()


def _cli_http_client(test_client: TestClient) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        reply = test_client.request(
            request.method, request.url.raw_path.decode("ascii"),
            content=request.content, headers=dict(request.headers),
        )
        return httpx.Response(status_code=reply.status_code, headers=reply.headers.multi_items(),
                              content=reply.content, request=request)

    return httpx.Client(transport=httpx.MockTransport(handler), base_url="http://testserver")


def _via_api(app, monkeypatch) -> str:
    method, path = REVIEW.api_endpoint
    response = app.request(method, path, json={"core": True})
    assert response.status_code == 200, response.text
    return response.text


def _via_mcp(app, monkeypatch) -> str:
    monkeypatch.setattr(mcp, "_http_transport", httpx.ASGITransport(app=app.app))
    monkeypatch.setattr(mcp, "_http_client", None)
    monkeypatch.setattr(mcp, "_http_client_loop", None)

    async def call():
        try:
            return await mcp._dispatch_tool(REVIEW.mcp_tool, {"core": True})
        finally:
            await mcp._close_http()

    return asyncio.run(call())[0].text


def _via_cli(app, monkeypatch) -> str:
    monkeypatch.setattr(api_client, "client", _cli_http_client(app))
    result = CliRunner().invoke(cli_main, [REVIEW.cli_command, "--core", "--format", "text"])
    assert result.exit_code == 0, result.output
    return " ".join(result.output.split())


SURFACES = {"api": _via_api, "mcp": _via_mcp, "cli": _via_cli}


def test_every_surface_review_has_is_driven():
    assert set(SURFACES) == set(parity.required_surfaces(REVIEW))


@pytest.mark.parametrize("surface", SURFACES)
def test_review_core_runs_on_demand_on_every_surface(surface, app, monkeypatch):
    _write(Path(config.memory_dir), "decisions/old-rule.md", days_old=200)
    before = _memory_bytes(Path(config.memory_dir))

    reply = SURFACES[surface](app, monkeypatch)

    assert "decisions/old-rule.md" in reply and "PROPOSE_DEMOTE" in reply
    assert _memory_bytes(Path(config.memory_dir)) == before
    assert not (Path(config.memory_dir) / "logs").exists()
