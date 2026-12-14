"""Credential values on the write path: refused when explicit, redacted when automatic.

The save capability (``core/save.py``) and session-end are the two writers a
credential reaches the store through. Each refuses an explicit call holding a
value and writes nothing, and replaces each value in an automatic capture with
a marker. Whichever way it goes, the value appears in no file, no response, no
log line and no MCP audit entry.

Real files and real SQLite under ``tmp_path``; lexical retrieval, so no model
is contacted. Cross-surface refusals are ``test_credentials_surfaces.py``.
"""
from __future__ import annotations

import json
import logging
from unittest.mock import Mock

import frontmatter
import pytest
from fastapi import HTTPException

from palinode.core import embedder, store
from palinode.core.audit import AuditLogger, _sanitize_arguments
from palinode.core.config import AuditConfig, config
from palinode.core.credentials import redaction_marker
from palinode.core.save import SaveValidationError, save_memory
from tests.test_credentials import SAMPLES

GITHUB = SAMPLES[5][1]
ANTHROPIC = SAMPLES[2][1]
PEM = SAMPLES[0][1]
COMPACTION = "claude-code-compaction"


@pytest.fixture()
def mem(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "memory_dir", str(tmp_path))
    monkeypatch.setattr(config, "db_path", str(tmp_path / ".palinode.db"))
    monkeypatch.setattr(config.search, "retrieval_mode", "lexical")
    monkeypatch.setattr(config.git, "auto_commit", False)
    monkeypatch.delenv("PALINODE_SOURCE", raising=False)
    monkeypatch.setattr(embedder, "embed", Mock(side_effect=AssertionError("a model was contacted")))
    store.init_db()
    return tmp_path


def _save(**kwargs):
    kwargs.setdefault("type", "Insight")
    kwargs.setdefault("source", "claude-code")
    kwargs.setdefault("content", "A note about the deploy.")
    return save_memory(**kwargs)


def _files(mem) -> list[str]:
    return sorted(str(p.relative_to(mem)) for p in mem.rglob("*.md"))


def _everything_written(mem) -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in mem.rglob("*.md"))


# ── An explicit save is refused ──────────────────────────────────────────────


@pytest.mark.parametrize("field, kwargs", [
    ("content", {"content": f"Deploy notes.\nThe runner token is {GITHUB}."}),
    ("title", {"title": f"Token {GITHUB}"}),
    ("metadata.env.token", {"metadata": {"env": {"token": GITHUB}}}),
    ("metadata.notes[1]", {"metadata": {"notes": ["fine", f"key {GITHUB}"]}}),
])
def test_an_explicit_save_holding_a_credential_is_refused_and_nothing_is_written(
    mem, caplog, field, kwargs,
):
    caplog.set_level(logging.DEBUG)
    with pytest.raises(SaveValidationError) as exc:
        _save(slug="deploy", **kwargs)

    message = str(exc.value)
    assert message.startswith(f"credential value refused: {field}: a GitHub token at line ")
    assert message.endswith("Nothing was written.")
    assert GITHUB not in message
    assert GITHUB not in caplog.text
    assert _files(mem) == []


def test_the_refusal_names_the_position_in_the_field(mem):
    with pytest.raises(SaveValidationError) as exc:
        _save(content=f"line one\nline two holds {ANTHROPIC} here")
    assert "content: an Anthropic API key at line 2, column 16." in str(exc.value)


def test_a_credential_on_the_first_line_never_reaches_a_derived_file_name(mem):
    with pytest.raises(SaveValidationError):
        _save(content=f"{GITHUB} is the token\nmore")
    assert _files(mem) == []


@pytest.mark.parametrize("source", ["claude-code", COMPACTION])
def test_a_credential_in_a_quote_anchor_is_refused_even_for_an_automatic_capture(mem, source):
    with pytest.raises(SaveValidationError) as exc:
        _save(source=source, slug="cited", sources=[{"ref": "docs/x.md", "quote": f"use {GITHUB}"}])
    assert "sources[0].quote: a GitHub token" in str(exc.value)
    assert _files(mem) == []


def test_content_hashes_in_frontmatter_save_as_before(mem):
    from tests.test_credentials import _hash_corpus

    hashes = _hash_corpus(5)
    result = _save(
        slug="hashes",
        content="We pinned the build.\n\n" + "\n".join(f"- {h}" for h in hashes),
        metadata={"content_digest": hashes[1], "integrity": hashes[3], "session_id": hashes[4]},
    )
    assert result["save_outcome"] == "created"
    assert "credentials_redacted" not in result


# ── An automatic capture is redacted ─────────────────────────────────────────


def test_an_automatic_capture_has_each_value_replaced_by_a_marker(mem, caplog):
    caplog.set_level(logging.DEBUG)
    result = _save(
        source=COMPACTION,
        type="ProjectSnapshot",
        slug="compaction-checkpoint-abc",
        title=f"Checkpoint {ANTHROPIC}",
        content=f"## Summary\nWe set the token to {GITHUB}.\n\nThe key:\n{PEM}\nDone.",
        metadata={"session_id": "abc", "note": f"bearer {GITHUB}"},
    )

    written = _everything_written(mem)
    for value in (GITHUB, ANTHROPIC, PEM.splitlines()[2]):
        assert value not in written
        assert value not in json.dumps(result)
        assert value not in caplog.text
    post = frontmatter.load(mem / "projects" / "compaction-checkpoint-abc.md")
    assert post.content == (
        f"## Summary\nWe set the token to {redaction_marker('GitHub token')}.\n\n"
        f"The key:\n{redaction_marker('private key block')}\nDone."
    )
    assert post.metadata["title"] == f"Checkpoint {redaction_marker('Anthropic API key')}"
    assert post.metadata["note"] == f"bearer {redaction_marker('GitHub token')}"
    assert result["credentials_redacted"] == [
        {"field": "content", "kind": "GitHub token", "line": 2, "column": 21},
        {"field": "content", "kind": "private key block", "line": 5, "column": 1},
        {"field": "title", "kind": "Anthropic API key", "line": 1, "column": 12},
        {"field": "metadata.note", "kind": "GitHub token", "line": 1, "column": 8},
    ]
    assert "automatic capture: redacted content: a GitHub token at line 2" in caplog.text


def test_the_post_compact_hooks_own_payload_is_saved_redacted(tmp_path, mem):
    """End to end: the PostCompact hook's real payload, through the real route."""
    from palinode.api.server import SaveRequest, save_api
    from tests.test_post_compact_hook import _run

    hook_dir = tmp_path / "hook"
    hook_dir.mkdir()
    _proc, _calls, payload = _run(hook_dir, summary=f"<summary>\nToken was {GITHUB}\n</summary>")
    assert GITHUB in payload["content"]

    result = save_api(SaveRequest(**payload))

    assert [r["kind"] for r in result["credentials_redacted"]] == ["GitHub token"]
    (checkpoint,) = mem.rglob("compaction-checkpoint-*.md")
    text = checkpoint.read_text(encoding="utf-8")
    assert GITHUB not in text
    assert f"Token was {redaction_marker('GitHub token')}" in text


# ── Session-end ──────────────────────────────────────────────────────────────


def _session_end(mem, monkeypatch, **kwargs):
    from palinode.api.server import SessionEndRequest, session_end_api

    monkeypatch.setattr("palinode.api.routers.session._check_session_end_dedup",
                        lambda *a, **k: (None, None))
    kwargs.setdefault("source", "claude-code")
    kwargs.setdefault("decisions", [])
    kwargs.setdefault("blockers", [])
    return session_end_api(SessionEndRequest(**kwargs))


@pytest.mark.parametrize("dry_run", [False, True])
def test_an_explicit_session_end_holding_a_credential_is_refused(mem, monkeypatch, caplog, dry_run):
    caplog.set_level(logging.DEBUG)
    with pytest.raises(HTTPException) as exc:
        _session_end(mem, monkeypatch, summary="Shipped the deploy.",
                     decisions=["Keep the runner", f"Token is {GITHUB}"], dry_run=dry_run)

    assert exc.value.status_code == 400
    assert exc.value.detail.startswith(
        "credential value refused: decisions[1]: a GitHub token at line 1, column 10."
    )
    assert GITHUB not in exc.value.detail
    assert GITHUB not in caplog.text
    assert _files(mem) == []


def test_an_automatic_session_end_is_written_with_markers(mem, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    status = mem / "projects" / "harbor-status.md"
    status.parent.mkdir(parents=True)
    status.write_text("# harbor status\n", encoding="utf-8")

    result = _session_end(
        mem, monkeypatch, automatic=True, trigger="session-end-hook", project="harbor",
        summary=f"Auto-captured. user: here is {ANTHROPIC} for the run",
        blockers=[f"rotate {GITHUB}"],
    )

    written = _everything_written(mem)
    for value in (GITHUB, ANTHROPIC):
        assert value not in written
        assert value not in json.dumps(result)
        assert value not in caplog.text
    assert f"here is {redaction_marker('Anthropic API key')} for the run" in written
    assert f"- rotate {redaction_marker('GitHub token')}" in written
    daily = (mem / result["daily_file"]).read_text(encoding="utf-8")
    assert redaction_marker("Anthropic API key") in daily
    assert redaction_marker("Anthropic API key") in status.read_text(encoding="utf-8")
    assert result["individual_file"]
    assert result["credentials_redacted"] == [
        {"field": "summary", "kind": "Anthropic API key", "line": 1, "column": 30},
        {"field": "blockers[0]", "kind": "GitHub token", "line": 1, "column": 8},
    ]


def test_a_session_end_with_no_credential_reports_none(mem, monkeypatch):
    result = _session_end(mem, monkeypatch, summary="Shipped the deploy.")
    assert "credentials_redacted" not in result


# ── The MCP audit log ────────────────────────────────────────────────────────


def test_the_audit_log_never_keeps_a_value(tmp_path):
    arguments = {
        "content": f"short {GITHUB}",
        "decisions": [f"use {ANTHROPIC}"],
        "metadata": {"env": {"token": GITHUB}},
        "query": "x" * 300 + GITHUB,
    }
    sanitized = _sanitize_arguments(arguments)
    assert GITHUB not in json.dumps(sanitized)
    assert ANTHROPIC not in json.dumps(sanitized)
    assert sanitized["content"] == f"short {redaction_marker('GitHub token')}"
    assert sanitized["decisions"] == [f"use {redaction_marker('Anthropic API key')}"]

    audit = AuditLogger(str(tmp_path), AuditConfig(enabled=True, log_path="audit.jsonl"))
    audit.log_call("palinode_save", arguments, 1.0, "error", "Save failed")
    assert GITHUB not in (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
