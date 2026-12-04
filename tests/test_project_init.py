"""``palinode project init``: a project record and the status file consolidation compacts into.

Real filesystem, real git and real SQLite under ``tmp_path``; the embedder and
the content scanner are stubs. Every surface is driven through its real entry
point: the REST route, the MCP dispatcher and the click command, with the MCP
and CLI HTTP hops answered by the real API in-process.
"""
from __future__ import annotations

import asyncio
import importlib
import json
import logging
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import frontmatter
import httpx
import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

import palinode.api.server as srv
import palinode.mcp as mcp
from palinode.api.server import app
from palinode.cli import main as cli_main
from palinode.cli._api import PalinodeAPI
from palinode.consolidation import runner, status_doc
from palinode.consolidation.fact_ids import count_body_facts
from palinode.core import store
from palinode.core.config import config
from palinode.core.project_record import ProjectInitError, init_project

# The package binds the click group to the name ``project``, shadowing the module.
project_cli = importlib.import_module("palinode.cli.project")

_FAKE_VECTOR = [0.0] * 1024
_SLUG = "orbit"


def _git(mem: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(mem), *args], check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture()
def mem(tmp_path, monkeypatch) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    _git(tmp_path, "config", "user.email", "t@t.test")
    _git(tmp_path, "config", "user.name", "test")
    monkeypatch.setattr(config, "memory_dir", str(tmp_path))
    monkeypatch.setattr(config, "db_path", str(tmp_path / ".palinode.db"))
    monkeypatch.setattr(config.git, "auto_commit", True)
    monkeypatch.setattr(config.git, "auto_push", False)
    srv._rate_counters.clear()
    store.init_db()
    with (
        patch("palinode.core.store.scan_memory_content", return_value=(True, "OK")),
        patch("palinode.core.embedder.embed", return_value=_FAKE_VECTOR),
    ):
        yield tmp_path
    srv._rate_counters.clear()


def _commits(mem: Path) -> list[str]:
    try:
        return _git(mem, "log", "--format=%s").splitlines()
    except subprocess.CalledProcessError:
        return []  # no commits yet


def _record(mem: Path) -> Path:
    return mem / "projects" / f"{_SLUG}.md"


def _status(mem: Path) -> Path:
    return mem / "projects" / f"{_SLUG}-status.md"


# ── the capability ───────────────────────────────────────────────────────────


def test_init_creates_the_record_and_the_status_file(mem):
    result = init_project(_SLUG, source="cli")

    assert result["record"] == {
        "file": f"projects/{_SLUG}.md", "state": "created", "git_committed": True,
    }
    assert result["status"] == {
        "file": f"projects/{_SLUG}-status.md", "state": "created", "git_committed": True,
    }

    record = frontmatter.load(_record(mem))
    assert record["type"] == "ProjectSnapshot"
    assert record["record_kind"] == "project-record"
    assert record["update_policy"] == "replace"
    assert record["title"] == f"{_SLUG} — project record"
    assert record["entities"] == [f"project/{_SLUG}"]
    assert record["source"] == "cli"
    assert "core" not in record.metadata, "init never decides core"
    for heading in ("## What it is", "## Repo and remotes", "## Where it runs",
                    "## Rules", "## Current state"):
        assert heading in record.content
    assert "This record is the pointer, not the state." in record.content

    status = frontmatter.load(_status(mem))
    assert status["type"] == "ProjectSnapshot"
    assert status["layer"] == "status"
    assert status["entities"] == [f"project/{_SLUG}"]
    assert "core" not in status.metadata
    assert "record_kind" not in status.metadata, "the status layer is not the record"
    assert "update_policy" not in status.metadata, (
        "a replace document cannot be compacted into history"
    )


def test_every_write_is_committed(mem):
    init_project(_SLUG)

    subjects = _commits(mem)
    assert f"palinode auto-save: projects/{_SLUG}.md" in subjects
    assert f"palinode project-init: projects/{_SLUG}-status.md" in subjects
    assert _git(mem, "status", "--porcelain", "--", "projects") == ""


def test_a_second_run_is_a_no_op(mem):
    init_project(_SLUG)
    before = (_record(mem).read_bytes(), _status(mem).read_bytes(), _commits(mem))

    result = init_project(_SLUG)

    assert result["record"] == {"file": f"projects/{_SLUG}.md", "state": "exists"}
    assert result["status"] == {"file": f"projects/{_SLUG}-status.md", "state": "exists"}
    assert (_record(mem).read_bytes(), _status(mem).read_bytes(), _commits(mem)) == before


def test_an_existing_record_is_left_alone_and_the_missing_status_file_is_created(mem):
    (mem / "projects").mkdir()
    _record(mem).write_text("---\ntype: ProjectSnapshot\n---\n\nHand-written.\n")
    before = _record(mem).read_bytes()

    result = init_project(_SLUG)

    assert result["record"]["state"] == "exists"
    assert result["status"]["state"] == "created"
    assert _record(mem).read_bytes() == before


@pytest.mark.parametrize("slug", [
    "../orbit", "a/b", "/abs", "ORBIT", "", "a--b", "-a", "a-", "a_b", "a.b", "a b", "..",
])
def test_a_bad_slug_is_rejected_and_writes_nothing(mem, slug):
    with pytest.raises(ProjectInitError, match="invalid project slug"):
        init_project(slug)

    assert not (mem / "projects").exists()
    assert _commits(mem) == []


def test_the_status_file_is_already_in_the_shape_the_writers_keep(mem):
    """``repair-status`` and the consolidation writer find nothing to change in it."""
    init_project(_SLUG)
    content = _status(mem).read_text(encoding="utf-8")

    _, report = status_doc.repair_status_doc(content)

    assert not report["changed"], report
    assert count_body_facts(str(_status(mem))) == (1, 1), "one line, and it is addressable"


# ── consolidation ────────────────────────────────────────────────────────────


@pytest.fixture()
def notes(mem):
    """A daily note about the project, and the prompts a pass reads."""
    prompts = mem / "specs" / "prompts"
    prompts.mkdir(parents=True)
    (prompts / "compaction.md").write_text("prompt\n")
    (prompts / "nightly-consolidation.md").write_text("prompt\n")
    (mem / "daily").mkdir()
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    (mem / "daily" / f"{today}.md").write_text(
        f"---\nid: d\n---\n\nWork on project/{_SLUG} today.\n"
    )
    return mem


def _no_ops(_system: str, _user: str) -> tuple[str, str]:
    return "[]", "stub"


def test_without_a_record_the_group_is_skipped_and_the_log_names_the_remedy(notes, caplog):
    with caplog.at_level(logging.INFO, logger="palinode.consolidation"):
        result = runner.run_consolidation(dry_run=True, llm_fn=_no_ops)

    assert result["skipped_no_target_projects"] == [_SLUG]
    line = next(r.getMessage() for r in caplog.records if "no project document" in r.getMessage())
    assert _SLUG in line
    assert "palinode project init <slug>" in line


def test_the_nightly_skip_line_names_the_remedy_too(notes, caplog):
    with caplog.at_level(logging.INFO, logger="palinode.consolidation"):
        runner.run_nightly(dry_run=True, llm_fn=_no_ops)

    assert any("palinode project init <slug>" in r.getMessage() for r in caplog.records)


def test_after_init_the_target_is_the_status_file_and_the_group_is_not_skipped(notes):
    init_project(_SLUG)

    assert runner._target_file_for(_SLUG) == str(_status(notes))

    seen: list[str] = []

    def _tracking(_system: str, user: str) -> tuple[str, str]:
        seen.append(user)
        return "[]", "stub"

    result = runner.run_consolidation(dry_run=True, llm_fn=_tracking)

    assert _SLUG not in result.get("skipped_no_target_projects", [])
    assert _SLUG not in result.get("skipped_untagged_projects", [])
    assert len(seen) == 1, "the project's notes reached the proposal step"


# ── an emptied status layer ──────────────────────────────────────────────────


def _empty_the_status_layer(mem: Path) -> str:
    """Leave the status file as a pass that archived the seed would: seed archived, log line kept.

    Written by hand because the executor now refuses this archive; the shape is
    what it wrote before the floor existed. Returns the archived seed's id.
    """
    path = _status(mem)
    text = path.read_text(encoding="utf-8")
    (seed,) = [line for line in text.splitlines() if "<!-- fact:" in line]
    seed_id = seed.split("<!-- fact:")[1].split(" -->")[0]
    text = text.replace(f"{seed}\n", "")
    text += "\n## Consolidation Log\n\n### 2026-11-27\n- [ARCHIVE] (unresolved): stale and redundant\n"
    path.write_text(text, encoding="utf-8")
    (mem / "projects" / f"{_SLUG}-history.md").write_text(
        "---\ncategory: history\ncore: false\nstatus: archived\n---\n\n# History\n\n"
        f"- [2026-11-27 03:00] Archived: seed (reason: stale) <!-- fact:{seed_id} -->\n",
        encoding="utf-8",
    )
    _git(mem, "add", "projects")
    _git(mem, "commit", "-q", "-m", "compaction 2026-11-27 — 0u 0m 0s 1a")
    assert count_body_facts(str(path))[1] == 0
    return seed_id


def test_a_status_layer_with_no_live_fact_is_reseeded_then_left_alone(mem):
    init_project(_SLUG)
    archived_id = _empty_the_status_layer(mem)
    record_before = _record(mem).read_bytes()

    result = init_project(_SLUG)

    assert result["record"] == {"file": f"projects/{_SLUG}.md", "state": "exists"}
    assert result["status"] == {
        "file": f"projects/{_SLUG}-status.md", "state": "reseeded", "git_committed": True,
    }
    assert _record(mem).read_bytes() == record_before
    text = _status(mem).read_text(encoding="utf-8")
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    (seed,) = [line for line in text.splitlines() if "<!-- fact:" in line]
    assert seed.startswith(f"- [{today}] Status layer created by `palinode project init {_SLUG}`")
    assert f"fact:{archived_id} " not in seed, "the new seed does not re-address the archived one"
    assert text.index(seed) < text.index("## Consolidation Log"), "the seed sits above the log"
    assert "- [ARCHIVE] (unresolved): stale and redundant" in text
    assert frontmatter.loads(text)["memory_count"] == 1
    assert _commits(mem)[0] == f"palinode project-init: reseed projects/{_SLUG}-status.md"
    assert _git(mem, "status", "--porcelain", "--", "projects") == ""

    after = (_status(mem).read_bytes(), _commits(mem))
    again = init_project(_SLUG)

    assert again["status"] == {"file": f"projects/{_SLUG}-status.md", "state": "exists"}
    assert (_status(mem).read_bytes(), _commits(mem)) == after


def test_a_status_file_with_untagged_bullets_is_not_reseeded(mem):
    """Its remedy is bootstrap-ids; a seed would hide it from the untagged warning."""
    (mem / "projects").mkdir()
    _status(mem).write_text(
        "---\nid: projects-orbit-status\n---\n\n- [2026-01-01] An untagged session line.\n",
        encoding="utf-8",
    )
    before = _status(mem).read_bytes()

    result = init_project(_SLUG)

    assert result["status"] == {"file": f"projects/{_SLUG}-status.md", "state": "exists"}
    assert _status(mem).read_bytes() == before


def test_after_a_reseed_the_nightly_pass_targets_the_project(notes):
    init_project(_SLUG)
    _empty_the_status_layer(notes)

    skipped = runner.run_nightly(dry_run=True, llm_fn=_no_ops)
    assert _SLUG in skipped.get("skipped_untagged_projects", []), "emptied, it is skipped"

    init_project(_SLUG)
    seen: list[str] = []

    def _tracking(_system: str, user: str) -> tuple[str, str]:
        seen.append(user)
        return "[]", "stub"

    result = runner.run_nightly(dry_run=True, llm_fn=_tracking)

    assert _SLUG not in result.get("skipped_untagged_projects", [])
    assert _SLUG not in result.get("skipped_no_target_projects", [])
    assert len(seen) == 1, "the project's notes reached the proposal step"


def test_cli_reports_a_reseed(cli_via_api, mem):
    init_project(_SLUG)
    _empty_the_status_layer(mem)

    result = CliRunner().invoke(cli_main, ["project", "init", _SLUG, "--format", "text"])

    assert result.exit_code == 0, result.output
    assert f"projects/{_SLUG}-status.md: reseeded" in result.output


# ── surfaces ─────────────────────────────────────────────────────────────────


@pytest.fixture()
def client(mem):
    with TestClient(app, raise_server_exceptions=True) as c:
        yield c


def test_api_creates_both_files(client, mem):
    resp = client.post("/project/init", json={"slug": _SLUG}, headers={"X-Palinode-Source": "cli"})

    assert resp.status_code == 200, resp.text
    assert resp.json()["record"]["state"] == "created"
    assert resp.json()["status"]["state"] == "created"
    assert frontmatter.load(_record(mem))["source"] == "cli", "the source header is the provenance"

    again = client.post("/project/init", json={"slug": _SLUG})
    assert again.status_code == 200
    assert {again.json()[k]["state"] for k in ("record", "status")} == {"exists"}


def test_api_refuses_a_bad_slug(client, mem):
    resp = client.post("/project/init", json={"slug": "../etc"})

    assert resp.status_code == 400
    assert "invalid project slug" in resp.json()["detail"]
    assert not (mem / "projects").exists()


def test_api_refuses_an_unknown_field(client):
    resp = client.post("/project/init", json={"slug": _SLUG, "core": True})

    assert resp.status_code == 422


@pytest.fixture()
def mcp_via_api(client, monkeypatch):
    async def post(path, json=None, timeout=30.0):
        return client.post(path, json=json)

    monkeypatch.setattr(mcp, "_post", post)


def _mcp(arguments: dict) -> str:
    return asyncio.run(mcp._dispatch_tool("palinode_project_init", arguments))[0].text


def test_mcp_creates_both_files(mcp_via_api, mem):
    data = json.loads(_mcp({"slug": _SLUG}))

    assert data["record"]["state"] == "created"
    assert data["status"]["state"] == "created"
    assert _record(mem).is_file() and _status(mem).is_file()


def test_mcp_reports_a_bad_slug_as_a_failure(mcp_via_api, mem):
    text = _mcp({"slug": "a/b"})

    assert text.startswith("Project init failed")
    assert mcp._is_error_result([mcp.types.TextContent(type="text", text=text)])
    assert not (mem / "projects").exists()


def test_mcp_tool_is_not_core(mem):
    assert "palinode_project_init" not in mcp.CORE_TOOL_NAMES


@pytest.fixture()
def cli_via_api(client, monkeypatch):
    """The CLI's HTTP client, answered by the real API in-process."""

    def relay(request: httpx.Request) -> httpx.Response:
        answer = client.request(request.method, request.url.path, content=request.content,
                                headers={"content-type": "application/json"})
        return httpx.Response(answer.status_code, content=answer.content,
                              headers={"content-type": "application/json"})

    http = httpx.Client(transport=httpx.MockTransport(relay), base_url="http://test")
    monkeypatch.setattr(project_cli, "api_client", PalinodeAPI(client=http))
    yield
    http.close()


def test_cli_creates_both_files_then_reports_them_existing(cli_via_api, mem):
    first = CliRunner().invoke(cli_main, ["project", "init", _SLUG, "--format", "json"])
    assert first.exit_code == 0, first.output
    assert json.loads(first.output)["status"]["state"] == "created"

    second = CliRunner().invoke(cli_main, ["project", "init", _SLUG, "--format", "text"])
    assert second.exit_code == 0, second.output
    assert f"projects/{_SLUG}.md: exists" in second.output
    assert f"projects/{_SLUG}-status.md: exists" in second.output


def test_cli_text_output_on_create(cli_via_api, mem):
    result = CliRunner().invoke(cli_main, ["project", "init", _SLUG, "--format", "text"])

    assert result.exit_code == 0, result.output
    assert f"projects/{_SLUG}.md: created" in result.output
    assert f"projects/{_SLUG}-status.md: created" in result.output


def test_cli_rejects_a_bad_slug(cli_via_api, mem):
    result = CliRunner().invoke(cli_main, ["project", "init", "Bad/Slug"])

    assert result.exit_code == 1
    assert "invalid project slug" in result.output
    assert not (mem / "projects").exists()
