"""Core admission at write time: what a save that sets ``core: true`` must meet.

A core memory is injected into every session start, so the save path every
surface shares checks the flag before it writes:

* no ``expires_at`` → one is stamped, ``context.core_default_ttl_days`` out,
  and the response names it;
* a body over ``context.core_gist_max_chars`` → refused, nothing written, with
  the lint check's own remediation and its own measure;
* a dated ``ProjectSnapshot``, a ``daily/`` note, a session-end record, or a
  ``source`` marking a test or probe → refused. A project record
  (``record_kind: project-record``) and a project index
  (``record_kind: project-index``) are ``ProjectSnapshot``s meant to be core,
  and are admitted; so is an ``Insight``.

A save that sets ``core: false`` is never refused by any of these.

Real files and real SQLite under ``tmp_path``; lexical retrieval, so no model
is contacted. The cross-surface half is ``test_core_admission_surfaces.py``.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import Mock

import frontmatter
import pytest
from click.testing import CliRunner

from palinode.cli.lint import api_client as lint_api_client
from palinode.cli.lint import lint as lint_command
from palinode.core import embedder, store
from palinode.core.config import config
from palinode.core.lint import CORE_GIST_REMEDIATION, run_lint_pass
from palinode.core.project_record import init_project
from palinode.core.save import SaveValidationError, save_memory

GIST_LIMIT = 300


@pytest.fixture()
def mem(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "memory_dir", str(tmp_path))
    monkeypatch.setattr(config, "db_path", str(tmp_path / ".palinode.db"))
    monkeypatch.setattr(config.search, "retrieval_mode", "lexical")
    monkeypatch.setattr(config.git, "auto_commit", False)
    monkeypatch.setattr(config.context, "core_gist_max_chars", GIST_LIMIT)
    monkeypatch.setattr(config.context, "core_default_ttl_days", 180)
    monkeypatch.delenv("PALINODE_SOURCE", raising=False)
    no_model = Mock(side_effect=AssertionError("a model was contacted"))
    monkeypatch.setattr(embedder, "embed", no_model)
    store.init_db()
    return tmp_path


def _meta(mem, rel: str) -> dict:
    return frontmatter.load(mem / rel).metadata


def _save(**kwargs):
    kwargs.setdefault("type", "Insight")
    kwargs.setdefault("source", "claude-code")
    return save_memory(**kwargs)


# ── expiry ───────────────────────────────────────────────────────────────────


def test_a_core_save_without_expires_at_is_stamped_and_the_response_names_it(mem):
    before = datetime.now().astimezone()
    result = _save(content="Work solo; PRs are opt-in.", slug="solo", core=True)

    stamped = result["core_expires_at_stamped"]
    assert _meta(mem, "insights/solo.md")["expires_at"] == stamped
    delta = datetime.fromisoformat(stamped) - before
    assert timedelta(days=179, hours=23) < delta < timedelta(days=180, minutes=5)


def test_an_explicit_expires_at_is_kept_and_nothing_is_stamped(mem):
    result = _save(
        content="Standing rule.", slug="kept", core=True,
        metadata={"expires_at": "2027-01-01T00:00:00+00:00"},
    )

    assert "core_expires_at_stamped" not in result
    assert _meta(mem, "insights/kept.md")["expires_at"] == "2027-01-01T00:00:00+00:00"


def test_a_ttl_counts_as_an_expiry(mem):
    result = _save(content="Standing rule.", slug="ttl", core=True, metadata={"ttl": "30d"})

    assert "core_expires_at_stamped" not in result
    assert _meta(mem, "insights/ttl.md")["expires_at"]


def test_zero_days_disables_the_stamp(mem, monkeypatch):
    monkeypatch.setattr(config.context, "core_default_ttl_days", 0)
    result = _save(content="Standing rule.", slug="forever", core=True)

    assert "core_expires_at_stamped" not in result
    assert "expires_at" not in _meta(mem, "insights/forever.md")


def test_a_non_core_save_gets_no_expiry(mem):
    result = _save(content="A passing note.", slug="plain")

    assert "core_expires_at_stamped" not in result
    assert "expires_at" not in _meta(mem, "insights/plain.md")


def test_a_core_flag_in_metadata_is_admitted_like_the_param(mem):
    result = _save(content="Standing rule.", slug="via-meta", metadata={"core": True})

    assert _meta(mem, "insights/via-meta.md")["expires_at"] == result["core_expires_at_stamped"]


# ── size ─────────────────────────────────────────────────────────────────────


def test_an_oversized_core_body_is_refused_with_the_remediation_and_nothing_written(mem):
    with pytest.raises(SaveValidationError) as refused:
        _save(content="x" * (GIST_LIMIT + 1), type="Decision", slug="bloated", core=True)

    message = str(refused.value)
    assert CORE_GIST_REMEDIATION in message
    assert f"{GIST_LIMIT + 1} chars" in message
    assert "core=false" in message
    assert not (mem / "decisions").exists()


def test_save_and_lint_measure_the_same_body(mem):
    """The admission rule and the lint check share one measure, the entity
    footer included: a body the save admits is one lint does not flag."""
    with pytest.raises(SaveValidationError, match="core_gist_max_chars"):
        # Under the limit on its own; the See-also footer the save appends for
        # the entities takes it over, and lint would count that footer too.
        _save(
            content="y" * (GIST_LIMIT - 20), slug="footer", core=True,
            entities=["person/alice", "project/alpha"],
        )

    _save(content="z" * GIST_LIMIT, slug="at-limit", core=True)
    assert run_lint_pass()["oversized_core"] == []


def test_a_resave_that_grows_a_core_memory_past_the_limit_is_refused(mem):
    _save(content="The gist. Detail: insights/full.md", slug="grows", core=True)
    original = (mem / "insights" / "grows.md").read_text()

    # `core` is not passed: the flag carries forward from the file, so the
    # re-save is a core save and is checked as one.
    with pytest.raises(SaveValidationError, match="core_gist_max_chars"):
        _save(content="w" * (GIST_LIMIT + 50), slug="grows")
    assert (mem / "insights" / "grows.md").read_text() == original


def test_an_append_that_grows_a_core_memory_past_the_limit_is_refused(mem):
    _save(content="v" * (GIST_LIMIT - 40), slug="appends", core=True, update_policy="append")

    with pytest.raises(SaveValidationError, match="core_gist_max_chars"):
        _save(content="more detail " * 10, slug="appends")


def test_demotion_with_core_false_always_succeeds(mem):
    _save(content="The gist.", slug="demote", core=True)

    _save(content="u" * (GIST_LIMIT * 4), slug="demote", core=False, source="pytest")

    assert _meta(mem, "insights/demote.md")["core"] is False


def test_zero_disables_the_size_rule(mem, monkeypatch):
    monkeypatch.setattr(config.context, "core_gist_max_chars", 0)
    _save(content="t" * 5000, slug="unbounded", core=True)


# ── kinds that cannot be core ────────────────────────────────────────────────


def test_a_project_snapshot_is_refused(mem):
    with pytest.raises(SaveValidationError, match="ProjectSnapshot"):
        _save(content="Today: shipped the thing.", type="ProjectSnapshot", slug="snap", core=True)
    assert not (mem / "projects" / "snap.md").exists()


def test_a_project_record_is_admitted(mem):
    """``palinode project init`` writes the record without core; making it core
    is the operator's call, and the record is the one snapshot meant for it."""
    init_project("alpha", source="claude-code")
    record = mem / "projects" / "alpha.md"

    result = _save(
        content="alpha: the widget service. State: projects/alpha-status.md",
        type="ProjectSnapshot", path="projects/alpha.md", core=True,
    )

    meta = frontmatter.load(record).metadata
    assert meta["core"] is True
    assert meta["record_kind"] == "project-record"
    assert meta["expires_at"] == result["core_expires_at_stamped"]


def _save_index(content: str, **kwargs):
    kwargs.setdefault("metadata", {"record_kind": "project-index"})
    return _save(content=content, type="ProjectSnapshot", slug="index", core=True, **kwargs)


def test_a_project_index_is_admitted_and_can_be_corrected(mem):
    result = _save_index("- alpha: projects/alpha.md")

    meta = _meta(mem, "projects/index.md")
    assert meta["core"] is True
    assert meta["record_kind"] == "project-index"
    assert meta["expires_at"] == result["core_expires_at_stamped"]

    # A re-save names neither the flag nor the kind: both carry forward.
    _save(content="- beta: projects/beta.md", type="ProjectSnapshot", path="projects/index.md")

    assert _meta(mem, "projects/index.md")["core"] is True
    assert "beta" in (mem / "projects" / "index.md").read_text()


def test_a_project_index_meets_every_other_rule(mem):
    with pytest.raises(SaveValidationError, match="core_gist_max_chars"):
        _save_index("x" * (GIST_LIMIT + 1))
    with pytest.raises(SaveValidationError, match="test or probe"):
        _save_index("- alpha: projects/alpha.md", source="pytest")
    assert not (mem / "projects" / "index.md").exists()


def test_an_unknown_record_kind_is_refused_and_the_message_names_the_admitted_ones(mem):
    with pytest.raises(SaveValidationError) as refused:
        _save_index("- alpha", metadata={"record_kind": "project-list"})

    message = str(refused.value)
    assert "record_kind: project-record" in message
    assert "record_kind: project-index" in message
    assert not (mem / "projects" / "index.md").exists()


def test_the_status_layer_is_refused(mem):
    init_project("alpha", source="claude-code")

    with pytest.raises(SaveValidationError, match="ProjectSnapshot"):
        _save(
            content="- status line", type="ProjectSnapshot",
            path="projects/alpha-status.md", core=True,
        )


def test_a_daily_note_is_refused(mem):
    with pytest.raises(SaveValidationError, match="daily note"):
        _save(content="Session log.", path="daily/2026-11-27.md", core=True)
    assert not (mem / "daily").exists()


def test_a_session_end_record_is_refused(mem):
    with pytest.raises(SaveValidationError, match="session-end"):
        _save(content="Session summary.", slug="session-end-2026-11-27-abc12345", core=True)


@pytest.mark.parametrize("source", [
    "test", "pytest", "tests/test_api.py", "deploy-probe", "smoke", "v0.8.12-probe",
    "auto_summary_test",
])
def test_a_test_or_probe_source_is_refused(mem, source):
    with pytest.raises(SaveValidationError, match="test or probe"):
        _save(content="Probe body.", slug="probe", core=True, source=source)
    assert not (mem / "insights" / "probe.md").exists()


@pytest.mark.parametrize("source", [
    "claude-code", "codex-cli", "api", "cli", "mcp", "latest-import", "contest-notes",
])
def test_an_ordinary_source_is_admitted(mem, source):
    """Whole tokens, not substrings: a word that merely contains "test" passes."""
    _save(content="Standing rule.", slug="ordinary", core=True, source=source)


def test_an_insight_is_admitted(mem):
    _save(content="A standing rule that changes agent behaviour.", slug="rule", core=True)
    assert _meta(mem, "insights/rule.md")["core"] is True


@pytest.mark.parametrize("kwargs", [
    {"type": "ProjectSnapshot", "slug": "snap"},
    {"path": "daily/2026-11-27.md"},
    {"slug": "session-end-2026-11-27-abc12345"},
    {"source": "pytest", "slug": "probe"},
    {"content": "s" * 5000, "slug": "large"},
])
def test_core_false_is_never_refused(mem, kwargs):
    _save(**{"content": "Body.", "core": False, **kwargs})


# ── authority ────────────────────────────────────────────────────────────────


def test_authority_is_recorded_and_surfaced_in_lint_not_enforced(mem, monkeypatch):
    _save(
        content="Standing rule.", slug="granted", core=True,
        metadata={"authority": "Alex, 2026-11-27"},
    )
    _save(content="Another rule.", slug="ungranted", core=True)

    assert _meta(mem, "insights/granted.md")["authority"] == "Alex, 2026-11-27"
    report = run_lint_pass()
    assert {r["file"]: r["authority"] for r in report["core_authority"]} == {
        "insights/granted.md": "Alex, 2026-11-27",
        "insights/ungranted.md": None,
    }

    monkeypatch.setattr(lint_api_client, "lint", lambda **_kwargs: run_lint_pass())
    output = CliRunner().invoke(lint_command, ["--format", "text"]).output
    flat = " ".join(output.split())
    assert "insights/granted.md: authority Alex, 2026-11-27" in flat
    assert "insights/ungranted.md: authority — none recorded" in flat
