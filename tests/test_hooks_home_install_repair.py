"""Repairing a home install an earlier release wrote in the project form.

Before 0.26, ``palinode init --hook`` run from the home directory wrote all
four Claude Code registrations into the user settings file in the project
form, ``"${CLAUDE_PROJECT_DIR}"/.claude/hooks/<script>``. In a user file that
runs each project's copy of the script, which is usually absent, so the hooks
did nothing. In the user settings file that form is one palinode wrote: ``hooks
update`` and ``init --hook`` rewrite it to the user form,
``~/.claude/hooks/<script>``, keeping a backup and without ``--force``, and
doctor's ``hooks_current`` warns until they do. A project's own settings file
keeps the project form, and a form palinode never wrote is left alone.

The fixture, ``claude_settings_v0.25.1_init_hook.json``, is the settings file
the v0.25.1 wheel's ``palinode init --hook`` wrote from the home directory,
byte for byte. The same release wrote the same bytes into a project's
``.claude/settings.json``. Real files under tmp_path throughout, with HOME and
CLAUDE_CONFIG_DIR set.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from palinode.cli.hooks import hooks
from palinode.cli.init import init
from palinode.diagnostics.checks.hooks_current import hooks_current
from palinode.diagnostics.types import DoctorContext
from palinode.hooks import packaged_scripts
from palinode.hooks.claude import CHANGE_USER_FORM, CLAUDE

FIXTURE = Path(__file__).parent / "fixtures" / "claude_settings_v0.25.1_init_hook.json"
FIXTURE_SHA256 = "8fb7a2109b7730e4332a1e380cb8b7d78cb3642bda2767b54acc2b84aeaaf244"
SCRIPTS = [r.script for r in CLAUDE.registrations]
USER_FORM = {r.event: [f"~/.claude/hooks/{r.script}"] for r in CLAUDE.registrations}
PROJECT_FORM = {r.event: [f'"${{CLAUDE_PROJECT_DIR}}"/.claude/hooks/{r.script}'] for r in CLAUDE.registrations}
ALLOW = ["Bash(git worktree remove:*)", "Bash(git worktree prune:*)", "Bash(git worktree unlock:*)"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    home, project = tmp_path / "home", tmp_path / "work" / "project"
    home.mkdir()
    project.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(project)
    return home, project.resolve()


@pytest.fixture
def profile(env, monkeypatch, tmp_path):
    """A Claude Code profile directory, as a launcher sets CLAUDE_CONFIG_DIR to."""
    path = tmp_path / "profiles" / "p1"
    path.mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(path))
    return path


def _install(settings: Path, hooks_dir: Path) -> bytes:
    """The fixture at ``settings``, with the packaged scripts in ``hooks_dir``."""
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_bytes(FIXTURE.read_bytes())
    hooks_dir.mkdir(parents=True, exist_ok=True)
    for name in SCRIPTS:
        (hooks_dir / name).write_text(packaged_scripts()[name])
        (hooks_dir / name).chmod(0o755)
    return settings.read_bytes()


def _update(*args: str) -> dict:
    out = CliRunner().invoke(hooks, ["update", "--format", "json", *args])
    assert out.exit_code == 0, out.output
    return json.loads(out.output)


def _init(target: Path, *flags: str):
    return CliRunner().invoke(init, [
        "--dir", str(target), "--hook", *flags, "--no-mcp", "--no-claudemd", "--no-slash",
        "--no-prompts", "--no-skill",
    ])


def _doctor(home: Path, cwd: Path):
    return hooks_current(DoctorContext(config=None, home=home, cwd=cwd))


def _commands(path: Path) -> dict[str, list[str]]:
    data = json.loads(path.read_text())
    return {
        event: [h["command"] for group in groups for h in group["hooks"]]
        for event, groups in data["hooks"].items()
    }


def _backups(path: Path) -> list[Path]:
    return sorted(path.parent.glob(f"{path.name}.bak-*"))


def test_the_fixture_is_what_v0_25_1_wrote():
    assert hashlib.sha256(FIXTURE.read_bytes()).hexdigest() == FIXTURE_SHA256
    assert _commands(FIXTURE) == PROJECT_FORM
    assert json.loads(FIXTURE.read_text())["permissions"]["allow"] == ALLOW


# -- palinode hooks update -----------------------------------------------------


@pytest.mark.parametrize("from_home", [True, False], ids=["from-home", "from-a-project"])
def test_update_rewrites_a_home_install_to_the_user_form(env, monkeypatch, from_home):
    home, project = env
    cwd = home if from_home else project
    monkeypatch.chdir(cwd)
    settings = home / ".claude" / "settings.json"
    before = _install(settings, home / ".claude" / "hooks")

    warned = _doctor(home, cwd)
    assert not warned.passed
    assert str(settings) in warned.message and "CLAUDE_PROJECT_DIR" in warned.message

    report = _update()
    assert report["registrations"] == [{
        "path": str(settings), "action": "repaired", "changes": [CHANGE_USER_FORM],
        "backup": str(_backups(settings)[0]),
    }]
    assert _commands(settings) == USER_FORM
    # Only the commands change: the timeouts and the allow rules stay.
    data = json.loads(settings.read_text())
    assert data["permissions"]["allow"] == ALLOW
    assert [h["timeout"] for groups in data["hooks"].values() for g in groups for h in g["hooks"]] == [
        r.timeout for r in CLAUDE.registrations
    ]
    assert [b.read_bytes() for b in _backups(settings)] == [before]
    # The scripts are inspected where the new form points, so nothing is
    # installed into the project the command was run from.
    assert all(h["action"] == "skipped" for h in report["hooks"])
    assert {h["path"] for h in report["hooks"]} == {str(home / ".claude" / "hooks" / s) for s in SCRIPTS}
    assert not (project / ".claude").exists()
    assert _doctor(home, cwd).passed

    after = settings.read_bytes()
    again = _update()
    assert again["registrations"] == [] and again["registrations_kept"] == []
    assert all(h["action"] == "skipped" for h in again["hooks"])
    assert settings.read_bytes() == after
    assert len(_backups(settings)) == 1


def test_update_dry_run_reports_the_rewrite_and_writes_nothing(env, monkeypatch):
    home, _ = env
    monkeypatch.chdir(home)
    settings = home / ".claude" / "settings.json"
    before = _install(settings, home / ".claude" / "hooks")

    report = _update("--dry-run")
    assert report["registrations"] == [{
        "path": str(settings), "action": "would repair", "changes": [CHANGE_USER_FORM], "backup": None,
    }]
    assert settings.read_bytes() == before
    assert _backups(settings) == []


def test_update_force_makes_the_same_rewrite(env, monkeypatch):
    home, _ = env
    monkeypatch.chdir(home)
    settings = home / ".claude" / "settings.json"
    _install(settings, home / ".claude" / "hooks")

    assert _update("--force")["registrations"][0]["changes"] == [CHANGE_USER_FORM]
    assert _commands(settings) == USER_FORM
    assert _update("--force")["registrations"] == []


@pytest.mark.parametrize("from_home", [True, False], ids=["from-home", "from-a-project"])
def test_with_claude_config_dir_update_repairs_that_file(env, profile, monkeypatch, from_home):
    home, project = env
    cwd = home if from_home else project
    monkeypatch.chdir(cwd)
    settings = profile / "settings.json"
    before = _install(settings, home / ".claude" / "hooks")

    assert not _doctor(home, cwd).passed
    report = _update()
    assert [(r["path"], r["changes"]) for r in report["registrations"]] == [
        (str(settings), [CHANGE_USER_FORM]),
    ]
    assert _commands(settings) == USER_FORM
    assert [b.read_bytes() for b in _backups(settings)] == [before]
    assert not (home / ".claude" / "settings.json").exists()
    assert not (project / ".claude").exists()
    assert _doctor(home, cwd).passed

    after = settings.read_bytes()
    assert _update()["registrations"] == []
    assert settings.read_bytes() == after


def test_with_claude_config_dir_from_home_update_repairs_the_default_file(env, profile, monkeypatch):
    """From $HOME, ~/.claude/settings.json is walked under the user file's rules with the variable set."""
    home, _ = env
    monkeypatch.chdir(home)
    settings = home / ".claude" / "settings.json"
    before = _install(settings, home / ".claude" / "hooks")

    warned = _doctor(home, home)
    assert not warned.passed
    assert str(settings) in warned.message and "CLAUDE_PROJECT_DIR" in warned.message

    report = _update()
    assert str(settings) in report["settings_checked"]
    assert [(r["path"], r["changes"]) for r in report["registrations"]] == [
        (str(settings), [CHANGE_USER_FORM]),
    ]
    assert _commands(settings) == USER_FORM
    assert [b.read_bytes() for b in _backups(settings)] == [before]
    assert not (profile / "settings.json").exists()
    assert _doctor(home, home).passed


def test_the_unquoted_project_form_in_the_user_file_becomes_the_user_form(env, monkeypatch):
    home, _ = env
    monkeypatch.chdir(home)
    settings = home / ".claude" / "settings.json"
    _install(settings, home / ".claude" / "hooks")
    # What init wrote from the home directory before ${CLAUDE_PROJECT_DIR} was quoted.
    settings.write_text(FIXTURE.read_text().replace('\\"${CLAUDE_PROJECT_DIR}\\"', "${CLAUDE_PROJECT_DIR}"))
    assert "\\\"" not in settings.read_text()

    assert _update()["registrations"][0]["changes"] == [CHANGE_USER_FORM]
    assert _commands(settings) == USER_FORM
    assert _doctor(home, home).passed


def test_an_edited_timeout_is_kept_while_the_command_is_rewritten(env, monkeypatch):
    home, _ = env
    monkeypatch.chdir(home)
    settings = home / ".claude" / "settings.json"
    _install(settings, home / ".claude" / "hooks")
    data = json.loads(settings.read_text())
    data["hooks"]["SessionEnd"][0]["hooks"][0]["timeout"] = 90
    settings.write_text(json.dumps(data, indent=2) + "\n")

    report = _update()
    assert _commands(settings) == USER_FORM
    assert json.loads(settings.read_text())["hooks"]["SessionEnd"][0]["hooks"][0]["timeout"] == 90
    assert [(k["event"], k["state"]) for k in report["registrations_kept"]] == [("SessionEnd", "edited")]
    assert _update()["registrations"] == []


# -- a project's own settings keep the project form ----------------------------


def test_a_project_install_in_the_project_form_is_left_exactly_as_it_is(env):
    home, project = env
    settings = project / ".claude" / "settings.json"
    before = _install(settings, project / ".claude" / "hooks")

    assert _doctor(home, project).passed
    report = _update()
    assert report["registrations"] == [] and report["registrations_kept"] == []
    assert settings.read_bytes() == before
    assert _backups(settings) == []
    assert _update("--force")["registrations"] == []
    assert settings.read_bytes() == before


def test_with_both_installs_only_the_user_file_is_rewritten(env):
    home, project = env
    user = home / ".claude" / "settings.json"
    _install(user, home / ".claude" / "hooks")
    own = project / ".claude" / "settings.json"
    before = _install(own, project / ".claude" / "hooks")

    report = _update()
    assert [r["path"] for r in report["registrations"]] == [str(user)]
    assert _commands(user) == USER_FORM
    assert own.read_bytes() == before
    assert _backups(own) == []
    assert _doctor(home, project).passed


def test_init_hook_in_a_project_leaves_its_project_form_as_it_is(env):
    home, project = env
    settings = project / ".claude" / "settings.json"
    before = _install(settings, project / ".claude" / "hooks")

    res = _init(project)
    assert res.exit_code == 0, res.output
    assert settings.read_bytes() == before
    assert _backups(settings) == []


# -- a form palinode never wrote is left alone ---------------------------------


#: Commands in the user file that run palinode's session-start script but are
#: not a form palinode writes.
HAND_WRITTEN = [
    '"${CLAUDE_PROJECT_DIR}/.claude/hooks/palinode-session-start.sh"',
    '"$HOME"/.claude/hooks/palinode-session-start.sh',
    "bash ~/.claude/hooks/palinode-session-start.sh",
]


@pytest.mark.parametrize("command", HAND_WRITTEN)
def test_a_form_palinode_never_wrote_is_left_alone_in_the_user_file(env, monkeypatch, command):
    home, _ = env
    monkeypatch.chdir(home)
    settings = home / ".claude" / "settings.json"
    _install(settings, home / ".claude" / "hooks")
    # The other three in the user form, so --force has nothing to add.
    data = {"hooks": {
        r.event: [{"hooks": [{
            "type": "command", "timeout": r.timeout,
            "command": command if r.event == "SessionStart" else f"~/.claude/hooks/{r.script}",
        }]}]
        for r in CLAUDE.registrations
    }}
    settings.write_text(json.dumps(data, indent=2) + "\n")
    before = settings.read_bytes()

    for args in ((), ("--force",)):
        report = _update(*args)
        assert report["registrations"] == []
        assert settings.read_bytes() == before
    assert _backups(settings) == []
    res = _init(home, "--force")
    assert res.exit_code == 0, res.output
    assert _commands(settings)["SessionStart"][0] == command


# -- palinode init --hook ------------------------------------------------------


def test_init_hook_from_home_rewrites_a_home_install_with_a_backup(env, monkeypatch):
    home, _ = env
    monkeypatch.chdir(home)
    settings = home / ".claude" / "settings.json"
    before = _install(settings, home / ".claude" / "hooks")

    res = _init(home)
    assert res.exit_code == 0, res.output
    backups = _backups(settings)
    assert [b.read_bytes() for b in backups] == [before]
    assert f"merged ({CHANGE_USER_FORM}; backup {backups[0]})" in res.output
    assert _commands(settings) == USER_FORM
    # An earlier run's allow rules stay; this run adds none.
    assert json.loads(settings.read_text())["permissions"]["allow"] == ALLOW
    assert _update()["registrations"] == []
    assert _doctor(home, home).passed

    after = settings.read_bytes()
    res = _init(home)
    assert res.exit_code == 0, res.output
    assert "skipped (palinode hooks already registered)" in res.output
    assert settings.read_bytes() == after
    assert len(_backups(settings)) == 1


def test_init_hook_from_home_rewrites_the_profile_settings(env, profile, monkeypatch):
    home, _ = env
    monkeypatch.chdir(home)
    settings = profile / "settings.json"
    before = _install(settings, home / ".claude" / "hooks")

    res = _init(home)
    assert res.exit_code == 0, res.output
    assert _commands(settings) == USER_FORM
    assert [b.read_bytes() for b in _backups(settings)] == [before]
    assert not (home / ".claude" / "settings.json").exists()
    assert _doctor(home, home).passed
