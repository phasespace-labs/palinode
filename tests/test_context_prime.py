"""ADR-009 Layer 1 slice 4 — scope semantics on POST /context/prime.

The frozen client contract: the SessionStart hook POSTs ``{cwd, session_id}``
and discards the body, so a bare hook-shaped request must always 200. The
response is the ADR-012 digest (contract pinned by test_context_prime_262.py)
extended with ``mode`` + ``scope_chain``; ``scoped`` mode (the default
post-flip) drops core memories whose explicit ``scope:`` frontmatter is off
the resolved chain, while unscoped memories always pass (ADR-009 §7).

Note: slice 4's original design returned the raw ``/list`` row shape; the
shipped ADR-012 Layer 4 endpoint established the digest response
instead, so the classic↔``/list?core_only`` *shape* equivalence is gone —
these tests assert the same *selection* semantics on the digest rows.
"""
import os

import pytest
from fastapi.testclient import TestClient

from palinode.api.server import app
from palinode.core import aliases, store
from palinode.core.config import config
from palinode.core.scope import ScopeChain, resolve_scope_chain, with_other_projects

client = TestClient(app)

DIGEST_KEYS = {
    "project",
    "project_resolved_by",
    "project_known",
    "core_memories",
    "recent_decisions",
    "open_action_items",
    "recent_snapshots",
    # The Projects section (palinode.core.active_projects): its rows, and
    # whether they were derived or are a hand-written index's pointer.
    "active_projects",
    "active_projects_source",
    "_palinode_hint",
    "mode",
    "scope_chain",
    # The delivery receipt for this digest — which records, at which exact
    # revisions, this session was primed with (palinode.core.receipt).
    "receipt",
    # The session-start text rendered from this digest, which the hooks and
    # plugins inject as they receive it; empty when the digest is empty.
    "text",
    # Present whenever an injection budget is configured (it is, by default):
    # what the payload cost and what the budget withheld. A digest built with
    # both caps at 0 carries neither this nor `_contested_partial`; see
    # tests/test_context_prime_budget.py.
    "_budget",
    # How many core memories tagged to another project the scoped digest
    # left out, so an empty scoped digest says why.
    "other_projects_withheld",
}


@pytest.fixture
def scoped_memory_dir(tmp_path, monkeypatch):
    monkeypatch.delenv("PALINODE_PROJECT", raising=False)
    old_memory_dir = config.memory_dir
    config.memory_dir = str(tmp_path)
    monkeypatch.setattr(config, "db_path", str(tmp_path / ".palinode.db"))
    store.init_db()

    os.makedirs(os.path.join(tmp_path, "decisions"))
    os.makedirs(os.path.join(tmp_path, "insights"))

    with open(os.path.join(tmp_path, "decisions", "legacy.md"), "w") as f:
        f.write("---\ntitle: Legacy\ncore: true\ndescription: unscoped\n---\nbody")

    with open(os.path.join(tmp_path, "decisions", "ours.md"), "w") as f:
        f.write("---\ntitle: Ours\ncore: true\nscope: project/palinode\n---\nbody")

    with open(os.path.join(tmp_path, "decisions", "theirs.md"), "w") as f:
        f.write("---\ntitle: Theirs\ncore: true\nscope: project/other\n---\nbody")

    # On-chain when the harness level matches, but not core — prime's
    # core_memories section never selects it.
    with open(os.path.join(tmp_path, "insights", "prefs.md"), "w") as f:
        f.write("---\ntitle: Prefs\ncore: false\nscope: harness/claude-code\n---\nbody")

    yield str(tmp_path)
    config.memory_dir = old_memory_dir


def _core_files(res) -> set[str]:
    return {row["file"] for row in res.json()["core_memories"]}


NON_PROJECT_LEVELS = ("session", "agent", "harness", "member", "org")


@pytest.fixture
def all_level_memory_dir(scoped_memory_dir, tmp_path):
    for level in NON_PROJECT_LEVELS:
        for name in ("abc", "other"):
            (tmp_path / "decisions" / f"{level}-{name}.md").write_text(
                f"---\ntitle: {level} {name}\ncore: true\nscope: {level}/{name}\n---\nbody",
                encoding="utf-8",
            )
    return scoped_memory_dir


@pytest.mark.parametrize("level", NON_PROJECT_LEVELS)
def test_nonproject_override_forms_select_same_scoped_core(all_level_memory_dir, level):
    """The bare value and the entity-ref form select the same scoped core."""
    bare = client.post("/context/prime", json={"scope": {level: "abc"}})
    res = client.post("/context/prime", json={"scope": {level: f"{level}/abc"}})
    assert bare.status_code == res.status_code == 200
    expected = ([f"{level}/abc"], {"decisions/legacy.md", f"decisions/{level}-abc.md"})
    assert (bare.json()["scope_chain"], _core_files(bare)) == expected
    assert (res.json()["scope_chain"], _core_files(res)) == expected


@pytest.mark.parametrize("level", NON_PROJECT_LEVELS)
def test_nonproject_override_preserves_other_level_prefix(all_level_memory_dir, level):
    res = client.post("/context/prime", json={"scope": {level: "project/palinode"}})
    assert res.status_code == 200
    assert res.json()["scope_chain"] == [f"{level}/project/palinode"]
    assert _core_files(res) == {"decisions/legacy.md"}


@pytest.mark.parametrize("level", NON_PROJECT_LEVELS)
@pytest.mark.parametrize("entity_ref", [False, True], ids=["bare", "entity-ref"])
def test_resolved_nonproject_forms_select_same_scoped_core(
    all_level_memory_dir, monkeypatch, level, entity_ref,
):
    from palinode.core.scope import search_scope_chain

    value = f"{level}/abc" if entity_ref else "abc"
    session_id = value if level == "session" else None
    for identity_level in NON_PROJECT_LEVELS[1:]:
        monkeypatch.setattr(config.scope, identity_level, None)
    if level != "session":
        monkeypatch.setattr(config.scope, level, value)

    chain = resolve_scope_chain(config, session_id=session_id)
    assert getattr(chain, level) == "abc"
    assert chain.as_list() == [f"{level}/abc"]
    res = client.post("/context/prime", json={"session_id": session_id})
    assert res.status_code == 200
    assert res.json()["scope_chain"] == chain.as_list()
    assert _core_files(res) == {"decisions/legacy.md", f"decisions/{level}-abc.md"}

    search_chain = search_scope_chain(context=["project/palinode"], session_id=session_id)
    assert search_chain is not None
    assert getattr(search_chain, level) == "abc"
    assert search_chain.as_list() == ScopeChain(**{level: "abc"}, project="palinode").as_list()


@pytest.mark.parametrize("level", NON_PROJECT_LEVELS)
def test_scope_level_name_strips_only_one_own_prefix(level, monkeypatch):
    from palinode.core.scope import scope_level_name

    for value, name in (
        (None, None), ("", ""), ("abc", "abc"), (f"{level}/abc", "abc"),
        (f"{level}/{level}/abc", f"{level}/abc"), ("project/abc", "project/abc"),
    ):
        assert scope_level_name(level, value) == name
        chain = ScopeChain(**{level: name})
        assert getattr(chain, level) == name
        assert chain.as_list() == ([f"{level}/{name}"] if name else [])
        assert with_other_projects(chain).as_list() == chain.as_list()
        if level == "session":
            resolved = resolve_scope_chain(config, session_id=value)
        else:
            monkeypatch.setattr(config.scope, level, value)
            resolved = resolve_scope_chain(config)
        assert getattr(resolved, level) == name


# ── the frozen hook contract ──────────────────────────────────────────────


def test_hook_shaped_request_returns_200(scoped_memory_dir):
    res = client.post(
        "/context/prime",
        json={"cwd": "/home/user/projects/palinode", "session_id": "abc-123"},
    )
    assert res.status_code == 200
    body = res.json()
    assert set(body) == DIGEST_KEYS
    assert body["mode"] == "scoped"  # config default post-flip


def test_empty_body_is_accepted(scoped_memory_dir):
    res = client.post("/context/prime", json={})
    assert res.status_code == 200
    # No cwd, no session, no configured scope levels → empty chain → scoped
    # mode admits only unscoped files (classic behavior for legacy memories).
    assert _core_files(res) == {"decisions/legacy.md"}


def test_session_and_project_land_on_the_chain(scoped_memory_dir):
    res = client.post(
        "/context/prime",
        json={"cwd": "/home/user/projects/palinode", "session_id": "abc-123"},
    )
    chain = res.json()["scope_chain"]
    assert "session/abc-123" in chain
    assert "project/palinode" in chain


# ── mode semantics ────────────────────────────────────────────────────────


def test_classic_mode_selects_all_core(scoped_memory_dir):
    res = client.post("/context/prime", json={"mode": "classic"})
    assert res.json()["mode"] == "classic"
    assert _core_files(res) == {
        "decisions/legacy.md",
        "decisions/ours.md",
        "decisions/theirs.md",
    }


def test_scoped_mode_filters_by_cwd_resolved_project(scoped_memory_dir):
    res = client.post("/context/prime", json={"cwd": "/w/palinode"})
    # Theirs is off-chain; Prefs is on no chain level here and not core anyway.
    assert _core_files(res) == {"decisions/legacy.md", "decisions/ours.md"}

    res = client.post("/context/prime", json={"cwd": "/w/unrelated-repo"})
    assert _core_files(res) == {"decisions/legacy.md"}  # both explicit scopes off-chain


def test_request_mode_overrides_config(scoped_memory_dir, monkeypatch):
    monkeypatch.setattr(config.scope, "prime_mode", "classic")
    res = client.post("/context/prime", json={"cwd": "/w/palinode", "mode": "scoped"})
    assert res.json()["mode"] == "scoped"
    assert _core_files(res) == {"decisions/legacy.md", "decisions/ours.md"}


def test_unknown_configured_mode_falls_back_to_scoped(scoped_memory_dir, monkeypatch):
    monkeypatch.setattr(config.scope, "prime_mode", "bananas")
    res = client.post("/context/prime", json={"cwd": "/w/palinode"})
    assert res.status_code == 200
    assert res.json()["mode"] == "scoped"


def test_invalid_request_mode_is_rejected(scoped_memory_dir):
    res = client.post("/context/prime", json={"mode": "smart"})
    assert res.status_code == 422  # Layer 3 mode — not accepted in Layer 1


# ── explicit scope override (ADR-009 §3.5) ────────────────────────────────


@pytest.mark.parametrize(
    "request_body",
    [
        {"project": "palinode"},
        {"project": "project/palinode"},
        {"scope": {"project": "palinode"}},
        {"scope": {"project": "project/palinode"}},
        {"project": "palinode-alias"},
        {"project": "project/PALINODE-ALIAS"},
        {"scope": {"project": "palinode-alias"}},
        {"scope": {"project": "project/PALINODE-ALIAS"}},
    ],
    ids=[
        "project-slug", "project-ref", "override-slug", "override-ref",
        "project-alias", "project-alias-ref", "override-alias", "override-alias-ref",
    ],
)
def test_project_forms_select_same_scoped_core(scoped_memory_dir, tmp_path, request_body):
    (tmp_path / "entity-aliases.yaml").write_text(
        "aliases:\n  project/palinode:\n    - project/palinode-alias\n", encoding="utf-8",
    )
    aliases.reset_cache()
    try:
        res = client.post("/context/prime", json=request_body)
        assert res.status_code == 200
        assert res.json()["scope_chain"] == ["project/palinode"]
        assert _core_files(res) == {"decisions/legacy.md", "decisions/ours.md"}
    finally:
        aliases.reset_cache()


@pytest.mark.parametrize("override", [{}, {"project": None}, {"project": "project/palinode"}])
def test_override_project_is_independent_of_ambient_project(
    scoped_memory_dir, monkeypatch, override,
):
    monkeypatch.setenv("PALINODE_PROJECT", "other")
    res = client.post(
        "/context/prime",
        json={"cwd": "/w/other", "project": "other", "scope": override},
    )
    assert res.status_code == 200
    if override.get("project"):
        assert res.json()["scope_chain"] == ["project/palinode"]
        assert _core_files(res) == {"decisions/legacy.md", "decisions/ours.md"}
    else:
        assert res.json()["scope_chain"] == []
        assert _core_files(res) == {"decisions/legacy.md"}


def test_explicit_scope_override_drives_the_chain(scoped_memory_dir):
    res = client.post(
        "/context/prime",
        json={"cwd": "/w/palinode", "scope": {"project": "other"}},
    )
    # Override replaces resolution entirely: cwd's project/palinode is ignored.
    assert res.json()["scope_chain"] == ["project/other"]
    assert _core_files(res) == {"decisions/legacy.md", "decisions/theirs.md"}


def test_project_resolution_precedence(scoped_memory_dir, monkeypatch):
    # 1. PALINODE_PROJECT env beats cwd.
    monkeypatch.setenv("PALINODE_PROJECT", "project/palinode")
    res = client.post("/context/prime", json={"cwd": "/w/unrelated"})
    assert "project/palinode" in res.json()["scope_chain"]
    monkeypatch.delenv("PALINODE_PROJECT")

    # 2. project_map beats basename auto-detect.
    monkeypatch.setitem(config.context.project_map, "unrelated", "palinode")
    res = client.post("/context/prime", json={"cwd": "/w/unrelated"})
    assert "project/palinode" in res.json()["scope_chain"]


def test_rows_use_digest_shape(scoped_memory_dir):
    res = client.post("/context/prime", json={"cwd": "/w/palinode"})
    row = next(
        r for r in res.json()["core_memories"] if r["file"] == "decisions/ours.md"
    )
    assert set(row) == {"file", "summary"}
    assert row["summary"].startswith("Ours")


def test_scoped_filter_applies_to_project_sections(scoped_memory_dir, tmp_path):
    # A project-entity Decision with an off-chain explicit scope must not
    # surface in recent_decisions either — the chain filters every section.
    with open(os.path.join(tmp_path, "decisions", "offchain-decision.md"), "w") as f:
        f.write(
            "---\ntitle: OffChain\ntype: Decision\nscope: member/someone-else\n"
            "entities:\n- project/palinode\n---\nbody"
        )
    res = client.post("/context/prime", json={"cwd": "/w/palinode"})
    files = {r["file"] for r in res.json()["recent_decisions"]}
    assert "decisions/offchain-decision.md" not in files


def test_scoped_filter_applies_to_snapshot_section(scoped_memory_dir, tmp_path):
    # recent_snapshots inherits the digest's scope + visibility filtering:
    # a ProjectSnapshot for the resolved project surfaces, but one with an
    # off-chain explicit scope, and a private one whose owner is off-chain,
    # must not — the same chain that filters every other section.
    os.makedirs(os.path.join(tmp_path, "projects"))
    with open(os.path.join(tmp_path, "projects", "ours-snap.md"), "w") as f:
        f.write(
            "---\ntitle: OursSnap\ntype: ProjectSnapshot\n"
            "entities:\n- project/palinode\n---\nbody"
        )
    with open(os.path.join(tmp_path, "projects", "offchain-snap.md"), "w") as f:
        f.write(
            "---\ntitle: OffChainSnap\ntype: ProjectSnapshot\nscope: project/other\n"
            "entities:\n- project/palinode\n---\nbody"
        )
    with open(os.path.join(tmp_path, "projects", "private-snap.md"), "w") as f:
        f.write(
            "---\ntitle: PrivateSnap\ntype: ProjectSnapshot\n"
            "visibility: private\nscope: member/someone-else\n"
            "entities:\n- project/palinode\n---\nbody"
        )
    res = client.post("/context/prime", json={"cwd": "/w/palinode"})
    files = {r["file"] for r in res.json()["recent_snapshots"]}
    assert files == {"projects/ours-snap.md"}


def test_core_snapshot_renders_once_under_core(scoped_memory_dir, tmp_path):
    # A ProjectSnapshot flagged core: true satisfies both the
    # core-memory and the snapshot filters. It renders once, under Core
    # memories, the section every session-start surface renders. Before the
    # fix it went to Recent snapshots only, which the Claude Code hook never
    # shows, so a project's own record vanished from its own sessions.
    os.makedirs(os.path.join(tmp_path, "projects"))
    with open(os.path.join(tmp_path, "projects", "core-snap.md"), "w") as f:
        f.write(
            "---\ntitle: CoreSnap\ntype: ProjectSnapshot\ncore: true\n"
            "entities:\n- project/palinode\n---\nbody"
        )
    res = client.post("/context/prime", json={"cwd": "/w/palinode"})
    snap_files = {r["file"] for r in res.json()["recent_snapshots"]}
    core_files = {r["file"] for r in res.json()["core_memories"]}
    assert "projects/core-snap.md" in core_files
    assert "projects/core-snap.md" not in snap_files


def test_core_snapshot_does_not_take_a_dated_snapshot_slot(scoped_memory_dir, tmp_path):
    # The core record is excluded before Recent snapshots is sliced, so a
    # full set of dated wrap notes still fills that section.
    from palinode.core.context_prime import MAX_RECENT_SNAPSHOTS

    os.makedirs(os.path.join(tmp_path, "projects"))
    (tmp_path / "projects" / "record.md").write_text(
        "---\ntitle: Record\ntype: ProjectSnapshot\ncore: true\n"
        "last_updated: '2026-11-27T00:00:00+00:00'\n"
        "entities:\n- project/palinode\n---\nbody"
    )
    for i in range(MAX_RECENT_SNAPSHOTS):
        (tmp_path / "projects" / f"wrap-{i}.md").write_text(
            f"---\ntitle: Wrap {i}\ntype: ProjectSnapshot\n"
            f"last_updated: '2026-11-2{i}T00:00:00+00:00'\n"
            "entities:\n- project/palinode\n---\nbody"
        )
    res = client.post("/context/prime", json={"cwd": "/w/palinode"})
    snap_files = {r["file"] for r in res.json()["recent_snapshots"]}
    assert snap_files == {f"projects/wrap-{i}.md" for i in range(MAX_RECENT_SNAPSHOTS)}
    assert "projects/record.md" in _core_files(res)


# ── surface promotion: scoped selection on the MCP + CLI surfaces (slice 5) ──
#
# Neither session-start surface owns a scope resolver — both proxy
# POST /context/prime, so scoped mode (the config default) reaches them for
# free and the digest is built where the memory dir lives (correct for a remote
# API too). These forward a fake transport to the same TestClient the REST
# tests use, exercising the real scoped digest end-to-end through each surface.


@pytest.mark.asyncio
async def test_mcp_session_init_is_scoped(scoped_memory_dir, monkeypatch):
    import palinode.mcp as mcp

    async def _fake_post(path, json=None, timeout=30.0):
        # The httpx TestClient response already exposes .status_code / .json(),
        # which is all the session-init dispatch reads off the _post result.
        return client.post(path, json=json or {})

    monkeypatch.setattr(mcp, "_post", _fake_post)
    result = await mcp._dispatch_tool("palinode_session_init", {"cwd": "/w/palinode"})
    text = result[0].text
    assert "decisions/ours.md" in text  # scope project/palinode — on the chain
    assert "decisions/legacy.md" in text  # unscoped — always passes (ADR-009 §7)
    assert "decisions/theirs.md" not in text  # scope project/other — off-chain


def test_cli_prime_is_scoped(scoped_memory_dir):
    import importlib
    from unittest.mock import patch

    from click.testing import CliRunner

    from palinode.cli import _api

    prime_mod = importlib.import_module("palinode.cli.prime")

    class _Client:
        def post(self, path, json=None, timeout=None):
            return client.post(path, json=json or {})

    fake = _api.PalinodeAPI.__new__(_api.PalinodeAPI)
    fake.client = _Client()
    with patch.object(prime_mod, "api_client", fake):
        result = CliRunner().invoke(
            prime_mod.prime, ["--cwd", "/w/palinode", "--format", "text"]
        )
    assert result.exit_code == 0, result.output
    assert "decisions/ours.md" in result.output  # on-chain
    assert "decisions/legacy.md" in result.output  # unscoped
    assert "decisions/theirs.md" not in result.output  # off-chain, dropped


def test_non_core_project_record_is_not_a_recent_snapshot(scoped_memory_dir, tmp_path):
    # A project record is the project's living pointer, refreshed by every
    # session_end. Without core it would otherwise be the newest
    # ProjectSnapshot and push a dated wrap note out of Recent snapshots.
    from palinode.core.context_prime import MAX_RECENT_SNAPSHOTS

    os.makedirs(os.path.join(tmp_path, "projects"))
    (tmp_path / "projects" / "palinode.md").write_text(
        "---\ntitle: Record\ntype: ProjectSnapshot\nrecord_kind: project-record\n"
        "update_policy: replace\nlast_updated: '2026-11-29T00:00:00+00:00'\n"
        "entities:\n- project/palinode\n---\nbody"
    )
    for i in range(MAX_RECENT_SNAPSHOTS):
        (tmp_path / "projects" / f"wrap-{i}.md").write_text(
            f"---\ntitle: Wrap {i}\ntype: ProjectSnapshot\n"
            f"last_updated: '2026-11-2{i}T00:00:00+00:00'\n"
            "entities:\n- project/palinode\n---\nbody"
        )
    res = client.post("/context/prime", json={"cwd": "/w/palinode"})
    snap_files = {r["file"] for r in res.json()["recent_snapshots"]}
    assert snap_files == {f"projects/wrap-{i}.md" for i in range(MAX_RECENT_SNAPSHOTS)}
    assert "projects/palinode.md" not in _core_files(res)


def _wrap_notes(tmp_path, project: str) -> set[str]:
    """A full Recent snapshots section of dated wrap notes."""
    from palinode.core.context_prime import MAX_RECENT_SNAPSHOTS

    os.makedirs(os.path.join(tmp_path, "projects"), exist_ok=True)
    for i in range(MAX_RECENT_SNAPSHOTS):
        (tmp_path / "projects" / f"wrap-{i}.md").write_text(
            f"---\ntitle: Wrap {i}\ntype: ProjectSnapshot\n"
            f"last_updated: '2026-11-2{i}T00:00:00+00:00'\n"
            f"entities:\n- project/{project}\n---\nbody"
        )
    return {f"projects/wrap-{i}.md" for i in range(MAX_RECENT_SNAPSHOTS)}


def _snap_files(res) -> set[str]:
    return {row["file"] for row in res.json()["recent_snapshots"]}


def test_non_core_project_index_is_not_a_recent_snapshot(scoped_memory_dir, tmp_path):
    # A project index is the living list of active projects. Tagged with the
    # session's project and newer than every wrap note, it still takes no slot.
    wraps = _wrap_notes(tmp_path, "orbit")
    (tmp_path / "projects" / "active-projects.md").write_text(
        "---\ntitle: Active projects\ntype: ProjectSnapshot\nrecord_kind: project-index\n"
        "update_policy: replace\nlast_updated: '2026-11-29T00:00:00+00:00'\n"
        "entities:\n- project/orbit\n---\nbody"
    )
    res = client.post("/context/prime", json={"cwd": "/w/orbit"})
    assert _snap_files(res) == wraps
    assert "projects/active-projects.md" not in _core_files(res)


def test_core_project_index_past_the_core_cap_is_not_a_recent_snapshot(
    scoped_memory_dir, tmp_path,
):
    # Only the first MAX_CORE_MEMORIES core rows leave Recent snapshots for
    # being core; an index past that cap is left out by its kind.
    from palinode.core.context_prime import MAX_CORE_MEMORIES

    wraps = _wrap_notes(tmp_path, "orbit")
    for i in range(MAX_CORE_MEMORIES):
        (tmp_path / "decisions" / f"rule-{i}.md").write_text(
            f"---\ntitle: Rule {i}\ntype: Decision\ncore: true\n"
            f"last_updated: '2026-12-1{i}T00:00:00+00:00'\n---\nbody"
        )
    (tmp_path / "projects" / "active-projects.md").write_text(
        "---\ntitle: Active projects\ntype: ProjectSnapshot\nrecord_kind: project-index\n"
        "core: true\nlast_updated: '2026-11-29T00:00:00+00:00'\n"
        "entities:\n- project/orbit\n---\nbody"
    )
    res = client.post("/context/prime", json={"cwd": "/w/orbit"})
    assert "projects/active-projects.md" not in _core_files(res)
    assert _snap_files(res) == wraps


@pytest.mark.parametrize(
    "markers",
    [
        # What the PostCompact hook writes.
        "source: claude-code-compaction\nsession_id: abc12345\n"
        "compaction_trigger: auto\ncompacted_at: '2026-11-29T00:00:00Z'\n",
        # A re-save that replaced the source still carries the hook's stamps.
        "source: api\ncompacted_at: '2026-11-29T00:00:00Z'\n",
        "source: api\ncompaction_trigger: manual\n",
    ],
    ids=["hook", "compacted_at", "compaction_trigger"],
)
def test_compaction_checkpoint_is_not_a_recent_snapshot(scoped_memory_dir, tmp_path, markers):
    # A checkpoint tagged with the session's project and newer than every
    # wrap note takes no slot; the dated wrap notes keep all of them.
    wraps = _wrap_notes(tmp_path, "orbit")
    (tmp_path / "projects" / "orbit-checkpoint.md").write_text(
        "---\ntitle: Compaction checkpoint\ntype: ProjectSnapshot\nepistemic: inference\n"
        f"{markers}last_updated: '2026-11-29T00:00:00+00:00'\n"
        "entities:\n- project/orbit\n---\nbody"
    )
    res = client.post("/context/prime", json={"cwd": "/w/orbit"})
    assert _snap_files(res) == wraps


def test_a_dated_wrap_note_beside_a_checkpoint_is_a_recent_snapshot(scoped_memory_dir, tmp_path):
    os.makedirs(os.path.join(tmp_path, "projects"))
    (tmp_path / "projects" / "compaction-checkpoint-abc12345.md").write_text(
        "---\ntitle: Compaction checkpoint\ntype: ProjectSnapshot\n"
        "source: claude-code-compaction\ncompaction_trigger: auto\n"
        "compacted_at: '2026-11-29T00:00:00Z'\nlast_updated: '2026-11-29T00:00:00+00:00'\n"
        "entities:\n- project/orbit\n---\nbody"
    )
    (tmp_path / "projects" / "session-end-2026-11-28-orbit.md").write_text(
        "---\ntitle: Wrap\ntype: ProjectSnapshot\nsource: claude-code\n"
        "last_updated: '2026-11-28T00:00:00+00:00'\n"
        "entities:\n- project/orbit\n---\nbody"
    )
    res = client.post("/context/prime", json={"cwd": "/w/orbit"})
    assert _snap_files(res) == {"projects/session-end-2026-11-28-orbit.md"}
