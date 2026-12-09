"""After ``project init``: who may write a project record, and how.

Three rules keep the record a pointer and not the state:

* consolidation never compacts into a project record, falling back to
  ``<slug>.md`` only when it is a legacy project file with no ``record_kind``;
  a project the capture controls exclude is reported as excluded, not told to
  run ``project init``;
* session-end moves the record's pointer (``last_activity``, ``latest_snapshot``)
  in the frontmatter, leaves the body byte for byte, and never creates a record;
* a path save writes ``type`` into an untyped legacy file only on an explicit
  ``set_type`` opt-in.

Real filesystem, real git and real SQLite under ``tmp_path``; the embedder and
the content scanner are stubs (the ``mem`` fixture of ``test_project_init``).
"""
# ruff: noqa: F811
from __future__ import annotations

import asyncio
import importlib
import logging
import re
from pathlib import Path

import frontmatter
import httpx
import pytest
import yaml
from click.testing import CliRunner

import palinode.mcp as mcp
from palinode.cli import main as cli_main
from palinode.cli._api import PalinodeAPI
from palinode.consolidation import runner
from palinode.core.capture_policy import update_capture_policy
from palinode.core.parser import FRONTMATTER_RE, split_frontmatter
from palinode.core.project_record import init_project
from palinode.core.save import SaveValidationError, save_memory
from test_project_init import (  # noqa: F401  (fixtures are used by name)
    _SLUG,
    _commits,
    _git,
    _no_ops,
    _record,
    _status,
    client,
    mcp_via_api,
    mem,
    notes,
)

save_cli = importlib.import_module("palinode.cli.save")


def _write(mem: Path, rel: str, text: str) -> Path:
    path = mem / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _fact_line(mem: Path, rel: str) -> None:
    """Give a document one addressable fact, so the untagged skip stays out of the way."""
    with (mem / rel).open("a", encoding="utf-8") as fh:
        fh.write("\n- A fact. <!-- fact:f-1 -->\n")


def _record_only(mem: Path) -> None:
    """A project record and no status layer: the stopgap shape a store can hold."""
    init_project(_SLUG)
    _status(mem).unlink()
    _fact_line(mem, f"projects/{_SLUG}.md")


# ── 1 · consolidation never writes into a project record ─────────────────────


def test_with_a_status_file_the_target_is_the_status_file(notes):
    init_project(_SLUG)

    assert runner._resolve_target(_SLUG) == (str(_status(notes)), None)


def test_a_record_alone_is_no_target(notes):
    _record_only(notes)

    assert runner._resolve_target(_SLUG) == (None, runner.NO_DOCUMENT)
    assert runner._target_file_for(_SLUG) is None


def test_a_project_index_is_no_target(notes):
    # An index under a project's name, with no status layer beside it: the
    # one path by which consolidation could rewrite an index body.
    _write(
        notes, f"projects/{_SLUG}.md",
        "---\ntype: ProjectSnapshot\nrecord_kind: project-index\n---\n\n"
        "- alpha, active. <!-- fact:f-1 -->\n",
    )

    assert runner._resolve_target(_SLUG) == (None, runner.NO_DOCUMENT)
    assert runner._target_file_for(_SLUG) is None


def test_a_record_alone_is_skipped_with_the_init_remedy(notes, caplog):
    _record_only(notes)
    before = _record(notes).read_bytes()

    with caplog.at_level(logging.INFO, logger="palinode.consolidation"):
        result = runner.run_consolidation(dry_run=True, llm_fn=_no_ops)

    assert result["skipped_no_target_projects"] == [_SLUG]
    assert "skipped_excluded_projects" not in result
    line = next(r.getMessage() for r in caplog.records if "no project document" in r.getMessage())
    assert _SLUG in line and "palinode project init <slug>" in line
    assert _record(notes).read_bytes() == before


def test_a_real_pass_leaves_a_lone_record_untouched(notes, monkeypatch):
    """Without the guard, the fallback would make the record the target."""
    _record_only(notes)
    before = _record(notes).read_bytes()

    def _would_rewrite(_system: str, _user: str) -> tuple[str, str]:
        return '[{"op": "UPDATE", "id": "f-1", "new_text": "Rewritten."}]', "stub"

    result = runner.run_consolidation(llm_fn=_would_rewrite)

    assert result["skipped_no_target_projects"] == [_SLUG]
    assert result["projects_compacted"] == 0
    assert _record(notes).read_bytes() == before


def test_a_legacy_project_file_is_still_the_target(notes):
    """No ``record_kind``: a store from before records keeps consolidating."""
    legacy = _write(notes, f"projects/{_SLUG}.md", "---\nid: projects-orbit\n---\n\nLegacy.\n")
    _fact_line(notes, f"projects/{_SLUG}.md")
    seen: list[str] = []

    def _tracking(_system: str, user: str) -> tuple[str, str]:
        seen.append(user)
        return "[]", "stub"

    result = runner.run_consolidation(dry_run=True, llm_fn=_tracking)

    assert runner._target_file_for(_SLUG) == str(legacy)
    assert _SLUG not in result.get("skipped_no_target_projects", [])
    assert len(seen) == 1


def _target_names_an_excluded_project(mem: Path) -> None:
    """The status layer also carries an excluded project's ref.

    A note that names an excluded project is dropped before grouping, so the
    controls reach target selection through the target's own frontmatter.
    """
    init_project(_SLUG)
    post = frontmatter.load(_status(mem))
    post["entities"] = [*post["entities"], "project/secret"]
    _status(mem).write_text(frontmatter.dumps(post) + "\n", encoding="utf-8")
    update_capture_policy(excluded_projects=["secret"])


def test_a_project_the_controls_exclude_is_reported_as_excluded_not_told_to_init(notes, caplog):
    _target_names_an_excluded_project(notes)
    assert runner._resolve_target(_SLUG) == (None, runner.EXCLUDED)

    with caplog.at_level(logging.INFO, logger="palinode.consolidation"):
        result = runner.run_consolidation(dry_run=True, llm_fn=_no_ops)

    assert result["skipped_excluded_projects"] == [_SLUG]
    assert result["groups_skipped_excluded"] == 1
    assert _SLUG not in result.get("skipped_no_target_projects", [])
    assert result["projects_skipped"] >= 1
    excluded = [r.getMessage() for r in caplog.records if "capture controls" in r.getMessage()]
    assert excluded and _SLUG in excluded[0]
    assert "project init" not in excluded[0]
    no_doc = [r.getMessage() for r in caplog.records if "no project document" in r.getMessage()]
    assert not any(_SLUG in line for line in no_doc), no_doc


def test_the_nightly_reports_and_holds_an_excluded_project_too(notes):
    _target_names_an_excluded_project(notes)

    result = runner.run_nightly(dry_run=True, llm_fn=_no_ops)

    assert result["skipped_excluded_projects"] == [_SLUG]
    assert _SLUG not in result.get("projects_resolved", [])


# ── 2 · session-end keeps the record's pointer current ───────────────────────


def _session_end(client, **fields):
    body = {"summary": "Wired the record pointer.", "decisions": [], "blockers": [],
            "project": _SLUG, **fields}
    resp = client.post("/session-end", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _meta(path: Path) -> dict:
    """The frontmatter as YAML reads it, keys in file order."""
    match = FRONTMATTER_RE.match(path.read_text(encoding="utf-8"))
    assert match, path
    return yaml.safe_load(match.group(1))


def _body(path: Path) -> str:
    return split_frontmatter(path.read_text(encoding="utf-8"))[1]


def test_session_end_moves_only_the_pointer_and_keeps_the_body(client, mem):
    init_project(_SLUG)
    meta_before, body_before = _meta(_record(mem)), _body(_record(mem))

    data = _session_end(client)

    meta_after = _meta(_record(mem))
    changed = {k for k in meta_before.keys() | meta_after.keys()
               if meta_before.get(k) != meta_after.get(k)}
    assert changed == {"last_activity", "latest_snapshot"}
    assert _body(_record(mem)) == body_before, "the body is byte for byte"
    assert list(meta_after)[: len(meta_before)] == list(meta_before), "key order kept"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T[\d:.]+Z", meta_after["last_activity"])
    snapshot = meta_after["latest_snapshot"]
    assert snapshot.startswith(f"projects/session-end-{data['daily_file'][6:16]}-{_SLUG}-")
    assert (mem / snapshot).resolve() == Path(data["individual_file"]).resolve()
    assert data["record_file"] == f"projects/{_SLUG}.md"


def test_the_pointer_is_committed_with_the_session_end(client, mem):
    init_project(_SLUG)

    _session_end(client)

    subject = _commits(mem)[0]
    assert subject.startswith("palinode session-end:")
    in_commit = _git(mem, "show", "--name-only", "--format=", "HEAD").split()
    assert f"projects/{_SLUG}.md" in in_commit
    assert _git(mem, "status", "--porcelain", "--", f"projects/{_SLUG}.md") == ""


def test_a_second_session_moves_the_pointer_again(client, mem):
    init_project(_SLUG)
    _session_end(client)
    first = _meta(_record(mem))["latest_snapshot"]

    _session_end(client, summary="A different session, a different note.")

    assert _meta(_record(mem))["latest_snapshot"] != first


def test_without_a_record_session_end_creates_none(client, mem):
    data = _session_end(client)

    assert not _record(mem).exists()
    assert data["record_file"] is None


def test_a_legacy_project_file_is_not_a_record_and_is_left_alone(client, mem):
    legacy = _write(mem, f"projects/{_SLUG}.md", "---\nid: projects-orbit\n---\n\nLegacy.\n")
    before = legacy.read_bytes()

    data = _session_end(client)

    assert legacy.read_bytes() == before
    assert data["record_file"] is None


def test_a_dry_run_names_the_record_and_writes_nothing(client, mem):
    init_project(_SLUG)
    before = _record(mem).read_bytes()

    data = _session_end(client, dry_run=True)

    assert data["record_file"] == f"projects/{_SLUG}.md"
    assert _record(mem).read_bytes() == before


# ── 3 · a path save types an untyped legacy file only on opt-in ──────────────

_LEGACY = "projects/legacy-app.md"
_LEGACY_BODY = "# legacy-app\n\nWhat it is: the app from before types."


def _legacy(mem: Path) -> Path:
    return _write(mem, _LEGACY, f"---\nid: projects-legacy-app\ntitle: Legacy app\n---\n\n{_LEGACY_BODY}\n")


def test_without_the_opt_in_the_old_refusal_stands(client, mem):
    path = _legacy(mem)
    before = path.read_bytes()

    resp = client.post("/save", json={"content": _LEGACY_BODY, "type": "ProjectSnapshot", "path": _LEGACY})

    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert "holds a file with no `type`; a path save will not change it to type 'ProjectSnapshot'" in detail
    assert "set_type" in detail, "the refusal names the opt-in"
    assert path.read_bytes() == before


def test_with_the_opt_in_the_type_is_written_and_the_body_kept(client, mem):
    _legacy(mem)

    resp = client.post("/save", json={
        "content": _LEGACY_BODY, "type": "ProjectSnapshot", "path": _LEGACY, "set_type": True,
    })

    assert resp.status_code == 200, resp.text
    post = frontmatter.load(mem / _LEGACY)
    assert post["type"] == "ProjectSnapshot"
    assert post["title"] == "Legacy app", "the legacy frontmatter is carried"
    assert post.content == _LEGACY_BODY


def test_an_appending_opt_in_keeps_the_legacy_body_verbatim(client, mem):
    _legacy(mem)

    resp = client.post("/save", json={
        "content": "A new line.", "type": "ProjectSnapshot", "path": _LEGACY,
        "set_type": True, "update_policy": "append",
    })

    assert resp.status_code == 200, resp.text
    post = frontmatter.load(mem / _LEGACY)
    assert post["type"] == "ProjectSnapshot"
    assert post.content.startswith(_LEGACY_BODY)
    assert "A new line." in post.content


def test_the_opt_in_never_changes_an_existing_type(mem):
    _write(mem, "decisions/keep.md", "---\ntype: Decision\n---\n\nkept\n")

    with pytest.raises(SaveValidationError, match="only types a file that has no type"):
        save_memory(content="x", type="Insight", path="decisions/keep.md", set_type=True)


def test_the_opt_in_never_types_a_daily_note(mem):
    daily = _write(mem, "daily/2026-11-27.md", "## Session End\n\nlog\n")
    before = daily.read_bytes()

    with pytest.raises(SaveValidationError, match="never types a daily note"):
        save_memory(content="x", type="Decision", path="daily/2026-11-27.md", set_type=True)
    assert daily.read_bytes() == before


def test_the_opt_in_needs_a_path(mem):
    with pytest.raises(SaveValidationError, match="only to a path save"):
        save_memory(content="x", type="Insight", slug="s", set_type=True)


def test_mcp_keeps_the_refusal_and_does_not_advertise_the_opt_in(mcp_via_api, mem):
    """MCP's save schema is at its size budget, so the flag is CLI, REST and plugin only."""
    path = _legacy(mem)
    before = path.read_bytes()
    save_tool = next(t for t in mcp._all_tools() if t.name == "palinode_save")

    refused = asyncio.run(mcp._dispatch_tool("palinode_save", {
        "content": _LEGACY_BODY, "type": "ProjectSnapshot", "path": _LEGACY,
    }))[0].text

    assert "set_type" not in save_tool.input_schema["properties"]
    assert refused.startswith("Save failed"), refused
    assert path.read_bytes() == before


@pytest.fixture()
def save_cli_via_api(client, monkeypatch):
    def relay(request: httpx.Request) -> httpx.Response:
        answer = client.request(request.method, request.url.path, content=request.content,
                                headers={"content-type": "application/json"})
        return httpx.Response(answer.status_code, content=answer.content,
                              headers={"content-type": "application/json"})

    http = httpx.Client(transport=httpx.MockTransport(relay), base_url="http://test")
    monkeypatch.setattr(save_cli, "api_client", PalinodeAPI(client=http))
    yield
    http.close()


def test_cli_types_a_legacy_file_on_opt_in(save_cli_via_api, mem):
    _legacy(mem)
    args = ["save", "--type", "ProjectSnapshot", "--path", _LEGACY, "--format", "json"]

    refused = CliRunner().invoke(cli_main, [*args, _LEGACY_BODY])
    saved = CliRunner().invoke(cli_main, [*args, "--set-type", _LEGACY_BODY])

    assert refused.exit_code != 0
    assert saved.exit_code == 0, saved.output
    assert frontmatter.load(mem / _LEGACY)["type"] == "ProjectSnapshot"
