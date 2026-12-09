"""Placeholder refs: a save refuses one, lint lists the files that carry one.

A placeholder ref (``project/repo``, ``project/test``, ``person/user``) names
nobody in particular. The save path every surface shares refuses it, naming the
ref and saying what to pass instead, and writes nothing. It never rewrites one.
The list is data: a seeded set, case-insensitive, that a store extends with
``write.placeholder_refs``.

Only what the caller passed is judged. A project that scope resolution produced
(session-end in a folder named ``test``) or a correction inferred from its
target is not the caller's, and must not make an otherwise valid write fail.

Real files and real SQLite under ``tmp_path``; lexical retrieval, so no model
is contacted. The cross-surface half is ``test_placeholder_refs_surfaces.py``.
"""
from __future__ import annotations

from unittest.mock import Mock

import frontmatter
import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from palinode.api.server import app as api_app
from palinode.cli.lint import api_client as lint_api_client
from palinode.cli.lint import lint as lint_command
from palinode.core import embedder, store
from palinode.core.config import config
from palinode.core.lint import run_lint_pass
from palinode.core.placeholder_refs import (
    SEEDED_PLACEHOLDER_REFS,
    is_placeholder_ref,
    placeholder_refusal,
)
from palinode.core.project_record import init_project
from palinode.core.save import SaveValidationError, save_memory
from palinode.corrections.review import preview_correction


@pytest.fixture()
def mem(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "memory_dir", str(tmp_path))
    monkeypatch.setattr(config, "db_path", str(tmp_path / ".palinode.db"))
    monkeypatch.setattr(config.search, "retrieval_mode", "lexical")
    monkeypatch.setattr(config.git, "auto_commit", False)
    monkeypatch.setattr(config.write, "placeholder_refs", [])
    monkeypatch.delenv("PALINODE_SOURCE", raising=False)
    no_model = Mock(side_effect=AssertionError("a model was contacted"))
    monkeypatch.setattr(embedder, "embed", no_model)
    store.init_db()
    return tmp_path


def _save(**kwargs):
    kwargs.setdefault("type", "Insight")
    kwargs.setdefault("source", "claude-code")
    kwargs.setdefault("content", "A note about the build.")
    return save_memory(**kwargs)


def _written(mem) -> list[str]:
    return sorted(
        str(p.relative_to(mem)) for p in mem.rglob("*.md")
    )


# ── the list ─────────────────────────────────────────────────────────────────


def test_the_seeded_list_is_the_built_in_set():
    assert SEEDED_PLACEHOLDER_REFS == {
        "project/repo", "project/code", "project/test", "project/project",
        "project/projects", "project/admin", "project/tmp", "project/general",
        "project/workspace", "project/milestone", "project/ci",
        "person/user", "person/author",
    }


@pytest.mark.parametrize("ref", ["project/repo", "Project/REPO", " project/Code ", "PERSON/User"])
def test_matching_is_case_insensitive_on_the_whole_ref(mem, ref):
    assert is_placeholder_ref(ref)


@pytest.mark.parametrize("ref", ["project/repository", "project/test-harness", "person/users", "repo"])
def test_nothing_off_the_list_is_a_placeholder(mem, ref):
    assert not is_placeholder_ref(ref)


# ── the save path ────────────────────────────────────────────────────────────


def test_a_save_carrying_a_placeholder_is_refused_and_nothing_is_written(mem):
    with pytest.raises(SaveValidationError) as refused:
        _save(entities=["project/repo"], slug="build-note")

    assert str(refused.value) == (
        "placeholder entity refused: project/repo names no particular project: "
        "pass the project's own name, as project/<name>, or leave it out. "
        "Nothing was written."
    )
    assert _written(mem) == []


def test_a_real_ref_beside_a_placeholder_is_refused_and_the_placeholder_named(mem):
    with pytest.raises(SaveValidationError) as refused:
        _save(entities=["project/harbor-notes", "person/user"], slug="mixed")

    message = str(refused.value)
    assert "person/user names no particular person" in message
    assert "person/<name>" in message
    assert "harbor-notes" not in message
    assert _written(mem) == []


def test_every_placeholder_in_one_save_is_named(mem):
    with pytest.raises(SaveValidationError) as refused:
        _save(entities=["project/tmp", "person/author"])

    assert "project/tmp names" in str(refused.value)
    assert "person/author names" in str(refused.value)


@pytest.mark.parametrize("kwargs", [
    {"project": "repo"},
    {"project": "project/Test"},
    {"entities": ["Code"], "type": "ProjectSnapshot"},
    {"entities": ["user"], "type": "PersonMemory"},
    {"metadata": {"entities": ["project/workspace"]}},
])
def test_every_channel_an_entity_arrives_by_is_checked(mem, kwargs):
    with pytest.raises(SaveValidationError, match="placeholder entity refused"):
        _save(**kwargs)
    assert _written(mem) == []


def test_a_save_with_real_refs_only_is_untouched(mem):
    saved = _save(entities=["project/harbor-notes", "person/sam-rivera"], slug="real")

    meta = frontmatter.load(saved["file_path"]).metadata
    assert meta["entities"] == ["project/harbor-notes", "person/sam-rivera"]


def test_a_store_extends_the_list(mem, monkeypatch):
    _save(entities=["project/sandbox"], slug="before")
    monkeypatch.setattr(config.write, "placeholder_refs", ["Project/Sandbox"])

    with pytest.raises(SaveValidationError) as refused:
        _save(entities=["project/sandbox"], slug="after")

    assert "project/sandbox names no particular project" in str(refused.value)
    assert not (mem / "insights" / "after.md").exists()
    # The seeded list still applies beside the extension.
    with pytest.raises(SaveValidationError, match="project/repo"):
        _save(entities=["project/repo"], slug="seeded")


def test_a_non_project_kind_in_the_extension_gets_the_generic_remedy(mem, monkeypatch):
    monkeypatch.setattr(config.write, "placeholder_refs", ["topic/misc"])
    assert placeholder_refusal(["topic/misc"]) == (
        "placeholder entity refused: topic/misc names no particular subject: "
        "pass the subject's own ref, or leave it out. Nothing was written."
    )


def test_a_resave_does_not_refuse_the_entities_the_file_already_carries(mem):
    """Existing files are not touched, and not made unwritable either: the refs
    a re-save carries from the file it replaces are the file's, not the caller's."""
    path = mem / "insights" / "legacy.md"
    path.parent.mkdir()
    path.write_text(
        "---\nid: insights-legacy\ncategory: insights\ntype: Insight\n"
        "entities:\n- project/repo\n---\nOld body.\n",
        encoding="utf-8",
    )

    _save(slug="legacy", content="New body.")

    meta = frontmatter.load(path).metadata
    assert meta["entities"] == ["project/repo"]


def test_project_init_refuses_a_placeholder_slug(mem):
    with pytest.raises(SaveValidationError, match="project/test names no particular project"):
        init_project("test")
    assert _written(mem) == []


# ── what scope resolution produced is not the caller's ───────────────────────


@pytest.fixture()
def api(mem, monkeypatch):
    monkeypatch.setattr(config.context, "enabled", True)
    monkeypatch.setattr(config.context, "auto_detect", True)
    monkeypatch.setattr(config.context, "project_map", {})
    monkeypatch.delenv("PALINODE_PROJECT", raising=False)
    with TestClient(api_app, raise_server_exceptions=False) as client:
        yield client


@pytest.mark.parametrize("scope", [{"cwd_name": "test"}, {"project": "repo"}])
def test_session_end_in_a_placeholder_scope_still_saves_its_record_untagged(
    api, mem, tmp_path_factory, scope,
):
    """A session in a folder named ``test`` is a session worth keeping. Its
    scope resolves to ``project/test``, which the save path refuses, so the
    session-end record is saved as a session with no project is. The hook
    sends that resolved project back explicitly, hence both cases."""
    body = {"summary": "Fixed the flaky build step", "source": "claude-code"}
    if "cwd_name" in scope:
        cwd = tmp_path_factory.mktemp("parent") / scope["cwd_name"]
        cwd.mkdir()
        body["cwd"] = str(cwd)
    else:
        body["project"] = scope["project"]

    resp = api.post("/session-end", json=body)

    assert resp.status_code == 200, resp.text
    individual = resp.json()["individual_file"]
    assert individual, "the session-end record was not written"
    meta = frontmatter.load(individual).metadata
    assert meta["entities"] == []
    assert meta["type"] == "Insight"


def test_session_end_in_a_real_scope_is_still_tagged(api, mem):
    resp = api.post("/session-end", json={
        "summary": "Fixed the flaky build step", "source": "claude-code",
        "project": "harbor-notes",
    })

    assert resp.status_code == 200, resp.text
    meta = frontmatter.load(resp.json()["individual_file"]).metadata
    assert meta["entities"] == ["project/harbor-notes"]


def test_a_correction_does_not_infer_a_placeholder_project_from_its_target(mem):
    path = mem / "decisions" / "build-tool.md"
    path.parent.mkdir()
    path.write_text(
        "---\nid: decisions-build-tool\ncategory: decisions\ntype: Decision\n"
        "entities:\n- project/repo\n---\nUse the old build tool.\n",
        encoding="utf-8",
    )

    preview = preview_correction(
        target="decisions/build-tool.md", replacement="Use the new build tool.",
        reason="switched",
    )

    assert preview["scope"]["project"] is None


# ── lint ─────────────────────────────────────────────────────────────────────


def _seed(mem, rel: str, entities: list[str]) -> None:
    path = mem / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    listed = "".join(f"- {e}\n" for e in entities)
    path.write_text(
        f"---\nid: {rel.replace('/', '-')[:-3]}\ncategory: {rel.split('/')[0]}\n"
        f"type: Insight\nentities:\n{listed}---\nBody.\n",
        encoding="utf-8",
    )


def test_lint_lists_the_files_that_carry_a_placeholder_and_changes_none(mem):
    _seed(mem, "insights/a.md", ["project/repo", "project/harbor-notes"])
    _seed(mem, "insights/b.md", ["Project/Test", "person/user"])
    _seed(mem, "insights/clean.md", ["project/harbor-notes"])
    before = {p: p.read_bytes() for p in mem.rglob("*.md")}

    findings = run_lint_pass()["placeholder_refs"]

    assert sorted(findings, key=lambda f: f["file"]) == [
        {"file": "insights/a.md", "refs": ["project/repo"]},
        {"file": "insights/b.md", "refs": ["Project/Test", "person/user"]},
    ]
    assert {p: p.read_bytes() for p in mem.rglob("*.md")} == before


def test_lint_reports_a_store_extended_placeholder(mem, monkeypatch):
    _seed(mem, "insights/a.md", ["project/sandbox"])
    assert run_lint_pass()["placeholder_refs"] == []

    monkeypatch.setattr(config.write, "placeholder_refs", ["project/sandbox"])
    assert run_lint_pass()["placeholder_refs"] == [
        {"file": "insights/a.md", "refs": ["project/sandbox"]},
    ]


def test_the_cli_lint_shows_counts_and_paths(mem, monkeypatch):
    _seed(mem, "insights/a.md", ["project/repo"])
    _seed(mem, "insights/b.md", ["project/repo", "person/user"])
    monkeypatch.setattr(lint_api_client, "lint", lambda **_kwargs: run_lint_pass())

    result = CliRunner().invoke(lint_command, ["--format", "text"])

    assert result.exit_code == 0, result.output
    flat = " ".join(result.output.split())
    assert "Placeholder Refs (2 files)" in flat
    assert "project/repo 2 · person/user 1" in flat
    assert "insights/a.md: project/repo" in flat
    assert "insights/b.md: project/repo, person/user" in flat
    assert "Nothing was changed." in flat


def test_the_cli_lint_says_so_when_there_are_none(mem, monkeypatch):
    _seed(mem, "insights/a.md", ["project/harbor-notes"])
    monkeypatch.setattr(lint_api_client, "lint", lambda **_kwargs: run_lint_pass())

    result = CliRunner().invoke(lint_command, ["--format", "text"])

    assert "No placeholder refs" in result.output
