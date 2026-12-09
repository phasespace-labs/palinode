"""Consolidation reads a project alias as its canonical project.

Recall and session start resolve a member of an ``entity-aliases.yaml`` group
to that group's canonical project. Consolidation grouped notes by the slug as
written, so an alias — a worktree's slug, say — formed a group of its own with
no project document: held as no-target every night, never compacted.

These tests drive the real runner and executor on a real ``tmp_path`` store
with real SQLite, a frozen clock, and a stub only at the model call
(``runner._call_llm_with_fallback``). They assert on what the model was shown,
what landed in the status file, what the run summary says, and what the state
file records as each slug's watermark.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from palinode.consolidation import activity_gate, runner, watermark
from palinode.core import aliases
from palinode.core.config import config

#: 2026-09-21 11:00 UTC, the shipped crontab's nightly tick.
NOW = datetime(2026, 9, 21, 11, 0, 0, tzinfo=UTC)
PASS_START = watermark.stamp(NOW)

CANONICAL = "orbit"
ALIAS = "orbit-worktree-2"
ALIAS_FILE = (
    "aliases:\n"
    f"  project/{CANONICAL}:\n"
    f"    - project/{ALIAS}\n"
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _fresh_alias_cache():
    aliases.reset_cache()
    yield
    aliases.reset_cache()


@pytest.fixture
def clock(monkeypatch):
    state = {"now": NOW}
    monkeypatch.setattr(activity_gate, "_utc_now", lambda: state["now"])
    monkeypatch.setattr(runner, "_utc_now", lambda: state["now"])
    return state


def _seed(root: Path, *, alias_file: bool = True) -> Path:
    """``orbit`` has a project record and a status file; ``beacon`` a legacy document.

    ``ghost-zzz`` (named in notes only) has no document and is nobody's alias.
    """
    for sub in ("projects", "daily", "specs/prompts"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    for prompt in ("compaction.md", "nightly-consolidation.md"):
        (root / "specs" / "prompts" / prompt).write_text(
            "Return consolidation operations as a JSON array.\n", encoding="utf-8"
        )
    (root / "projects" / f"{CANONICAL}.md").write_text(
        f"---\nid: project-{CANONICAL}\ncategory: project\n"
        "record_kind: project-record\n---\n\n"
        f"# {CANONICAL}\n\nThe record. Status lives in {CANONICAL}-status.md.\n",
        encoding="utf-8",
    )
    (root / "projects" / f"{CANONICAL}-status.md").write_text(
        f"---\nid: project-{CANONICAL}-status\ncategory: project\nstatus: active\n---\n\n"
        f"# {CANONICAL} status\n\n## Current Work\n"
        "- [2026-09-01] The launch window is unconfirmed. <!-- fact:o1 -->\n",
        encoding="utf-8",
    )
    (root / "projects" / "beacon.md").write_text(
        "---\nid: projects-beacon\ncategory: project\n---\n\n# beacon\n\n"
        "- [2026-09-01] Old beacon fact. <!-- fact:b1 -->\n",
        encoding="utf-8",
    )
    if alias_file:
        (root / aliases.ALIAS_FILENAME).write_text(ALIAS_FILE, encoding="utf-8")
    return root


def _point_config_at(root: Path, monkeypatch) -> None:
    from palinode.core import store as store_module

    monkeypatch.setenv("PALINODE_DIR", str(root))
    # The store is seeded before its database exists; this is a fresh one.
    monkeypatch.setenv("PALINODE_ALLOW_FRESH_DB", "1")
    monkeypatch.setattr(config, "memory_dir", str(root))
    monkeypatch.setattr(config, "db_path", str(root / ".palinode.db"))
    monkeypatch.setattr(config.audit, "log_path", str(root / ".audit" / "mcp-calls.jsonl"))
    monkeypatch.setattr(config.git, "auto_commit", False)
    monkeypatch.setattr(config.consolidation, "enabled", True)
    store_module._db_checked = False
    store_module.init_db()
    aliases.reset_cache()


@pytest.fixture
def store(tmp_path: Path, monkeypatch) -> Path:
    root = _seed(tmp_path / "store")
    _point_config_at(root, monkeypatch)
    return root


def _note(store: Path, name: str, body: str, written_at: datetime) -> Path:
    """A daily note whose modification time — what the watermark reads — is ``written_at``."""
    path = store / "daily" / f"{name}.md"
    path.write_text(f"---\nid: {name}\ncategory: daily\n---\n\n{body}\n", encoding="utf-8")
    stamp = written_at.timestamp()
    os.utime(path, (stamp, stamp))
    return path


@pytest.fixture
def model(monkeypatch) -> dict[str, list[str]]:
    """The model call: UPDATE for ``orbit``, nothing for ``beacon``; prompts kept by target.

    ``behaviour`` lets a test make one target's call raise instead.
    """
    prompts: dict[str, list[str]] = {}
    behaviour: dict[str, BaseException] = {}

    def _fake(system_prompt: str, user_prompt: str) -> tuple[str, str]:
        for target, response in (
            (f"{CANONICAL}-status.md", json.dumps([{
                "op": "UPDATE", "id": "o1",
                "new_text": "The launch window is confirmed.",
                "reason": "A note confirms it.",
            }])),
            ("beacon.md", "[]"),
        ):
            if f"from {target})" in user_prompt:
                prompts.setdefault(target, []).append(user_prompt)
                if target in behaviour:
                    raise behaviour[target]
                return response, "fake-model"
        raise AssertionError(f"prompt for an unexpected target: {user_prompt[:200]}")

    monkeypatch.setattr(runner, "_call_llm_with_fallback", _fake)
    prompts["_behaviour"] = behaviour  # type: ignore[assignment]
    return prompts


def _marks(store: Path) -> dict:
    path = activity_gate.state_path(store)
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("watermarks", {}).get("nightly", {})


def _orbit_prompts(model) -> list[str]:
    return model.get(f"{CANONICAL}-status.md", [])


# ---------------------------------------------------------------------------
# Acceptance: an alias compacts into the canonical status file
# ---------------------------------------------------------------------------


def test_an_alias_is_compacted_into_the_canonical_status_file(store, clock, model, caplog) -> None:
    _note(store, "2026-09-21-wt", f"Worked in project/{ALIAS}: the launch window is confirmed.",
          NOW - timedelta(hours=2))
    _note(store, "2026-09-21-main", f"Worked on project/{CANONICAL}: telemetry is green.",
          NOW - timedelta(hours=3))
    _note(store, "2026-09-21-ghost", "A stray mention of project/ghost-zzz.",
          NOW - timedelta(hours=1))

    with caplog.at_level(logging.INFO, logger="palinode.consolidation"):
        result = runner.run_nightly()

    # One prompt for the canonical project, carrying both its own note and the alias's.
    [prompt] = _orbit_prompts(model)
    assert "the launch window is confirmed" in prompt
    assert "telemetry is green" in prompt
    assert "Status lives in" not in prompt, "the record is never a target"
    status = (store / "projects" / f"{CANONICAL}-status.md").read_text(encoding="utf-8")
    assert "The launch window is confirmed." in status
    assert not (store / "projects" / f"{ALIAS}-status.md").exists()

    assert result["status"] == "success"
    assert result["projects_compacted_ids"] == [CANONICAL]
    assert result["projects_resolved"] == [CANONICAL]
    assert result["coverage"] == {CANONICAL: {"selected": 2, "presented": 2, "pending": 0}}
    # The alias is not held; a slug that is nobody's alias still is, and is listed.
    assert result["skipped_no_target_projects"] == ["ghost-zzz"]
    # The summary names the fold.
    assert result["groups_folded"] == 1
    assert result["folded_projects"] == {ALIAS: {"into": CANONICAL, "notes": 1}}
    assert f"{ALIAS} → {CANONICAL} (1 note(s))" in caplog.text


def test_the_folded_alias_is_not_selected_again_even_after_a_partial_pass(
    store, clock, model
) -> None:
    """A partial pass records no success, so the cold start stays put.

    An alias with no mark would then select its note again from the cold start
    and send it a second time. Its mark moves with the canonical's instead.
    """
    _note(store, "2026-09-21-wt", f"Worked in project/{ALIAS}: the launch window is confirmed.",
          NOW - timedelta(hours=2))
    _note(store, "2026-09-21-beacon", "Worked on project/beacon.", NOW - timedelta(hours=2))
    model["_behaviour"]["beacon.md"] = TimeoutError("llm timed out")

    first = runner.run_nightly()

    assert first["status"] == "partial"
    assert first["failed_projects"] == ["beacon"]
    assert first["projects_resolved"] == [CANONICAL]
    assert first["watermark_advanced"] == [CANONICAL, ALIAS]
    assert _marks(store) == {CANONICAL: PASS_START, ALIAS: PASS_START}

    model["_behaviour"].clear()
    clock["now"] = NOW + timedelta(days=1)
    second = runner.run_nightly()

    assert len(_orbit_prompts(model)) == 1, "the alias's note went to the model twice"
    assert second["projects_resolved"] == ["beacon"]
    assert "folded_projects" not in second


def test_a_held_alias_backlog_is_picked_up_once_and_a_resolved_note_is_not_resent(
    store, clock, model
) -> None:
    """Each slug's own watermark selects, then the groups fold.

    ``orbit`` resolved yesterday. The alias never did (it had no target), so
    its note from two days ago is still pending and is sent now. A note naming
    both was resolved with ``orbit`` yesterday and follows ``orbit``'s mark:
    it is not sent again by way of the alias.
    """
    watermark.advance([CANONICAL], NOW - timedelta(days=1), store)
    _note(store, "2026-09-19-wt", f"Held in project/{ALIAS}: the antenna passed review.",
          NOW - timedelta(days=2))
    _note(store, "2026-09-19-both",
          f"project/{CANONICAL} and project/{ALIAS}: already consolidated.",
          NOW - timedelta(days=2))
    _note(store, "2026-09-21-main", f"Worked on project/{CANONICAL}: telemetry is green.",
          NOW - timedelta(hours=3))

    result = runner.run_nightly()

    [prompt] = _orbit_prompts(model)
    assert "the antenna passed review" in prompt
    assert "telemetry is green" in prompt
    assert "already consolidated" not in prompt
    assert result["folded_projects"] == {ALIAS: {"into": CANONICAL, "notes": 1}}
    assert _marks(store) == {CANONICAL: PASS_START, ALIAS: PASS_START}


def test_a_failed_canonical_group_holds_its_aliases_marks_too(store, clock, model) -> None:
    _note(store, "2026-09-21-wt", f"Worked in project/{ALIAS}.", NOW - timedelta(hours=2))
    model["_behaviour"][f"{CANONICAL}-status.md"] = TimeoutError("llm timed out")

    result = runner.run_nightly()

    assert result["failed_projects"] == [CANONICAL]
    assert result["folded_projects"] == {ALIAS: {"into": CANONICAL, "notes": 1}}
    assert _marks(store) == {}

    # Self-heal: the next pass sends it again.
    model["_behaviour"].clear()
    clock["now"] = NOW + timedelta(days=1)
    runner.run_nightly()
    assert len(_orbit_prompts(model)) == 2


def test_a_resume_position_inside_an_alias_note_is_honoured_next_pass(
    store, clock, model, monkeypatch
) -> None:
    """The canonical group may consist of alias notes only, and stop mid-note.

    Both marks record the position; the next pass shows the rest of the note
    from that character on, not from the start.
    """
    monkeypatch.setattr(runner, "MAX_NOTES_CHARS", 400)
    monkeypatch.setattr(config.consolidation.nightly, "max_prompts_per_project", 1)
    body = f"Worked in project/{ALIAS}. " + "telemetry " * 80
    _note(store, "2026-09-21-wt", body, NOW - timedelta(hours=2))

    first = runner.run_nightly()

    resume = first["watermark_resume"][CANONICAL]
    assert resume["path"] == "daily/2026-09-21-wt.md" and resume["offset"] > 0
    assert _marks(store) == {CANONICAL: resume, ALIAS: resume}

    clock["now"] = NOW + timedelta(days=1)
    runner.run_nightly()

    second = _orbit_prompts(model)[1]
    assert f"[excerpt: characters {resume['offset']}-" in second


# ---------------------------------------------------------------------------
# Reversal and the weekly pass
# ---------------------------------------------------------------------------


def test_deleting_the_alias_line_undoes_the_fold(store, clock, model) -> None:
    (store / aliases.ALIAS_FILENAME).write_text("aliases: {}\n", encoding="utf-8")
    _note(store, "2026-09-21-wt", f"Worked in project/{ALIAS}.", NOW - timedelta(hours=2))

    result = runner.run_nightly()

    assert result["skipped_no_target_projects"] == [ALIAS]
    assert "folded_projects" not in result
    assert _orbit_prompts(model) == []


def test_weekly_folds_and_keeps_an_unresolved_aliases_notes_in_place(
    store, clock, model
) -> None:
    """Archival matches notes to groups by the slugs they carry.

    When the canonical group fails, a note carrying only the alias must stay
    in ``daily/`` like the canonical's own, not retire because the alias slug
    is in no unresolved list. ``beacon`` resolves, so the pass archives.
    """
    alias_note = _note(store, "2026-09-20-wt", f"Worked in project/{ALIAS}.",
                       NOW - timedelta(days=1))
    beacon_note = _note(store, "2026-09-20-beacon", "Worked on project/beacon.",
                        NOW - timedelta(days=1))
    model["_behaviour"][f"{CANONICAL}-status.md"] = TimeoutError("llm timed out")

    result = runner.run_consolidation()

    assert result["failed_projects"] == [CANONICAL]
    assert result["folded_projects"] == {ALIAS: {"into": CANONICAL, "notes": 1}}
    assert "skipped_no_target_projects" not in result
    assert alias_note.exists(), "an unresolved alias's note was archived"
    assert not beacon_note.exists()


# ---------------------------------------------------------------------------
# No alias file: today's behaviour, byte for byte
# ---------------------------------------------------------------------------


def _reference_group_by_project(daily_notes: list[dict]) -> dict[str, list[dict]]:
    """The grouping as it was before aliases were read, kept verbatim as the golden."""
    groups = {}
    for note in daily_notes:
        for m in note["mentions"]:
            if m.startswith("project/"):
                pid = m.split("project/")[1]
                if pid not in groups:
                    groups[pid] = []
                groups[pid].append(note)
    return groups


def test_without_an_alias_file_grouping_is_unchanged(tmp_path, monkeypatch) -> None:
    root = _seed(tmp_path / "store", alias_file=False)
    _point_config_at(root, monkeypatch)
    notes = [
        {"filepath": f"/x/{i}.md", "date": "2026-09-21", "mentions": mentions}
        for i, mentions in enumerate([
            [f"project/{ALIAS}"],
            [f"project/{CANONICAL}", f"project/{ALIAS}"],
            ["project/Orbit", "person/someone"],
            ["person/only"],
        ])
    ]
    grouped = runner._group_by_project(notes)

    folded, folds = runner._fold_aliases(grouped)

    assert folded is grouped
    assert folds == {}
    assert folded == _reference_group_by_project(notes)


def test_a_slug_that_is_nobodys_alias_keeps_its_group_and_spelling(store) -> None:
    notes = [
        {"filepath": "/x/a.md", "date": "2026-09-21", "mentions": ["project/Beacon"]},
        {"filepath": "/x/b.md", "date": "2026-09-21", "mentions": [f"project/{CANONICAL}"]},
    ]
    grouped = runner._group_by_project(notes)

    folded, folds = runner._fold_aliases(grouped)

    assert folded == grouped and list(folded) == ["Beacon", CANONICAL]
    assert folds == {}


def _run_both_passes(root: Path, mp: pytest.MonkeyPatch, *, fold: bool) -> tuple[dict, dict, dict, dict[str, bytes]]:
    """One nightly, then one weekly an hour later, on a store with no alias file."""
    _point_config_at(root, mp)
    state = {"now": NOW}
    mp.setattr(activity_gate, "_utc_now", lambda: state["now"])
    mp.setattr(runner, "_utc_now", lambda: state["now"])
    if not fold:
        mp.setattr(runner, "_fold_aliases", lambda grouped: (grouped, {}))
    _note(root, "2026-09-20-wt", f"Worked in project/{ALIAS}.", NOW - timedelta(days=1))
    _note(root, "2026-09-20-main", f"project/{CANONICAL}: the launch window is confirmed.",
          NOW - timedelta(days=1))
    _note(root, "2026-09-20-beacon", "Worked on project/beacon.", NOW - timedelta(days=1))
    nightly = runner.run_nightly()
    marks = _marks(root)
    state["now"] = NOW + timedelta(hours=1)
    weekly = runner.run_consolidation()
    files = {
        str(p.relative_to(root)): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
        and not p.name.startswith(".palinode.db")
        and not {".audit", ".palinode"} & set(p.relative_to(root).parts)
    }
    return nightly, weekly, marks, files


def test_without_an_alias_file_both_passes_are_byte_identical(tmp_path, model) -> None:
    """The same store twice: through the fold, and with the fold replaced by identity.

    Compared: both run summaries, the watermarks, and every file in the store.
    """
    runs = []
    for fold in (True, False):
        root = _seed(tmp_path / f"store-{fold}", alias_file=False)
        with pytest.MonkeyPatch.context() as mp:
            runs.append(_run_both_passes(root, mp, fold=fold))

    (n_fold, w_fold, m_fold, f_fold), (n_old, w_old, m_old, f_old) = runs
    assert n_fold["status"] == "success" and n_fold["projects_compacted_ids"] == [CANONICAL]
    assert n_fold["skipped_no_target_projects"] == [ALIAS]
    assert "folded_projects" not in n_fold and "folded_projects" not in w_fold
    assert json.dumps(n_fold, sort_keys=True) == json.dumps(n_old, sort_keys=True)
    assert json.dumps(w_fold, sort_keys=True) == json.dumps(w_old, sort_keys=True)
    assert m_fold == m_old == {CANONICAL: PASS_START, "beacon": PASS_START}
    assert f_fold == f_old
