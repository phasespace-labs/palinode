"""Executor floor: a ``layer: status`` document keeps at least one live fact.

The runner skips a consolidation target with no ``<!-- fact:… -->`` marker, and
every compaction op addresses a fact that already exists, so a pass that
archives a status layer's last line leaves that project skipped by every later
pass. A pass that judges a fresh seed line "stale and redundant" would do just
that, and the project would drop out of consolidation.

The floor refuses the op that would empty the layer and counts it with the
other document-regime refusals (``protected_rejected``); the rest of the batch
still applies, and documents that are not status layers behave as before.

Real files under ``tmp_path``; the executor is a file-mutation layer with no
database of its own.
"""
from __future__ import annotations

import logging
from pathlib import Path

import pytest

from palinode.consolidation.executor import apply_operations
from palinode.consolidation.fact_ids import live_fact_count
from palinode.core.config import config
from palinode.core.parser import split_frontmatter


@pytest.fixture(autouse=True)
def mem(tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(config, "memory_dir", str(tmp_path))
    (tmp_path / "projects").mkdir()
    return tmp_path


def _doc(frontmatter: str, *lines: str) -> str:
    return f"---\n{frontmatter}---\n\n# p — status\n\n" + "".join(f"{line}\n" for line in lines)


_STATUS_FM = "id: projects-p-status\ncategory: projects\ntype: ProjectSnapshot\nlayer: status\n"
#: The same file with no ``layer:`` — what a status file written before
#: ``project init`` looks like, and what the floor must leave alone.
_PLAIN_FM = "id: projects-p-status\ncategory: projects\n"

_SEED = "- [2026-11-20] Status layer created by `palinode project init p`. <!-- fact:seed -->"
_SECOND = "- [2026-11-21] Shipped the parser. <!-- fact:second -->"


def _write(mem: Path, name: str, content: str) -> Path:
    path = mem / "projects" / name
    path.write_text(content, encoding="utf-8")
    return path


def _live(path: Path) -> int:
    return live_fact_count(split_frontmatter(path.read_text(encoding="utf-8"))[1])


def _archive(fact_id: str) -> dict:
    return {"op": "ARCHIVE", "id": fact_id, "rationale": "stale and redundant"}


def test_archiving_the_only_live_fact_of_a_status_layer_is_refused(mem, caplog):
    path = _write(mem, "p-status.md", _doc(_STATUS_FM, _SEED))
    batch = [
        {"op": "UPDATE", "id": "seed", "new_text": "[2026-11-20] Seeded by project init."},
        _archive("seed"),
    ]

    with caplog.at_level(logging.WARNING, logger="palinode.consolidation.executor"):
        stats = apply_operations(str(path), batch)

    assert stats["protected_rejected"] == 1
    assert stats["archived"] == 0
    assert stats["updated"] == 1, "the rest of the batch still applies"
    assert _live(path) == 1
    assert "Seeded by project init. <!-- fact:seed -->" in path.read_text(encoding="utf-8")
    assert not (mem / "projects" / "p-history.md").exists(), "a refused op writes no history"
    line = next(r.getMessage() for r in caplog.records if "status-layer floor" in r.getMessage())
    assert str(path) in line and "seed" in line


def test_the_same_batch_on_a_document_that_is_not_a_status_layer_archives(mem):
    path = _write(mem, "p-status.md", _doc(_PLAIN_FM, _SEED))

    stats = apply_operations(str(path), [_archive("seed")])

    assert stats["archived"] == 1
    assert stats["protected_rejected"] == 0
    assert _live(path) == 0


def test_archiving_one_of_two_live_facts_applies(mem):
    path = _write(mem, "p-status.md", _doc(_STATUS_FM, _SEED, _SECOND))

    stats = apply_operations(str(path), [_archive("seed")])

    assert stats["archived"] == 1
    assert stats["protected_rejected"] == 0
    assert _live(path) == 1
    assert "fact:second" in path.read_text(encoding="utf-8")


def test_in_one_batch_the_first_archive_applies_and_the_one_that_would_empty_it_is_refused(mem):
    path = _write(mem, "p-status.md", _doc(_STATUS_FM, _SEED, _SECOND))

    stats = apply_operations(str(path), [_archive("seed"), _archive("second")])

    assert stats["archived"] == 1
    assert stats["protected_rejected"] == 1
    assert _live(path) == 1


def test_a_date_range_that_would_retire_every_live_fact_is_refused_whole(mem):
    path = _write(mem, "p-status.md", _doc(_STATUS_FM, _SEED, _SECOND))

    stats = apply_operations(
        str(path), [{"op": "ARCHIVE_BEFORE", "before": "2026-11-25", "rationale": "old"}]
    )

    assert stats["archived"] == 0
    assert stats["protected_rejected"] == 1
    assert _live(path) == 2


def test_retracting_the_only_live_fact_is_refused(mem):
    path = _write(mem, "p-status.md", _doc(_STATUS_FM, _SEED))

    stats = apply_operations(str(path), [{"op": "RETRACT", "id": "seed", "reason": "wrong"}])

    assert stats["retracted"] == 0
    assert stats["protected_rejected"] == 1
    assert _live(path) == 1


def test_a_tombstone_is_not_a_live_fact(mem):
    tombstone = "- ~~old claim~~ [superseded 2026-11-19] <!-- fact:old -->"
    path = _write(mem, "p-status.md", _doc(_STATUS_FM, tombstone, _SEED))

    stats = apply_operations(str(path), [_archive("seed")])

    assert stats["protected_rejected"] == 1
    assert _live(path) == 1


def test_supersede_keeps_a_live_fact_and_applies(mem):
    path = _write(mem, "p-status.md", _doc(_STATUS_FM, _SEED))

    stats = apply_operations(
        str(path),
        [{"op": "SUPERSEDE", "id": "seed", "new_text": "[2026-11-27] Current state.", "reason": "newer"}],
    )

    assert stats["superseded"] == 1
    assert stats["protected_rejected"] == 0
    assert _live(path) == 1


def test_an_unmatched_archive_is_still_counted_unmatched(mem):
    path = _write(mem, "p-status.md", _doc(_STATUS_FM, _SEED))

    stats = apply_operations(str(path), [_archive("nope")])

    assert stats["unmatched"] == 1
    assert stats["protected_rejected"] == 0
