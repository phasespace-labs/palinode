"""The derived active-projects index.

What is pinned here:

* **Acceptance 1.** With project records and activity present, the
  session-start digest's Projects section lists exactly the active projects,
  with no hand edit: a record ``project init`` wrote (no status) counts, a
  paused or retired record does not, and writes under an alias count as the
  canonical project's.
* **Acceptance 2.** An active project with no write in 60 days is proposed as
  paused by the core review, and it is not dropped: it stays in the digest's
  Projects section, saying it has had no writes.
* **One definition.** The digest and the review both call
  ``active_projects.derive``.
* **Override.** A current hand-written index (``record_kind: project-index``)
  wins in the digest; the review offers the derived list as a diff and proposes
  retiring a project the index lists whose record is retired. Neither the index
  nor any record is written.
* **Bounds and surfaces.** The section stays inside the injection budget, and
  REST, MCP and the CLI render it.

Real files and real SQLite under ``tmp_path``; no model is contacted.
"""
from __future__ import annotations

import asyncio
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import frontmatter
import httpx
import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from palinode import mcp
from palinode.api import server
from palinode.cli import main as cli_main
from palinode.cli._api import api_client
from palinode.core import active_projects, core_review, embedder, store
from palinode.core.config import config
from palinode.core.context_prime import build_context_digest, format_context_digest

INDEX_BODY = """# Active projects (plus paused and retired)

- orbit — record `projects/orbit.md`, state in `projects/orbit-status.md`
- [[alpha]] — see project/orbit for the shared parts

## Paused

- other-project — `projects/other-project.md`
"""


def _iso(days_ago: float) -> str:
    return (datetime.now(UTC) - timedelta(days=days_ago)).isoformat()


def _write(root: Path, rel: str, body: str = "Body.", **meta) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(frontmatter.dumps(frontmatter.Post(body, **meta)) + "\n")
    return path


def _record(root: Path, slug: str, **meta) -> Path:
    """A project record as ``project init`` writes it; ``meta`` adds or overrides."""
    fields = {
        "id": f"projects-{slug}",
        "category": "projects",
        "type": "ProjectSnapshot",
        "entities": [f"project/{slug}"],
        "record_kind": "project-record",
        "update_policy": "replace",
        "created_at": _iso(400),
        "last_updated": _iso(400),
    }
    fields.update(meta)
    return _write(root, f"projects/{slug}.md", body=f"# {slug} — project record\n", **fields)


def _note(root: Path, rel: str, project: str, days_ago: float, **meta) -> Path:
    meta.setdefault("type", "Decision")
    return _write(root, rel, entities=[f"project/{project}"],
                  created_at=_iso(days_ago), last_updated=_iso(days_ago), **meta)


def _index(root: Path, body: str = INDEX_BODY, **meta) -> Path:
    fields = {
        "type": "ProjectSnapshot",
        "record_kind": "project-index",
        "update_policy": "replace",
        "core": True,
        "title": "Active projects",
        "description": "What is active, and where each project's state lives",
        "last_updated": _iso(3),
        "expires_at": _iso(-60),
    }
    fields.update(meta)
    return _write(root, "projects/active-projects.md", body=body, **fields)


def _memory_bytes(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in sorted(root.rglob("*.md"))
        if ".git" not in p.parts and "logs" not in p.parts
    }


def _files(digest: dict) -> list[str]:
    return [row["file"] for row in digest["active_projects"]]


@pytest.fixture()
def mem(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "memory_dir", str(tmp_path))
    monkeypatch.setattr(config, "db_path", str(tmp_path / ".palinode.db"))
    monkeypatch.setattr(config.search, "retrieval_mode", "lexical")
    monkeypatch.setattr(config.git, "auto_commit", False)
    monkeypatch.setattr(config.git, "auto_push", False)
    monkeypatch.setattr(config.context, "project_activity_days", 60)
    monkeypatch.delenv("PALINODE_PROJECT", raising=False)
    # Fixtures write memory files before the index exists, as a fresh store would.
    monkeypatch.setenv("PALINODE_ALLOW_FRESH_DB", "1")
    monkeypatch.setattr(embedder, "embed", Mock(side_effect=AssertionError("a model was contacted")))
    return tmp_path


@pytest.fixture()
def store_with_projects(mem):
    """orbit and alpha active, other-project paused, beta superseded, stray recordless."""
    _record(mem, "orbit")  # no status: a record as `project init` writes it
    _record(mem, "alpha", status="active")
    _record(mem, "other-project", status="paused")
    _record(mem, "beta", status="superseded", superseded_by="projects/alpha.md")
    _note(mem, "decisions/orbit-a.md", "orbit", 2)
    _note(mem, "daily/2026-12-01.md", "orbit", 5, type="Insight")
    _note(mem, "archive/2026/orbit-old.md", "orbit", 30)
    _note(mem, "decisions/orbit-ancient.md", "orbit", 200)
    # Writes under an alias count as the canonical project's.
    (mem / "entity-aliases.yaml").write_text(
        "aliases:\n  project/alpha:\n    - project/alpha-lab\n")
    _note(mem, "decisions/alpha-a.md", "alpha-lab", 10)
    _note(mem, "decisions/other.md", "other-project", 1)
    _note(mem, "decisions/beta.md", "beta", 1)
    _note(mem, "decisions/stray.md", "stray", 1)
    # Consolidation rewrites a status layer nightly; that is not activity.
    _write(mem, "projects/alpha-status.md", layer="status", type="ProjectSnapshot",
           entities=["project/alpha"], last_updated=_iso(0))
    return mem


# ── acceptance ──────────────────────────────────────────────────────────────


def test_the_projects_section_lists_what_is_active_without_hand_edits(store_with_projects):
    digest = build_context_digest()

    assert digest["active_projects_source"] == "derived"
    # Active only, most recently written first. Paused, retired and recordless
    # projects are absent.
    assert _files(digest) == ["projects/orbit.md", "projects/alpha.md"]
    orbit, alpha = digest["active_projects"]
    # daily/ and archive/ writes count; the 200-day-old one is outside the window.
    assert orbit["summary"].startswith("orbit — 3 writes in 60 days, last ")
    # The alias's write is alpha's; the status layer's rewrite is not a write.
    assert alpha["summary"] == (
        f"alpha — 1 write in 60 days, last {_iso(10)[:10]}"
    )
    text = format_context_digest(digest)
    assert "### Projects\n- [projects/orbit.md] orbit — 3 writes" in text
    assert "- [projects/alpha.md] alpha — 1 write" in text
    for absent in ("other-project", "beta", "stray"):
        assert f"projects/{absent}.md" not in text


def test_a_project_quiet_for_60_days_is_proposed_paused_and_not_dropped(mem):
    record = _record(mem, "orbit", status="active")
    _note(mem, "decisions/orbit-old.md", "orbit", 90)
    _record(mem, "alpha")
    _note(mem, "decisions/alpha-new.md", "alpha", 1)
    before = _memory_bytes(mem)

    assert core_review.main([]) == 0

    review = core_review.run_core_review()
    proposals = review["project_proposals"]
    assert [(p["op"], p["project"], p["file"]) for p in proposals] == [
        (active_projects.PAUSE, "orbit", "projects/orbit.md"),
    ]
    assert proposals[0]["status"] == "paused"
    assert f"last write {_iso(90)[:10]}" in proposals[0]["reason"]
    # The report says so, and the next session start points at it.
    report = (mem / core_review.report_path(datetime.now(UTC).date().isoformat())).read_text()
    assert "## PROPOSE_PAUSE (1)" in report and "`projects/orbit.md` (orbit)" in report
    digest = build_context_digest()
    assert "1 project status change proposed (1 pause)" in digest["core_review"]["summary"]
    # Not dropped: still listed as active, saying it has gone quiet.
    assert "projects/orbit.md" in _files(digest)
    orbit = next(r for r in digest["active_projects"] if r["file"] == "projects/orbit.md")
    assert orbit["summary"] == f"orbit — no writes in 60 days, last {_iso(90)[:10]}"
    # Proposals only: no record changed.
    assert _memory_bytes(mem) == before
    assert record.read_bytes() == before["projects/orbit.md"]


# ── the definition ──────────────────────────────────────────────────────────


def test_the_digest_and_the_review_share_one_definition(store_with_projects):
    digest = build_context_digest()
    review = core_review.run_core_review()

    assert [p["record"] for p in review["projects"]["active"]] == _files(digest)
    assert [p["project"] for p in review["projects"]["active"]] == ["orbit", "alpha"]


def test_a_record_with_no_write_on_record_is_active_and_proposed_paused(mem):
    _record(mem, "orbit")

    digest = build_context_digest()
    proposals = core_review.run_core_review()["project_proposals"]

    assert digest["active_projects"][0]["summary"] == "orbit — no writes in 60 days, last none recorded"
    assert proposals[0]["op"] == active_projects.PAUSE
    assert "no write recorded" in proposals[0]["reason"]


def test_the_records_last_activity_pointer_counts_as_a_write(mem):
    _record(mem, "orbit", last_activity=_iso(4))

    assert core_review.run_core_review()["project_proposals"] == []


def test_the_window_is_config_driven(store_with_projects, monkeypatch):
    monkeypatch.setattr(config.context, "project_activity_days", 7)

    digest = build_context_digest()

    rows = {r["file"]: r["summary"] for r in digest["active_projects"]}
    assert rows["projects/orbit.md"].startswith("orbit — 2 writes in 7 days")
    assert rows["projects/alpha.md"].startswith("alpha — no writes in 7 days")
    proposals = core_review.run_core_review()["project_proposals"]
    assert [p["project"] for p in proposals] == ["alpha"]


def test_a_window_below_one_day_falls_back_to_the_default(mem, monkeypatch, caplog):
    monkeypatch.setattr(config.context, "project_activity_days", 0)

    assert active_projects.activity_days() == 60
    assert "project_activity_days" in caplog.text


def test_a_private_record_is_not_named_to_a_session_that_cannot_see_it(mem):
    _record(mem, "orbit")
    _record(mem, "alpha", visibility="private", scope="project/alpha")

    assert _files(build_context_digest()) == ["projects/orbit.md"]


def test_project_isolation_does_not_hide_other_projects(store_with_projects):
    digest = build_context_digest(project="orbit")

    # The list of what is active is global, like core memories.
    assert _files(digest) == ["projects/orbit.md", "projects/alpha.md"]


def test_a_store_with_no_records_has_no_projects_section(mem):
    _note(mem, "decisions/stray.md", "stray", 1)

    digest = build_context_digest()

    assert digest["active_projects"] == [] and digest["active_projects_source"] is None
    assert "### Projects" not in format_context_digest(digest)


def test_a_record_from_project_init_is_active_without_a_hand_edit(mem):
    subprocess.run(["git", "init", "-q", str(mem)], check=True)
    store.init_db()
    from palinode.core.project_record import init_project

    with patch("palinode.core.store.scan_memory_content", return_value=(True, "OK")):
        init_project("orbit", source="claude-code")

    assert _files(build_context_digest()) == ["projects/orbit.md"]


# ── the hand-written index ──────────────────────────────────────────────────


def test_a_hand_index_wins_in_the_digest_and_is_offered_a_diff(store_with_projects):
    index = _index(store_with_projects)
    before = _memory_bytes(store_with_projects)

    digest = build_context_digest()

    assert digest["active_projects_source"] == "index"
    assert digest["active_projects"] == [{
        "file": "projects/active-projects.md",
        "summary": "Active projects — What is active, and where each project's state lives",
    }]
    review = core_review.run_core_review()
    projects = review["projects"]
    assert projects["hand_index"] == "projects/active-projects.md"
    # The first reference on a line is the project; later ones are pointers.
    # The Paused section does not count, though its heading's words appear in
    # the title.
    assert projects["hand_index_active"] == ["orbit", "alpha"]
    assert projects["index_diff"] == {"only_derived": [], "only_index": [], "mismatch": []}
    assert "The derived active list matches it." in core_review.render_report(review)
    assert _memory_bytes(store_with_projects) == before
    assert index.read_bytes() == before["projects/active-projects.md"]


def test_a_retired_record_still_listed_active_is_proposed_retired(store_with_projects):
    _index(store_with_projects, body="## Active\n\n- `projects/orbit.md`\n- project/beta\n")

    review = core_review.run_core_review()

    retire = [p for p in review["project_proposals"] if p["op"] == active_projects.RETIRE]
    assert [(p["project"], p["file"], p["index"]) for p in retire] == [
        ("beta", "projects/beta.md", "projects/active-projects.md"),
    ]
    assert "status:superseded" in retire[0]["reason"]
    assert review["projects"]["index_diff"] == {
        "only_derived": ["alpha"],
        "only_index": [],
        "mismatch": [{"project": "beta", "index": "active", "record": "superseded"}],
    }
    report = core_review.render_report(review)
    assert "## PROPOSE_RETIRE (1)" in report
    assert "```diff\n+ alpha  (active by its record, not in the index)\n" \
           "~ beta  (index: active, record: superseded)\n```" in report


def test_an_expired_hand_index_gives_way_to_the_derived_list(store_with_projects):
    _index(store_with_projects, expires_at=_iso(1))

    digest = build_context_digest()

    assert digest["active_projects_source"] == "derived"
    assert _files(digest) == ["projects/orbit.md", "projects/alpha.md"]


@pytest.mark.parametrize(("body", "listed"), [
    # No heading: every reference outside an other-status section counts.
    ("- `projects/orbit.md`\n\n## Retired\n\n- `projects/beta.md`\n", ["orbit"]),
    # A sub-heading inside the Active section stays in it.
    ("## Active\n\n### Work\n\n- project/orbit\n\n## Notes\n\n- project/beta\n", ["orbit"]),
    # A status-layer pointer counts as its project; an unknown bare wikilink does not.
    ("## Active\n\n- `projects/alpha-status.md`\n- [[nobody]]\n", ["alpha"]),
    # "Inactive" is not "active".
    ("## Inactive\n\n- project/orbit\n", []),
])
def test_how_a_hand_index_body_is_read(mem, body, listed):
    _record(mem, "orbit")
    _record(mem, "alpha")
    _record(mem, "beta")
    _index(mem, body=body)

    derived = active_projects.derive(active_projects.scan_store(str(mem)), now=datetime.now(UTC))

    assert derived.hand_active == listed


# ── a hand-kept index's shape: bold labels, bare names, search pointers ─────

#: The shape a hand-kept index often has: bold-name bullets
#: that point with ``search "<slug>"``, bold paragraphs as section headings,
#: and bare names under them.
LIVE_SHAPE_BODY = """# Active projects

- **Orbit**: the main service → `projects/orbit`
- **alpha-lab**: the web client → search "alpha-lab"
- **beta**: the data importer → search "beta"

**Paused:**
- Gamma
- delta (back in the spring)
- epsilon-lab (unsure)

**Retired:**
- Old Thing (deactivated)
- zeta
"""


@pytest.fixture()
def live_shape(mem):
    """Records behind LIVE_SHAPE_BODY: gamma and zeta are active by their records."""
    for slug in ("orbit", "alpha-lab", "beta", "gamma", "zeta", "kappa"):
        _record(mem, slug)
        _note(mem, f"decisions/{slug}.md", slug, 3)
    _record(mem, "delta", status="paused")
    # epsilon-lab and "Old Thing" have no record.
    _index(mem, body=LIVE_SHAPE_BODY)
    return mem


def test_search_pointers_and_bold_names_are_read_as_the_active_list(live_shape):
    derived = active_projects.derive(active_projects.scan_store(str(live_shape)),
                                     now=datetime.now(UTC))

    # 1. `search "<slug>"` lines and bold leading names are read, so the three
    # active-list projects are not reported as missing from the index.
    assert derived.hand_active == ["orbit", "alpha-lab", "beta"]
    # 2. Bold paragraphs start sections, and the bare names under them match
    # records case-insensitively. Names with no record are left alone.
    assert derived.hand_listed == {
        "orbit": "active", "alpha-lab": "active", "beta": "active",
        "gamma": "paused", "delta": "paused", "zeta": "retired",
    }


def test_a_status_the_record_does_not_have_is_a_mismatch_not_a_missing_project(live_shape):
    review = core_review.run_core_review()

    # 3. gamma and zeta are listed as paused / retired while their records are
    # active: a mismatch each. kappa is the one active project the index
    # does not list. delta agrees (paused both sides); epsilon-lab and
    # "Old Thing" match no record and say nothing.
    assert review["projects"]["index_diff"] == {
        "only_derived": ["kappa"],
        "only_index": [],
        "mismatch": [
            {"project": "gamma", "index": "paused", "record": "active"},
            {"project": "zeta", "index": "retired", "record": "active"},
        ],
    }
    report = core_review.render_report(review)
    assert (
        "```diff\n"
        "+ kappa  (active by its record, not in the index)\n"
        "~ gamma  (index: paused, record: active)\n"
        "~ zeta  (index: retired, record: active)\n"
        "```"
    ) in report
    # The retire proposal is unchanged: index active, record retired. None here.
    assert [p for p in review["project_proposals"] if p["op"] == active_projects.RETIRE] == []


def test_the_cli_review_prints_the_index_diff(live_shape, monkeypatch):
    store.init_db()
    server._rate_counters.clear()
    with TestClient(server.app, raise_server_exceptions=False) as test_client:
        monkeypatch.setattr(api_client, "client", _cli_http_client(test_client))
        result = CliRunner().invoke(cli_main, ["review", "--core", "--format", "text"])
    assert result.exit_code == 0, result.output
    assert "~ gamma  (index: paused, record: active)" in result.output
    assert "+ kappa  (active by its record, not in the index)" in result.output


@pytest.mark.parametrize(("line", "expected"), [
    ("- **Orbit**: the main service → `projects/orbit`", "orbit"),
    ("- Gamma", "gamma"),
    ("- delta (back in the spring)", "delta"),
    ("- alpha lab — the web client", "alpha-lab"),
    ("* **beta** — see search \"beta\"", "beta"),
    # A name with no record is left alone, and the line's pointer counts.
    ("- Web client → search \"alpha-lab\"", "alpha-lab"),
    ("- Old Thing (deactivated)", None),
    ("- epsilon-lab (unsure)", None),
    # A quoted or backticked slug counts only when it names a record.
    ("- the client, see `alpha-lab`", "alpha-lab"),
    ("- nothing to see, `core`", None),
    # A `search` pointer counts even without a record: the diff names it.
    ("- something → search \"omega\"", "omega"),
])
def test_how_one_index_line_is_read(line, expected):
    known = {"orbit", "gamma", "delta", "alpha-lab", "beta"}

    assert active_projects._line_project(line, known, {}) == expected


def test_a_search_pointer_with_no_record_is_listed_as_only_in_the_index(mem):
    _record(mem, "orbit")
    _index(mem, body='# Active\n\n- **Orbit**\n- **Omega**: → search "omega"\n')

    derived = active_projects.derive(active_projects.scan_store(str(mem)), now=datetime.now(UTC))

    assert derived.index_diff() == {"only_derived": [], "only_index": ["omega"], "mismatch": []}
    assert active_projects.diff_lines(derived.index_diff()) == [
        "- omega  (in the index's active list, no project record)",
    ]


# ── bounds ──────────────────────────────────────────────────────────────────


def test_the_section_is_bounded_and_inside_the_budget(mem, monkeypatch):
    for n in range(25):
        _record(mem, f"orbit{n:02d}")
        _note(mem, f"decisions/orbit{n:02d}.md", f"orbit{n:02d}", n + 1)
    monkeypatch.setattr(config.context, "injection_max_chars", 6000)
    monkeypatch.setattr(config.context, "injection_max_tokens", 1500)

    digest = build_context_digest()

    from palinode.core.context_prime import MAX_ACTIVE_PROJECTS

    assert len(digest["active_projects"]) == MAX_ACTIVE_PROJECTS
    # Most recent first: the 15 newest.
    assert _files(digest)[0] == "projects/orbit00.md"
    assert len(format_context_digest(digest)) <= 6000

    monkeypatch.setattr(config.context, "injection_max_chars", 600)
    tight = build_context_digest()
    assert len(format_context_digest(tight)) <= 600
    assert tight["_budget"]["omitted"] + tight["_budget"]["demoted"] > 0


# ── surfaces ────────────────────────────────────────────────────────────────


@pytest.fixture()
def app(store_with_projects):
    store.init_db()
    server._rate_counters.clear()
    with TestClient(server.app, raise_server_exceptions=False) as test_client:
        yield test_client
    server._rate_counters.clear()


def _cli_http_client(test_client: TestClient) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        reply = test_client.request(
            request.method, request.url.raw_path.decode("ascii"),
            content=request.content, headers=dict(request.headers),
        )
        return httpx.Response(status_code=reply.status_code, headers=reply.headers.multi_items(),
                              content=reply.content, request=request)

    return httpx.Client(transport=httpx.MockTransport(handler), base_url="http://testserver")


def _prime_via_api(app, monkeypatch) -> str:
    response = app.post("/context/prime", json={})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["active_projects_source"] == "derived"
    # The pointers are supplied refs, so the delivery receipt names them.
    assert "projects/orbit" in {r["ref"] for r in body["receipt"]["supplied"]}
    return format_context_digest(body)


def _prime_via_mcp(app, monkeypatch) -> str:
    monkeypatch.setattr(mcp, "_http_transport", httpx.ASGITransport(app=app.app))
    monkeypatch.setattr(mcp, "_http_client", None)
    monkeypatch.setattr(mcp, "_http_client_loop", None)

    async def call():
        try:
            return await mcp._dispatch_tool("palinode_session_init", {"project": "orbit"})
        finally:
            await mcp._close_http()

    return asyncio.run(call())[0].text


def _prime_via_cli(app, monkeypatch) -> str:
    monkeypatch.setattr(api_client, "client", _cli_http_client(app))
    result = CliRunner().invoke(cli_main, ["prime", "--format", "text"])
    assert result.exit_code == 0, result.output
    return result.output


PRIME_SURFACES = {"api": _prime_via_api, "mcp": _prime_via_mcp, "cli": _prime_via_cli}


@pytest.mark.parametrize("surface", PRIME_SURFACES)
def test_every_digest_surface_renders_the_projects_section(surface, app, monkeypatch):
    text = PRIME_SURFACES[surface](app, monkeypatch)

    assert "### Projects" in text
    assert "- [projects/orbit.md] orbit — 3 writes in 60 days" in text
    assert "- [projects/alpha.md] alpha — 1 write in 60 days" in text


def test_the_cli_review_renders_project_proposals(mem, monkeypatch):
    _record(mem, "orbit")
    store.init_db()
    server._rate_counters.clear()
    with TestClient(server.app, raise_server_exceptions=False) as test_client:
        monkeypatch.setattr(api_client, "client", _cli_http_client(test_client))
        result = CliRunner().invoke(cli_main, ["review", "--core", "--format", "text"])
    assert result.exit_code == 0, result.output
    out = " ".join(result.output.split())
    assert "Project status (1)" in out and "PROPOSE_PAUSE projects/orbit.md (orbit)" in out


def test_the_proposed_pause_can_be_saved_and_ends_the_proposal(mem):
    """The review says "set `status: paused` on the record": every save surface
    shares the save path that must accept it. Saved through REST, the record
    leaves the active list, is not proposed again, and its notes stay
    searchable (paused is not a retired status)."""
    _record(mem, "orbit", status="active")
    _note(mem, "decisions/orbit-old.md", "orbit", 90, title="orbit quietnote decision")
    _record(mem, "alpha")
    _note(mem, "decisions/alpha-new.md", "alpha", 1)
    assert [p["project"] for p in core_review.run_core_review()["project_proposals"]] == ["orbit"]

    store.init_db()
    server._rate_counters.clear()
    vector = [0.0] * config.embeddings.primary.dimensions
    with patch("palinode.core.store.scan_memory_content", return_value=(True, "OK")), \
            patch("palinode.core.embedder.embed", return_value=vector), \
            TestClient(server.app, raise_server_exceptions=False) as client:
        res = client.post("/save", json={
            "path": "projects/orbit.md",
            "type": "ProjectSnapshot",
            "update_policy": "replace",
            "title": "orbit — project record",
            "content": "# orbit — project record\n\nPaused.\n",
            "metadata": {"status": "paused", "record_kind": "project-record"},
        })
    assert res.status_code == 200, res.text
    meta = frontmatter.load(mem / "projects/orbit.md").metadata
    assert meta["status"] == "paused" and meta["record_kind"] == "project-record"

    assert core_review.run_core_review()["project_proposals"] == []
    assert "projects/orbit.md" not in _files(build_context_digest())
    assert "projects/alpha.md" in _files(build_context_digest())
    from palinode.core.lifecycle import RETIRED_STATUSES
    assert "paused" not in RETIRED_STATUSES
