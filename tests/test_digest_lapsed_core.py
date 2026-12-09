"""The session-start digest says when a core memory in scope has lapsed.

An expired core memory (``expires_at`` passed) leaves the core list, and until
this line nothing at session start said so. The digest carries one line: how
many lapsed, and the newest core review whose report lists them. It reaches
``/context/prime``, ``palinode_session_init`` and ``palinode prime`` here; the
SessionStart hook's rendering is pinned in ``test_session_start_hook.py``.

Real files and real SQLite under ``tmp_path`` (the ``mem`` fixture of
``test_core_review``); no model is contacted.
"""
# ruff: noqa: F811
from __future__ import annotations

import asyncio
from pathlib import Path

import frontmatter
from click.testing import CliRunner

from palinode import mcp
from palinode.cli import main as cli_main
from palinode.cli._api import api_client
from palinode.core import core_review
from palinode.core.config import config
from palinode.core.context_prime import (
    CORE_LAPSED_LABEL,
    build_context_digest,
    format_context_digest,
)
from test_core_review import (  # noqa: F401  (fixtures are used by name)
    _cli_http_client,
    _iso,
    _write,
    app,
    mem,
)

_LAPSED = "decisions/standing-rule.md"


def _report(mem: Path, day: str, expired: list[str] | None) -> str:
    """A core review report as the weekly run writes it, with its expired list."""
    meta = {"kind": core_review.REPORT_KIND, "actionable": 1, "core_count": 1,
            "by_op": {"PROPOSE_DEMOTE": 1}}
    if expired is not None:
        meta["expired"] = expired
    (mem / "logs").mkdir(exist_ok=True)
    rel = core_review.report_path(day)
    (mem / rel).write_text(frontmatter.dumps(frontmatter.Post("report", **meta)) + "\n")
    return rel


# ── the line ────────────────────────────────────────────────────────────────


def test_one_lapsed_core_memory_names_the_count_and_the_review(mem):
    _write(mem, _LAPSED, type="Decision", expires_at=_iso(3))
    _write(mem, "insights/current.md", expires_at=_iso(-100))
    core_review.main([])
    rel = core_review.report_path(_iso(0)[:10])

    digest = build_context_digest(project="alpha")

    row = digest["core_lapsed"]
    assert row["count"] == 1 and row["file"] == rel
    assert row["summary"].startswith("1 core memory in scope has lapsed (expires_at passed)")
    assert "this core review names it." in row["summary"]
    assert [r["file"] for r in digest["core_memories"]] == ["insights/current.md"]
    text = format_context_digest(digest)
    assert f"### {CORE_LAPSED_LABEL}\n- [{rel}] 1 core memory in scope has lapsed" in text


def test_no_line_when_nothing_has_lapsed(mem):
    _write(mem, "insights/current.md", expires_at=_iso(-100))
    _write(mem, "insights/forever.md")
    core_review.main([])

    digest = build_context_digest(project="alpha")

    assert "core_lapsed" not in digest
    assert CORE_LAPSED_LABEL not in format_context_digest(digest)


def test_with_no_report_naming_them_the_line_still_counts(mem):
    _write(mem, _LAPSED, type="Decision", expires_at=_iso(3))
    _write(mem, "insights/old.md", expires_at=_iso(40))
    # A report from before the lapse lists neither; an older-format report
    # carries no expired list at all.
    _report(mem, "2026-11-01", [])
    _report(mem, "2026-11-08", None)

    row = build_context_digest()["core_lapsed"]

    assert "file" not in row and row["count"] == 2
    assert row["summary"] == (
        "2 core memories in scope have lapsed (expires_at passed) and are no longer "
        "injected; no core review names them yet: `palinode review --core` lists them."
    )
    assert f"### {CORE_LAPSED_LABEL}\n- 2 core memories" in format_context_digest(
        build_context_digest()
    )


def test_the_newest_review_that_names_one_is_the_pointer(mem):
    _write(mem, _LAPSED, type="Decision", expires_at=_iso(30))
    _write(mem, "insights/old.md", expires_at=_iso(3))
    _report(mem, "2026-11-01", [_LAPSED])
    named = _report(mem, "2026-11-08", [_LAPSED, "insights/old.md"])
    # Newer, but names neither: a pointer to it would send the reader nowhere.
    _report(mem, "2026-11-15", ["insights/someone-else.md"])

    row = build_context_digest()["core_lapsed"]

    assert row["file"] == named
    assert "this core review names them." in row["summary"]


def test_a_review_naming_some_says_how_many(mem):
    _write(mem, _LAPSED, type="Decision", expires_at=_iso(30))
    _write(mem, "insights/old.md", expires_at=_iso(3))
    named = _report(mem, "2026-11-08", [_LAPSED])

    row = build_context_digest()["core_lapsed"]

    assert row["file"] == named
    assert "this core review names 1 of them." in row["summary"]


def test_the_report_lists_the_expired_memories(mem):
    _write(mem, _LAPSED, type="Decision", expires_at=_iso(3))
    _write(mem, "insights/current.md", expires_at=_iso(-100))

    meta = frontmatter.loads(core_review.render_report(core_review.run_core_review())).metadata

    assert meta["expired"] == [_LAPSED]


def test_another_projects_lapsed_core_memory_is_not_counted(app):
    root = Path(config.memory_dir)
    _write(root, _LAPSED, type="Decision", expires_at=_iso(3), entities=["project/alpha"])
    _write(root, "decisions/beta-rule.md", type="Decision", expires_at=_iso(3),
           entities=["project/beta"])

    body = app.post("/context/prime", json={"project": "alpha"}).json()

    assert body["core_lapsed"]["count"] == 1


def test_the_line_survives_a_budget_that_drops_every_row(mem, monkeypatch):
    _write(mem, _LAPSED, type="Decision", expires_at=_iso(3))
    for i in range(5):
        _write(mem, f"insights/rule-{i}.md", expires_at=_iso(-100))
    # A cap smaller than the scaffolding: every row is withheld, and the
    # reserved lines are what is left.
    monkeypatch.setattr(config.context, "injection_max_chars", 1)
    monkeypatch.setattr(config.context, "injection_max_tokens", 0)

    digest = build_context_digest()

    assert digest["core_memories"] == []
    assert digest["_budget"]["omitted"] == 5
    assert digest["core_lapsed"]["count"] == 1
    assert "1 core memory in scope has lapsed" in format_context_digest(digest)


# ── surfaces ────────────────────────────────────────────────────────────────


def _lapsed_store() -> None:
    _write(Path(config.memory_dir), _LAPSED, type="Decision", expires_at=_iso(3))


def test_rest_prime_carries_the_line(app):
    _lapsed_store()

    body = app.post("/context/prime", json={"cwd": "/w/orbit"}).json()

    assert body["core_lapsed"]["count"] == 1
    assert body["core_lapsed"]["summary"].startswith("1 core memory in scope has lapsed")


def test_mcp_session_init_carries_the_line(app, monkeypatch):
    _lapsed_store()
    import httpx

    monkeypatch.setattr(mcp, "_http_transport", httpx.ASGITransport(app=app.app))
    monkeypatch.setattr(mcp, "_http_client", None)
    monkeypatch.setattr(mcp, "_http_client_loop", None)

    async def call():
        try:
            return await mcp._dispatch_tool("palinode_session_init", {"cwd": "/w/orbit"})
        finally:
            await mcp._close_http()

    text = asyncio.run(call())[0].text

    assert f"### {CORE_LAPSED_LABEL}\n- 1 core memory in scope has lapsed" in text


def test_cli_prime_carries_the_line(app, monkeypatch):
    _lapsed_store()
    monkeypatch.setattr(api_client, "client", _cli_http_client(app))

    result = CliRunner().invoke(cli_main, ["prime", "--cwd", "/w/orbit", "--format", "text"])

    assert result.exit_code == 0, result.output
    assert CORE_LAPSED_LABEL in result.output
    assert "1 core memory in scope has lapsed" in " ".join(result.output.split())


def test_cli_prime_json_carries_the_key(app, monkeypatch):
    _lapsed_store()
    monkeypatch.setattr(api_client, "client", _cli_http_client(app))

    result = CliRunner().invoke(cli_main, ["prime", "--cwd", "/w/orbit", "--format", "json"])

    assert result.exit_code == 0, result.output
    assert '"core_lapsed"' in result.output
