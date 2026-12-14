"""Automatic captures are recorded under the repository's project, or none.

The SessionEnd floor and the PostCompact checkpoint used to send only their
``cwd``. A server on another machine cannot run git on that path, so it fell
back to the directory's basename: every worktree, workspace and sandbox copy
minted its own ``project/`` slug. The hooks now send repository identity the
way the session-start and per-prompt hooks do (the main worktree's root), and
a directory with no git identity and no pinned project is recorded under no
project. Reads are unchanged: an unresolved read keeps its basename scope.

The shipped scripts run against a real uvicorn serving the real app over a
real store (SQLite and git under ``tmp_path``), with real ``git``, ``curl`` and
``jq``. ``server`` is ``local`` (the server can run git on the client's paths)
or ``remote`` (it cannot, as when it runs on another machine: git is made
unavailable to the server's resolver).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from palinode.core import context_prime
from palinode.core.capture_policy import evaluate_capture_policy
from palinode.core.config import config
from palinode.hooks import packaged_scripts
from palinode.hooks import script as _hook_script
from tests import test_resolve_bundle as scenarios
from tests import test_resolve_hook_live as live

SESSION_END = "palinode-session-end.sh"
POST_COMPACT = "palinode-post-compact.sh"
SESSION_START = "palinode-session-start.sh"

mem = scenarios.mem
live_api = live.live_api

pytestmark = pytest.mark.skipif(
    not (shutil.which("curl") and shutil.which("jq") and shutil.which("git")),
    reason="the hooks need curl, jq and git on PATH",
)

GIT_ID = ["-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid"]


def _git(*args: str | Path) -> None:
    subprocess.run(["git", *GIT_ID, *map(str, args)], check=True, capture_output=True)


@pytest.fixture()
def context_defaults(monkeypatch):
    """Auto-detection on, no mappings, no pin in the server's environment."""
    monkeypatch.delenv("PALINODE_PROJECT", raising=False)
    monkeypatch.setattr(config.context, "enabled", True)
    monkeypatch.setattr(config.context, "auto_detect", True)
    monkeypatch.setattr(config.context, "project_map", {})


def _git_unavailable_to_the_server(monkeypatch) -> None:
    # A server on another machine cannot run git on the client's paths.
    monkeypatch.setattr(context_prime, "_git", lambda cwd, *args: None)


@pytest.fixture(params=["local", "remote"])
def server(request, monkeypatch, context_defaults):
    if request.param == "remote":
        _git_unavailable_to_the_server(monkeypatch)
    return request.param


@pytest.fixture()
def remote_server(monkeypatch, context_defaults):
    """Only the ``remote`` server, for a client directory with no git identity.

    There, ``local`` and ``remote`` take the same path: the hooks report that
    git finds no repository, and the server never asks git itself. ``remote``
    is the stronger case: it also fails if the hook stops reporting that,
    where a local server would find out for itself.
    """
    _git_unavailable_to_the_server(monkeypatch)
    return "remote"


@pytest.fixture()
def client(tmp_path_factory):
    """The hook's own files (script, transcript, HOME), outside the store."""
    return tmp_path_factory.mktemp("client")


@pytest.fixture()
def work(tmp_path_factory):
    """Client directories, outside the store (which is itself a git repository)."""
    return tmp_path_factory.mktemp("clientdirs")


@pytest.fixture()
def repository(work):
    """A repository with an origin, a linked worktree, and a clone beside it."""
    upstream = work / "upstream" / "neutral-repo.git"
    upstream.parent.mkdir()
    _git("init", "-q", "--bare", upstream)
    main = work / "neutral-repo"
    _git("clone", "-q", upstream, main)
    (main / "README").write_text("fixture\n")
    _git("-C", main, "add", "README")
    _git("-C", main, "commit", "-qm", "init")
    worktree = work / "agent-task-7f3a"
    _git("-C", main, "worktree", "add", "-qb", "task", worktree)
    beside = work / "neutral-repo-rc-0412"
    _git("clone", "-q", upstream, beside)
    return {"main": main, "worktree": worktree, "beside": beside}


def _transcript(directory: Path) -> Path:
    path = directory / "session.jsonl"
    path.write_text("\n".join(json.dumps({"type": "user", "message": {"content": text}})
                              for text in ["Fix the parser", "And the tests", "Done"]))
    return path


def _hook_env(tmp_path: Path, api: str, **extra: str) -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(tmp_path / "client-home"),
        "PALINODE_API_URL": api,
        "PALINODE_HOOK_TIMEOUT": live._GENEROUS_CURL_TIMEOUT_S,
        "PALINODE_HOOK_START_TIMEOUT": live._GENEROUS_CURL_TIMEOUT_S,
        **extra,
    }
    (tmp_path / "client-home").mkdir(exist_ok=True)
    return env


def _run(script_text: str, payload: dict, env: dict[str, str], tmp_path: Path) -> str:
    hook = tmp_path / f"hook-{abs(hash(script_text)) % 10_000}.sh"
    hook.write_text(script_text)
    proc = subprocess.run(["/bin/bash", str(hook)], input=json.dumps(payload),
                          capture_output=True, text=True, env=env, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def _session_end(cwd: Path, api: str, tmp_path: Path, script: str | None = None, **env) -> None:
    _run(script or _hook_script(SESSION_END), {
        "session_id": "fixture-session", "cwd": str(cwd), "reason": "other",
        "transcript_path": str(_transcript(tmp_path)),
    }, _hook_env(tmp_path, api, **env), tmp_path)


def _post_compact(cwd: Path, api: str, tmp_path: Path, **env) -> None:
    _run(_hook_script(POST_COMPACT), {
        "session_id": "0f4c2a24-fixture", "cwd": str(cwd), "trigger": "auto",
        "transcript_path": str(tmp_path / "session.jsonl"),
        "compact_summary": "Fixed the parser; tests pass.",
    }, _hook_env(tmp_path, api, **env), tmp_path)


def _frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    return yaml.safe_load(text.split("---", 2)[1]) if text.startswith("---") else {}


def _captured(store: Path) -> dict[str, set[str]]:
    """The project refs each kind of captured record carries."""
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    daily = store / "daily" / f"{today}.md"
    labels = set(re.findall(r"^\*\*Project:\*\* (project/\S+)$",
                            daily.read_text(encoding="utf-8"), re.M)) if daily.exists() else set()
    found = {"daily": labels, "session-end": set(), "checkpoint": set()}
    for path in store.rglob("*.md"):
        if ".git" in path.parts or path.parent.name == "daily":
            continue
        kind = ("checkpoint" if "compaction-checkpoint" in path.name
                else "session-end" if path.name.startswith("session-end-") else None)
        if kind:
            found[kind] |= {e for e in _frontmatter(path).get("entities") or []
                            if e.startswith("project/")}
            found[kind].add("<file>")
    return found


def _project_files(store: Path) -> set[str]:
    """Every ``project/`` ref anywhere in the store's records."""
    refs: set[str] = set()
    for path in store.rglob("*.md"):
        if ".git" not in path.parts:
            refs |= {e for e in _frontmatter(path).get("entities") or [] if e.startswith("project/")}
    return refs


# -- a git worktree ------------------------------------------------------------------


def test_a_session_end_in_a_worktree_is_recorded_as_the_repository(
    mem, live_api, server, repository, client,
):
    _session_end(repository["worktree"], live_api, client)
    captured = _captured(mem)
    assert captured["daily"] == {"project/neutral-repo"}
    assert captured["session-end"] == {"project/neutral-repo", "<file>"}
    assert "project/agent-task-7f3a" not in _project_files(mem)


def test_a_checkpoint_in_a_worktree_is_recorded_as_the_repository(
    mem, live_api, server, repository, client,
):
    _post_compact(repository["worktree"], live_api, client)
    assert _captured(mem)["checkpoint"] == {"project/neutral-repo", "<file>"}


def test_the_session_end_keeps_the_directory_the_session_ran_in(
    mem, live_api, context_defaults, repository, client,
):
    """The repository root names the project; the record keeps the real cwd."""
    _session_end(repository["worktree"], live_api, client)
    (note,) = [p for p in mem.rglob("session-end-*.md") if ".git" not in p.parts]
    assert _frontmatter(note)["cwd"] == str(repository["worktree"])


def test_an_excluded_worktree_is_not_captured_though_its_repository_is_allowed(
    mem, live_api, context_defaults, repository, client,
):
    """Sending the repository root must not step around a path exclusion."""
    from palinode.core.capture_policy import update_capture_policy

    update_capture_policy(excluded_paths=[str(repository["worktree"].resolve())])
    _session_end(repository["worktree"], live_api, client)
    _post_compact(repository["worktree"], live_api, client)
    assert _captured(mem) == {"daily": set(), "session-end": set(), "checkpoint": set()}


# -- a checkout beside the repository --------------------------------------------------


def test_a_clone_beside_the_repository_resolves_by_its_origin(
    mem, live_api, context_defaults, repository, client,
):
    """A second clone, named differently, is the repository its origin names.

    The server reads the origin from the clone, so this holds where the server
    can see the client's paths; the hooks send no origin of their own.
    """
    _session_end(repository["beside"], live_api, client)
    _post_compact(repository["beside"], live_api, client)
    captured = _captured(mem)
    assert captured["session-end"] == {"project/neutral-repo", "<file>"}
    assert captured["checkpoint"] == {"project/neutral-repo", "<file>"}
    assert "project/neutral-repo-rc-0412" not in _project_files(mem)


# -- no git identity -------------------------------------------------------------------


def test_a_directory_with_no_git_identity_records_no_project(mem, live_api, remote_server, work, client):
    sandbox = work / "sandbox-copy-3"
    sandbox.mkdir()
    _session_end(sandbox, live_api, client)
    _post_compact(sandbox, live_api, client)
    captured = _captured(mem)
    # Both records are saved, unscoped: nothing is dropped, nothing is minted.
    assert captured == {"daily": set(), "session-end": {"<file>"}, "checkpoint": {"<file>"}}
    assert _project_files(mem) == set()
    assert not (mem / "projects" / "sandbox-copy-3-status.md").exists()


def test_a_pinned_project_still_names_a_directory_with_no_git_identity(
    mem, live_api, remote_server, work, client,
):
    sandbox = work / "sandbox-copy-4"
    sandbox.mkdir()
    _session_end(sandbox, live_api, client, PALINODE_PROJECT="pinned-fixture")
    _post_compact(sandbox, live_api, client, PALINODE_PROJECT="project/pinned-fixture")
    captured = _captured(mem)
    assert captured["session-end"] == {"project/pinned-fixture", "<file>"}
    assert captured["checkpoint"] == {"project/pinned-fixture", "<file>"}
    assert _project_files(mem) == {"project/pinned-fixture"}


def test_a_project_map_entry_still_names_a_directory_with_no_git_identity(
    mem, live_api, remote_server, work, client, monkeypatch,
):
    sandbox = work / "sandbox-copy-5"
    sandbox.mkdir()
    monkeypatch.setattr(config.context, "project_map", {"sandbox-copy-5": "mapped-fixture"})
    _session_end(sandbox, live_api, client)
    _post_compact(sandbox, live_api, client)
    assert _project_files(mem) == {"project/mapped-fixture"}


def test_an_older_hook_from_a_directory_with_no_git_identity(
    mem, live_api, context_defaults, work, client,
):
    """The 0.26.0 floor sends only its cwd, and "" when no project resolved.

    A server that can see the directory finds no repository there and records
    no project. The empty project the older hook then sends is read as none,
    so the capture is saved rather than refused.
    """
    old = subprocess.run(
        ["git", "show", f"v0.26.0:palinode/hooks/scripts/{SESSION_END}"],
        cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True,
    )
    if old.returncode != 0:
        pytest.skip("needs the v0.26.0 tag (a full clone)")
    sandbox = work / "sandbox-copy-6"
    sandbox.mkdir()
    _session_end(sandbox, live_api, client, script=old.stdout)
    assert _captured(mem)["session-end"] == {"<file>"}
    assert _project_files(mem) == set()


# -- reads are unchanged ---------------------------------------------------------------


def test_a_read_from_a_directory_with_no_git_identity_keeps_its_basename_scope(
    mem, live_api, remote_server, work, client,
):
    """Session start in a non-git directory still reads as that directory's project."""
    sandbox = work / "sandbox-copy-7"
    sandbox.mkdir()
    scenarios._write(mem, "decisions/own.md", "Own marker ownheronquill.",
                     type="Decision", title="Own", description="Own marker ownheronquill",
                     core=True, entities=["project/sandbox-copy-7"])
    scenarios._write(mem, "decisions/other.md", "Other marker otherfennelmarrow.",
                     type="Decision", title="Other", description="Other marker otherfennelmarrow",
                     core=True, entities=["project/another-fixture"])
    out = _run(_hook_script(SESSION_START), {
        "session_id": "s1", "cwd": str(sandbox), "source": "startup",
    }, _hook_env(client, live_api), client)
    context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
    assert "ownheronquill" in context
    assert "otherfennelmarrow" not in context

    recall = evaluate_capture_policy("recall", automatic=True, cwd=str(sandbox))
    assert recall.project == "sandbox-copy-7"
    resolution = context_prime.resolve_context(cwd=str(sandbox))
    assert (resolution.project, resolution.basis) == ("project/sandbox-copy-7", "cwd_basename")


def test_the_switch_is_on_the_capture_action_only(mem, context_defaults, work):
    sandbox = work / "sandbox-copy-8"
    sandbox.mkdir()
    for git_identity in (None, False):
        recall = evaluate_capture_policy("recall", automatic=True, cwd=str(sandbox),
                                         git_identity=git_identity)
        capture = evaluate_capture_policy("capture", automatic=True, cwd=str(sandbox),
                                          git_identity=git_identity)
        assert (recall.allowed, recall.project) == (True, "sandbox-copy-8")
        assert (capture.allowed, capture.project) == (True, None)


def test_a_project_exclusion_still_matches_the_directory_name(mem, context_defaults, work):
    """The basename is not recorded, but an exclusion naming it still applies."""
    from palinode.core.capture_policy import update_capture_policy

    sandbox = work / "sandbox-copy-9"
    sandbox.mkdir()
    update_capture_policy(excluded_projects=["sandbox-copy-9"])
    decision = evaluate_capture_policy("capture", automatic=True, cwd=str(sandbox),
                                       git_identity=False)
    assert (decision.allowed, decision.reason) == (False, "excluded_project")


def test_a_repository_root_sent_to_a_remote_server_keeps_its_name(
    mem, context_defaults, monkeypatch, work,
):
    """With git identity, the basename is how a remote server names the root."""
    monkeypatch.setattr(context_prime, "_git", lambda cwd, *args: None)
    root = work / "neutral-root"
    root.mkdir()
    resolution = context_prime.resolve_capture_context(cwd=str(root), git_identity=None)
    assert resolution.project == "project/neutral-root"
    assert context_prime.resolve_capture_context(cwd=str(root), git_identity=False).project is None


# -- a directory named like a placeholder ----------------------------------------------


@pytest.fixture()
def placeholder_repository(work):
    """A git checkout whose directory is named ``repo``, as review trees often are."""
    root = work / "review-tree" / "repo"
    root.mkdir(parents=True)
    _git("init", "-q", root)
    return root


def test_a_checkpoint_from_a_placeholder_named_repository_is_saved_untagged(
    mem, live_api, server, placeholder_repository, client,
):
    """Resolved to ``project/repo``, the checkpoint was refused by the save path and
    lost; it is now saved, under no project, as a session-end note already is."""
    _post_compact(placeholder_repository, live_api, client)
    captured = _captured(mem)
    assert "<file>" in captured["checkpoint"]
    assert captured["checkpoint"] == {"<file>"}
    assert "project/repo" not in _project_files(mem)


def test_the_capture_action_never_returns_a_placeholder_project(
    mem, context_defaults, monkeypatch, work,
):
    monkeypatch.setattr(context_prime, "_git", lambda cwd, *args: None)
    root = work / "repo"
    root.mkdir()
    # With git identity a remote server names the root by its basename: not here.
    for git_identity in (None, True):
        decision = evaluate_capture_policy("capture", automatic=True, cwd=str(root),
                                           git_identity=git_identity)
        assert (decision.allowed, decision.project) == (True, None)
    # Reads keep the directory scope, as before.
    recall = evaluate_capture_policy("recall", automatic=True, cwd=str(root), git_identity=True)
    assert recall.project == "repo"


def test_an_aliased_placeholder_is_captured_as_its_canonical_project(
    mem, context_defaults, monkeypatch, work,
):
    from palinode.core import aliases

    monkeypatch.setattr(context_prime, "_git", lambda cwd, *args: None)
    (mem / "entity-aliases.yaml").write_text(
        "aliases:\n  project/orbit:\n    - project/repo\n", encoding="utf-8")
    aliases.reset_cache()
    try:
        root = work / "repo"
        root.mkdir()
        decision = evaluate_capture_policy("capture", automatic=True, cwd=str(root),
                                           git_identity=True)
        assert decision.project == "orbit"
    finally:
        aliases.reset_cache()


# -- an older API ----------------------------------------------------------------------


def test_against_an_api_that_refuses_git_identity_the_hook_asks_again_without_it(tmp_path):
    """An API before 0.27.0 rejects the unknown field (422); the hook retries without it."""
    stub = tmp_path / "bin"
    stub.mkdir()
    (stub / "curl").write_text(
        "#!/bin/bash\n"
        'body=""; prev=""\n'
        'for a in "$@"; do [ "$prev" = "-d" ] && body="$a"; prev="$a"; done\n'
        'case "$*" in\n'
        '  *"/controls/check"*)\n'
        '    n=$(ls "$STUB_DIR" | grep -c "^check-" || true)\n'
        '    printf "%s" "$body" > "$STUB_DIR/check-$n"\n'
        '    case "$body" in *git_identity*) exit 22 ;; esac\n'
        '    echo \'{"allowed":true,"project":"sandbox-copy-1"}\' ;;\n'
        '  *"/session-end"*) printf "%s" "$body" > "$STUB_DIR/session-end" ;;\n'
        "esac\n")
    (stub / "curl").chmod(0o755)
    sandbox = tmp_path / "sandbox-copy-1"
    sandbox.mkdir()
    env = {"PATH": f"{stub}:{os.environ.get('PATH', '/usr/bin:/bin')}", "STUB_DIR": str(stub),
           "HOME": str(tmp_path)}
    _run(packaged_scripts()[SESSION_END], {
        "session_id": "s", "cwd": str(sandbox), "reason": "other",
        "transcript_path": str(_transcript(tmp_path)),
    }, env, tmp_path)
    checks = [json.loads((stub / f"check-{n}").read_text())
              for n in range(len(list(stub.glob("check-*"))))]
    assert [c.get("git_identity") for c in checks] == [False, None]
    assert checks[1]["cwd"] == str(sandbox)
    body = json.loads((stub / "session-end").read_text())
    assert body["project"] == "sandbox-copy-1"  # what that older API resolved


# -- hooks update from a 0.26.0 install ------------------------------------------------


def test_hooks_update_refreshes_both_scripts_from_a_0_26_0_install(tmp_path, monkeypatch):
    from palinode.cli.hooks import hooks
    from palinode.cli.init import init

    repo = Path(__file__).resolve().parents[1]
    shipped = {}
    for name in (SESSION_END, POST_COMPACT):
        old = subprocess.run(["git", "show", f"v0.26.0:palinode/hooks/scripts/{name}"],
                             cwd=repo, capture_output=True, text=True)
        if old.returncode != 0:
            pytest.skip("needs the v0.26.0 tag (a full clone)")
        shipped[name] = old.stdout
    home, project = tmp_path / "home", tmp_path / "proj"
    home.mkdir()
    project.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.chdir(project)
    res = CliRunner().invoke(init, ["--dir", str(project), "--hook", "--no-mcp", "--no-claudemd",
                                    "--no-slash", "--no-prompts", "--no-skill"])
    assert res.exit_code == 0, res.output
    for name, text in shipped.items():
        (project / ".claude" / "hooks" / name).write_text(text)

    out = CliRunner().invoke(hooks, ["update", "--format", "json"])
    assert out.exit_code == 0, out.output
    entries = {h["name"]: h for h in json.loads(out.output)["hooks"]}
    for name in shipped:
        assert entries[name]["state"] == "stale", entries[name]
        assert entries[name]["action"] == "updated", entries[name]
        assert (project / ".claude" / "hooks" / name).read_text() == packaged_scripts()[name]
        assert "# palinode-hook-version: 0.27.0" in packaged_scripts()[name]
