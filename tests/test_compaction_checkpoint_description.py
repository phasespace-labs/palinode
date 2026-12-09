"""A compaction checkpoint's auto-description is written from where the session stands.

The PostCompact hook saves Claude Code's summary after a fixed preamble, with
the analysis (an oldest-first walk through the session) ahead of the summary.
A description written from the head of the file named where the session
began. These tests run the real hook (stub ``curl``), the real save route into
a temporary store and the real description backfill; only the model call is
replaced, to capture what it was asked to describe.
"""
from __future__ import annotations

import pytest

from palinode.api import enrichment
from palinode.core.config import config
from palinode.core.parser import parse_frontmatter
from tests import test_post_compact_hook as _hook

memory_dir = _hook.memory_dir

OLDEST = "Started the orbit release preparation and opened the first alpha PR"
CURRENT = "Deployed orbit v2.1 to every host; next: close the release milestone"

#: Claude Code's shape: a long, oldest-first analysis, then the summary, whose
#: end holds the current work and the next step.
LONG_SESSION = (
    "<analysis>\n"
    + f"1. {OLDEST}.\n"
    + "".join(f"{i}. Worked through an intermediate orbit step, number {i}.\n"
              for i in range(2, 60))
    + "</analysis>\n\n<summary>\n"
    + "1. Primary Request and Intent: ship the orbit release.\n"
    + "".join(f"{i}. Detail line {i} about files and fixes in the orbit work.\n"
              for i in range(2, 20))
    + f"20. Current Work: {CURRENT}.\n"
    + "</summary>"
)


def _checkpoint_path(memory_dir):
    (path,) = list(memory_dir.rglob("compaction-checkpoint-*.md"))
    return path


def _checkpoint(tmp_path, memory_dir) -> str:
    """Run the hook and save its payload; the stored checkpoint's text."""
    _proc, _calls, payload = _hook._run(tmp_path, summary=LONG_SESSION, trigger="manual")
    _hook._save_through_api(payload)
    return _checkpoint_path(memory_dir).read_text(encoding="utf-8")


def test_the_head_of_a_long_checkpoint_is_the_oldest_events(tmp_path, memory_dir):
    """The premise: what the description used to be written from."""
    text = _checkpoint(tmp_path, memory_dir)
    assert OLDEST in text[:1500]
    assert CURRENT not in text[:1500]


def test_a_checkpoint_is_described_from_the_end_of_its_summary(tmp_path, memory_dir):
    described = enrichment._description_input(_checkpoint(tmp_path, memory_dir))
    assert CURRENT in described
    assert OLDEST not in described
    assert "intermediate orbit step" not in described  # nothing from the analysis
    assert len(described) <= 1500


def test_a_checkpoint_without_a_summary_heading_is_described_from_its_end():
    content = (
        "---\ntype: ProjectSnapshot\nsource: claude-code-compaction\n---\n\n"
        f"Preamble.\n\n---\n\n{OLDEST}.\n" + "filler line\n" * 200 + f"{CURRENT}.\n"
    )
    described = enrichment._description_input(content)
    assert described.endswith(f"{CURRENT}.")
    assert OLDEST not in described


def test_every_other_memory_is_still_described_from_its_head():
    content = "---\ntype: Decision\nsource: api\n---\n\n## Summary\n" + "x" * 3000
    assert enrichment._description_input(content) == content[:1500]
    plain = "No frontmatter. " * 200
    assert enrichment._description_input(plain) == plain[:1500]


def test_the_backfill_describes_the_current_state(tmp_path, memory_dir, monkeypatch):
    from palinode.api.routers.memory import generate_summaries_api

    _checkpoint(tmp_path, memory_dir)
    prompts: list[str] = []

    def model(prompt: str, max_chars: int, timeout: float) -> str:
        prompts.append(prompt)
        return "Orbit v2.1 is deployed everywhere and the release milestone is next."

    monkeypatch.setattr(config.auto_summary, "enabled", True)
    monkeypatch.setattr(enrichment, "_chat_primary_oneliner", model)
    result = generate_summaries_api()

    assert result["descriptions_generated"] == 1
    (prompt,) = prompts
    assert CURRENT in prompt
    assert OLDEST not in prompt
    meta, _ = parse_frontmatter(_checkpoint_path(memory_dir).read_text(encoding="utf-8"))
    assert meta["description"] == (
        "Orbit v2.1 is deployed everywhere and the release milestone is next."
    )


@pytest.fixture(autouse=True)
def _no_git(monkeypatch):
    monkeypatch.setattr(config.git, "auto_commit", False)
