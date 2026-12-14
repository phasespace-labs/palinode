"""The session-start text the server renders for a client.

``POST /context/prime`` returns ``text``: the whole digest (recent snapshots,
core memories, projects, recent decisions, open action items) rendered once,
framed, and packed against the budget for the caller's ``client`` and its own
``max_chars`` ceiling. The hooks and plugins inject it unchanged, so every
client gets every section the server selected instead of rebuilding a subset.

Real frontmatter files under ``tmp_path`` and a real SQLite DB; nothing mocked.
"""
from __future__ import annotations

import itertools
import os
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from palinode.api.server import app
from palinode.core import store
from palinode.core.config import config
from palinode.core.framing import MEMORY_IS_DATA
from palinode.core.packing import SURFACE_STARTUP, budget_from_config

client = TestClient(app)

_STAMPS = itertools.count(1_700_000_000, 60)


def _seed(root, rel: str, meta: dict[str, Any], body: str = "body") -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{yaml.safe_dump(meta)}---\n\n{body}\n", encoding="utf-8")
    stamp = next(_STAMPS)
    os.utime(path, (stamp, stamp))


@pytest.fixture
def memory_dir(tmp_path, monkeypatch):
    monkeypatch.delenv("PALINODE_PROJECT", raising=False)
    monkeypatch.setattr(config, "memory_dir", str(tmp_path))
    monkeypatch.setattr(config, "db_path", str(tmp_path / ".palinode.db"))
    monkeypatch.setattr(config.context, "injection_max_chars", 6000)
    monkeypatch.setattr(config.context, "injection_max_tokens", 1500)
    monkeypatch.setattr(config.context, "injection_by_client", {})
    store.init_db()
    return tmp_path


@pytest.fixture
def orbit(memory_dir):
    """A project with a wrap note, a decision and a core memory."""
    _seed(memory_dir, "projects/orbit-snapshot-2026-12-01.md", {
        "type": "ProjectSnapshot", "title": "orbit snapshot",
        "description": "Left off wiring the retry path", "entities": ["project/orbit"],
    })
    _seed(memory_dir, "decisions/orbit-retry-policy.md", {
        "type": "Decision", "title": "orbit retry policy",
        "description": "Retry three times, then park the job", "entities": ["project/orbit"],
    })
    _seed(memory_dir, "insights/house-style.md", {
        "type": "Insight", "title": "house style", "core": True,
        "description": "Short sentences; cite the file",
    })
    return memory_dir


def _prime(**body: Any) -> dict[str, Any]:
    res = client.post("/context/prime", json={"project": "orbit", **body})
    assert res.status_code == 200, res.text
    return res.json()


def test_text_carries_every_selected_section(orbit):
    text = _prime()["text"]
    lines = text.splitlines()
    assert lines[0].startswith("## Session context: project/orbit")
    assert lines[1] == MEMORY_IS_DATA
    # The sections a hook used to drop: where the last session left off and
    # what it decided, next to the core memory it always showed.
    assert "### Recent snapshots" in lines
    assert "- [projects/orbit-snapshot-2026-12-01.md] orbit snapshot" \
        " — Left off wiring the retry path" in lines
    assert "### Recent decisions" in lines
    assert any(line.startswith("- [decisions/orbit-retry-policy.md]") for line in lines)
    assert "### Core memories" in lines
    assert any(line.startswith("- [insights/house-style.md]") for line in lines)
    assert "palinode_search" in lines[-1]


def test_text_is_empty_when_nothing_is_in_scope(memory_dir):
    assert _prime()["text"] == ""


def test_text_respects_the_callers_ceiling(orbit):
    for n in range(12):
        _seed(orbit, f"decisions/orbit-extra-{n}.md", {
            "type": "Decision", "title": f"orbit extra {n}",
            "description": "x" * 150, "entities": ["project/orbit"],
        })
    full = _prime()["text"]
    capped = _prime(max_chars=700)["text"]
    assert len(full) > 700
    assert 0 < len(capped) <= 700
    # The snapshot packs first: a tight ceiling costs decisions, not the
    # "where you left off" line.
    assert "[projects/orbit-snapshot-2026-12-01.md]" in capped


def test_a_ceiling_never_raises_the_configured_budget(monkeypatch):
    monkeypatch.setattr(config.context, "injection_max_chars", 500)
    monkeypatch.setattr(config.context, "injection_by_client", {})
    assert budget_from_config(SURFACE_STARTUP, max_chars_cap=4000).max_chars == 500
    assert budget_from_config(SURFACE_STARTUP, max_chars_cap=300).max_chars == 300
    assert budget_from_config(SURFACE_STARTUP, max_chars_cap=0).max_chars == 500
    # An unlimited configured budget takes the caller's ceiling as the cap.
    monkeypatch.setattr(config.context, "injection_max_chars", 0)
    assert budget_from_config(SURFACE_STARTUP, max_chars_cap=300).max_chars == 300


def test_a_client_entry_overrides_the_shared_budget_key_by_key(monkeypatch):
    monkeypatch.setattr(config.context, "injection_max_chars", 6000)
    monkeypatch.setattr(config.context, "injection_max_tokens", 1500)
    monkeypatch.setattr(config.context, "injection_by_client", {"codex": {"max_chars": 2000}})
    codex = budget_from_config(SURFACE_STARTUP, client="codex")
    assert (codex.max_chars, codex.max_tokens) == (2000, 1500)
    other = budget_from_config(SURFACE_STARTUP, client="cursor")
    assert (other.max_chars, other.max_tokens) == (6000, 1500)
    assert budget_from_config(SURFACE_STARTUP).max_chars == 6000


def test_a_client_entry_budgets_the_rendered_text(orbit, monkeypatch):
    for n in range(12):
        _seed(orbit, f"decisions/orbit-extra-{n}.md", {
            "type": "Decision", "title": f"orbit extra {n}",
            "description": "x" * 150, "entities": ["project/orbit"],
        })
    monkeypatch.setattr(config.context, "injection_by_client", {"codex": {"max_chars": 900}})
    assert len(_prime(client="codex")["text"]) <= 900
    assert len(_prime(client="claude-code")["text"]) > 900


@pytest.mark.parametrize("bad", ["", "Claude Code", "-codex", "a" * 65])
def test_a_malformed_client_name_is_refused(memory_dir, bad):
    res = client.post("/context/prime", json={"client": bad})
    assert res.status_code == 422


def test_a_negative_ceiling_is_refused(memory_dir):
    res = client.post("/context/prime", json={"max_chars": -1})
    assert res.status_code == 422
