"""The cron entry point's flags: an unknown one is an error, ``--dry-run`` previews.

``python -m palinode.consolidation.cron`` used to read ``sys.argv`` by hand and
ignore whatever it did not recognise, so a preview asked for with ``--dry-run``
ran the real pass. These tests drive ``cron.main`` against a real git store and
real SQLite under ``tmp_path``, with a fake only at the model call, and assert
on what is on disk afterwards: the store's HEAD, every file in it, and the
state file that holds the watermarks.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from palinode.consolidation import activity_gate, cron, run_lock, runner, watermark
from palinode.core.config import config

PROJECT = "orbit"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _git(store: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=store, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


def _head(store: Path) -> str:
    return _git(store, "rev-parse", "HEAD")


def _files(store: Path) -> dict[str, bytes]:
    """Every file in the store by relative path, git's own directory aside."""
    return {
        str(path.relative_to(store)): path.read_bytes()
        for path in sorted(store.rglob("*"))
        if path.is_file() and ".git" not in path.relative_to(store).parts
    }


@pytest.fixture
def store(tmp_path: Path, monkeypatch) -> Path:
    """A committed store with one project a pass has something to do for.

    Holds what both passes act on: a status document with a fact to rewrite, a
    note written since the project's watermark, and an old daily note naming no
    project, which the weekly pass retires on age alone.
    """
    monkeypatch.setattr(config, "memory_dir", str(tmp_path))
    monkeypatch.setattr(config, "db_path", str(tmp_path / ".palinode.db"))
    monkeypatch.setattr(config.git, "auto_commit", True)
    monkeypatch.setattr(config.consolidation, "enabled", True)
    monkeypatch.setattr(config.consolidation, "daily_note_retention_days", 30)

    for sub in ("projects", "daily", "specs/prompts"):
        (tmp_path / sub).mkdir(parents=True)
    for prompt in ("compaction.md", "nightly-consolidation.md"):
        (tmp_path / "specs" / "prompts" / prompt).write_text(
            "Return consolidation operations as a JSON array.\n", encoding="utf-8"
        )

    from palinode.core import store as store_module

    store_module._db_checked = False
    store_module.init_db()

    now = datetime.now(UTC)
    today = now.strftime("%Y-%m-%d")
    (tmp_path / "projects" / f"{PROJECT}-status.md").write_text(
        f"---\nid: project-{PROJECT}-status\ncategory: project\nstatus: active\n---\n\n"
        f"# {PROJECT} status\n\n## Current Work\n"
        f"- [{today}] The launch window is unconfirmed. <!-- fact:o1 -->\n",
        encoding="utf-8",
    )
    note = tmp_path / "daily" / f"{today}.md"
    note.write_text(
        f"---\nid: daily-{today}\ncategory: daily\n---\n\n"
        f"Worked on project/{PROJECT}: the launch window is confirmed.\n",
        encoding="utf-8",
    )
    written_at = (now - timedelta(hours=2)).timestamp()
    os.utime(note, (written_at, written_at))
    (tmp_path / "daily" / "2025-01-01.md").write_text(
        "---\nid: daily-2025-01-01\ncategory: daily\n---\n\nNothing about any project.\n",
        encoding="utf-8",
    )
    # A mark older than the note, so the nightly selects it; the dry-run
    # assertions below compare this file's bytes.
    watermark.advance([PROJECT], now - timedelta(days=1), tmp_path)

    (tmp_path / ".gitignore").write_text(".palinode/\n.palinode.db*\n", encoding="utf-8")
    _git(tmp_path, "init")
    _git(tmp_path, "config", "user.email", "tests@example.com")
    _git(tmp_path, "config", "user.name", "Palinode Tests")
    _git(tmp_path, "add", ".gitignore", "daily", "projects", "specs")
    _git(tmp_path, "commit", "-m", "seed memory")
    return tmp_path


@pytest.fixture
def model(monkeypatch) -> list[str]:
    """The model call, answered with one UPDATE; collects the prompts it saw."""
    prompts: list[str] = []

    def _fake(system_prompt: str, user_prompt: str) -> tuple[str, str]:
        prompts.append(user_prompt)
        operation = {
            "op": "UPDATE",
            "id": "o1",
            "new_text": "The launch window is confirmed.",
            "reason": "The daily note confirms it.",
        }
        return json.dumps([operation]), "fake-model"

    monkeypatch.setattr(runner, "_call_llm_with_fallback", _fake)
    return prompts


def _spy_on_passes(monkeypatch) -> list[tuple[str, dict, dict]]:
    """Record ``(mode, kwargs, result)`` for each pass the entry point runs."""
    seen: list[tuple[str, dict, dict]] = []

    def _wrap(mode: str, real):
        def _run(**kwargs):
            result = real(**kwargs)
            seen.append((mode, kwargs, result))
            return result

        return _run

    monkeypatch.setattr(cron, "run_nightly", _wrap("nightly", cron.run_nightly))
    monkeypatch.setattr(cron, "run_consolidation", _wrap("weekly", cron.run_consolidation))
    return seen


def _stub_passes(monkeypatch) -> list[tuple[str, dict]]:
    """Replace both passes with recorders, for tests about parsing alone."""
    calls: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        cron, "run_nightly", lambda **kw: calls.append(("nightly", kw)) or {}
    )
    monkeypatch.setattr(
        cron, "run_consolidation", lambda **kw: calls.append(("weekly", kw)) or {}
    )
    return calls


# ---------------------------------------------------------------------------
# 1. An unknown flag is an error and runs nothing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "argv",
    [
        ["--nightly", "--days", "7", "--dry-runn"],
        ["--preview"],
        ["--nightly", "extra"],
        # A prefix argparse would expand by default.
        ["--night"],
        ["--dry"],
        # ``--days`` with no number, or with something that is not one, used to
        # fall back to the configured value without a word.
        ["--days"],
        ["--days", "three"],
    ],
)
def test_an_unrecognised_argument_exits_2_and_runs_nothing(
    store, model, monkeypatch, capsys, argv
) -> None:
    seen = _spy_on_passes(monkeypatch)
    head, files = _head(store), _files(store)

    with pytest.raises(SystemExit) as raised:
        cron.main(argv)

    assert raised.value.code == 2
    assert "usage: python -m palinode.consolidation.cron" in capsys.readouterr().err
    assert seen == []
    assert model == []
    assert _head(store) == head
    assert _files(store) == files


def test_an_unknown_flag_is_an_error_even_when_consolidation_is_disabled(
    store, monkeypatch
) -> None:
    """The disabled check exits 0; a bad flag must not hide behind it."""
    monkeypatch.setattr(config.consolidation, "enabled", False)

    with pytest.raises(SystemExit) as raised:
        cron.main(["--nightly", "--bogus"])

    assert raised.value.code == 2


def test_help_exits_0_with_usage(store, monkeypatch, capsys) -> None:
    calls = _stub_passes(monkeypatch)

    with pytest.raises(SystemExit) as raised:
        cron.main(["--help"])

    assert raised.value.code == 0
    out = capsys.readouterr().out
    assert "usage: python -m palinode.consolidation.cron" in out
    for flag in ("--nightly", "--days N", "--ignore-gate", "--dry-run"):
        assert flag in out
    assert calls == []


# ---------------------------------------------------------------------------
# 2. The documented cron lines mean what they did
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("argv", "mode", "days"),
    [
        ([], "weekly", None),
        (["--days", "3"], "weekly", 3),
        (["--nightly"], "nightly", None),
        (["--nightly", "--days", "3"], "nightly", 3),
        (["--nightly", "--days", "7", "--ignore-gate"], "nightly", 7),
    ],
)
def test_documented_invocations_run_a_real_pass(store, monkeypatch, argv, mode, days) -> None:
    calls = _stub_passes(monkeypatch)

    cron.main(argv)

    assert calls == [(mode, {"lookback_days": days, "dry_run": False})]


# ---------------------------------------------------------------------------
# 3. --dry-run previews and writes nothing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("argv", "mode"),
    [
        # A preview line that once ran a real pass.
        (["--nightly", "--days", "7", "--dry-run"], "nightly"),
        (["--days", "3", "--dry-run"], "weekly"),
    ],
)
def test_dry_run_leaves_head_files_and_watermarks_byte_identical(
    store, model, monkeypatch, caplog, argv, mode
) -> None:
    seen = _spy_on_passes(monkeypatch)
    state = activity_gate.state_path(store)
    head, files, status = _head(store), _files(store), _git(store, "status", "--porcelain")
    assert state.read_bytes()

    with caplog.at_level(logging.INFO, logger="palinode.consolidation.cron"):
        cron.main(argv)

    # The pass ran as a preview and had something to propose — otherwise an
    # unchanged store would prove nothing.
    assert [(ran, kwargs["dry_run"]) for ran, kwargs, _ in seen] == [(mode, True)]
    result = seen[0][2]
    assert result["dry_run"] is True
    assert [change["type"] for change in result["proposed_changes"]] == ["UPDATE"]
    assert len(model) == 1
    if mode == "weekly":
        # The age sweep counted its note and left it in daily/.
        assert result["notes_no_project_retired"] == 1
    assert "nothing was applied" in caplog.text

    assert _head(store) == head
    assert _git(store, "status", "--porcelain") == status
    assert _files(store) == files
    assert state.read_bytes() == files[str(state.relative_to(store))]
    assert activity_gate.run_history(mode, store) == []


@pytest.mark.parametrize(
    ("argv", "mode"),
    [(["--nightly", "--days", "7"], "nightly"), (["--days", "3"], "weekly")],
)
def test_the_same_line_without_dry_run_does_write(
    store, model, monkeypatch, argv, mode
) -> None:
    """The control for the test above: this store is one a real pass changes,
    in each place the dry run is asserted to leave alone."""
    state = activity_gate.state_path(store)
    head, state_bytes = _head(store), state.read_bytes()
    target = store / "projects" / f"{PROJECT}-status.md"
    target_bytes = target.read_bytes()

    cron.main(argv)

    assert _head(store) != head
    assert target.read_bytes() != target_bytes
    assert state.read_bytes() != state_bytes
    assert [run["status"] for run in activity_gate.run_history(mode, store)] == ["success"]


def test_a_dry_run_refused_by_the_run_lock_records_nothing(store, model) -> None:
    """A real refusal is appended to the run history; a refused preview is not
    a scheduled attempt and must leave the state file as it found it."""
    state = activity_gate.state_path(store)
    state_bytes = state.read_bytes()

    with run_lock.consolidation_run_lock(store):
        with pytest.raises(SystemExit) as raised:
            cron.main(["--nightly", "--ignore-gate", "--dry-run"])

    assert raised.value.code == 1
    assert state.read_bytes() == state_bytes
    assert model == []


def test_a_deferred_dry_run_says_how_to_get_a_preview(store, monkeypatch, caplog) -> None:
    """The gate applies to a preview as it does to the pass it previews."""
    calls = _stub_passes(monkeypatch)
    activity_gate.record_run("nightly", store, now=datetime.now(UTC) - timedelta(minutes=1))

    with caplog.at_level(logging.INFO, logger="palinode.consolidation.cron"):
        with pytest.raises(SystemExit) as raised:
            cron.main(["--nightly", "--dry-run"])

    assert raised.value.code == 0
    assert calls == []
    assert "Skipping nightly consolidation — deferred" in caplog.text
    assert "--ignore-gate" in caplog.text
