"""Claude Code's user settings file, and ``palinode init`` hooks from the home directory.

* Claude Code reads its user settings from ``$CLAUDE_CONFIG_DIR/settings.json``
  when that is set, else ``~/.claude/settings.json``. ``palinode init --hook``,
  ``palinode hooks update`` and doctor's ``hooks_current`` follow it. The
  user-level scripts stay in ``~/.claude/hooks``, which the user command form
  names.
* With the variable set, doctor warns when the two files register different
  palinode hooks.
* Run from the home directory, ``init --hook`` writes the user form, which runs
  in every project; the Codex, Cursor and Antigravity hook flags refuse.
* ``init --hook`` adds its ``permissions.allow`` rules to a project settings
  file only. In the user settings file they would apply to every project, so
  it leaves that file's permissions as they are and says which rules it
  skipped.

Real files under tmp_path throughout, with HOME and CLAUDE_CONFIG_DIR set.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from palinode.cli.hooks import hooks
from palinode.cli.init import init
from palinode.diagnostics.checks.hooks_current import hooks_current
from palinode.diagnostics.types import DoctorContext
from palinode.hooks import packaged_scripts
from palinode.hooks.claude import CLAUDE
from tests._hook_helpers import ship

START = "palinode-session-start.sh"
END = "palinode-session-end.sh"
PROMPT = "palinode-user-prompt-submit.sh"
POST = "palinode-post-compact.sh"
SCRIPTS = (START, END, PROMPT, POST)


@pytest.fixture
def env(tmp_path, monkeypatch):
    home, project = tmp_path / "home", tmp_path / "project"
    home.mkdir()
    project.mkdir()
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


def _init(target: Path, *flags: str):
    return CliRunner().invoke(init, [
        "--dir", str(target), *flags, "--no-mcp", "--no-claudemd", "--no-slash", "--no-prompts",
        "--no-skill",
    ])


def _update(*args: str) -> dict:
    out = CliRunner().invoke(hooks, ["update", "--format", "json", *args])
    assert out.exit_code == 0, out.output
    return json.loads(out.output)


def _doctor(home: Path, cwd: Path):
    return hooks_current(DoctorContext(config=None, home=home, cwd=cwd))


def _commands(path: Path) -> dict[str, list[str]]:
    data = json.loads(path.read_text())
    return {
        event: [h["command"] for group in groups for h in group["hooks"]]
        for event, groups in data["hooks"].items()
    }


def _install_scripts(home: Path) -> None:
    hooks_dir = home / ".claude" / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    for name in SCRIPTS:
        (hooks_dir / name).write_text(packaged_scripts()[name])
        (hooks_dir / name).chmod(0o755)


def _user_settings(path: Path, *, async_post_compact: bool = False, events=None) -> str:
    """A user-level install's settings file; returns its text."""
    regs = [r for r in CLAUDE.registrations if events is None or r.event in events]
    hooks_block = {}
    for reg in regs:
        handler = {"type": "command", "command": f"~/.claude/hooks/{reg.script}", "timeout": reg.timeout}
        if async_post_compact and reg.event == "PostCompact":
            handler["async"] = True
        hooks_block[reg.event] = [{"hooks": [handler]}]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"hooks": hooks_block}, indent=2))
    return path.read_text()


# -- init --hook from the home directory ---------------------------------------


def test_init_hook_from_home_writes_the_user_form(env, monkeypatch):
    home, _ = env
    monkeypatch.chdir(home)
    res = _init(home, "--hook")
    assert res.exit_code == 0, res.output

    settings = home / ".claude" / "settings.json"
    commands = _commands(settings)
    assert commands == {r.event: [f"~/.claude/hooks/{r.script}"] for r in CLAUDE.registrations}
    assert "CLAUDE_PROJECT_DIR" not in settings.read_text()
    for name in SCRIPTS:
        assert (home / ".claude" / "hooks" / name).is_file()
    # What init wrote is what hooks update and doctor expect there.
    assert _update()["registrations"] == []
    assert _doctor(home, home).passed


def test_init_hook_from_home_keeps_existing_user_hooks(env, monkeypatch):
    home, _ = env
    monkeypatch.chdir(home)
    settings = home / ".claude" / "settings.json"
    settings.parent.mkdir()
    other = {"type": "command", "command": "~/bin/notify.sh"}
    settings.write_text(json.dumps({"model": "opus", "hooks": {"SessionStart": [{"hooks": [other]}]}}))

    res = _init(home, "--hook")
    assert res.exit_code == 0, res.output
    data = json.loads(settings.read_text())
    assert data["model"] == "opus"
    assert _commands(settings)["SessionStart"] == ["~/bin/notify.sh", f"~/.claude/hooks/{START}"]
    assert "CLAUDE_PROJECT_DIR" not in settings.read_text()


def test_init_hook_from_home_writes_the_profile_settings(env, profile, monkeypatch):
    home, _ = env
    monkeypatch.chdir(home)
    res = _init(home, "--hook")
    assert res.exit_code == 0, res.output

    written = profile / "settings.json"
    assert _commands(written) == {r.event: [f"~/.claude/hooks/{r.script}"] for r in CLAUDE.registrations}
    assert not (home / ".claude" / "settings.json").exists()
    # The scripts stay where the ~/.claude/hooks/ commands find them.
    for name in SCRIPTS:
        assert (home / ".claude" / "hooks" / name).is_file()
        assert not (profile / "hooks" / name).exists()


def test_init_dry_run_from_home_names_the_user_settings(env, profile, monkeypatch):
    home, _ = env
    monkeypatch.chdir(home)
    res = _init(home, "--hook", "--dry-run")
    assert res.exit_code == 0, res.output
    assert str(profile / "settings.json") in res.output
    assert not (profile / "settings.json").exists()


@pytest.mark.parametrize("flag, config", [
    ("--codex-hook", ".codex/hooks.json"),
    ("--cursor-hooks", ".cursor/hooks.json"),
    ("--agy-hooks", ".agents/hooks.json"),
])
def test_other_harness_hooks_refuse_from_home(env, monkeypatch, flag, config):
    home, _ = env
    monkeypatch.chdir(home)
    res = _init(home, flag)
    assert res.exit_code != 0
    assert flag in res.output
    assert "home directory" in res.output
    assert "docs/DEPLOYMENT-GUIDE.md" in res.output
    assert not (home / config).exists()
    assert not (home / config).parent.joinpath("hooks").exists()


def test_refusal_from_home_comes_before_any_write(env, monkeypatch):
    home, _ = env
    monkeypatch.chdir(home)
    res = _init(home, "--hook", "--codex-hook", "--cursor-hooks")
    assert res.exit_code != 0
    assert "--codex-hook" in res.output and "--cursor-hooks" in res.output
    assert not (home / ".claude").exists()


def test_codex_scripts_found_in_home_are_not_a_request(env, monkeypatch):
    """A hand-made user-level Codex install does not turn a plain init from $HOME into a refusal."""
    home, _ = env
    monkeypatch.chdir(home)
    (home / ".codex" / "hooks").mkdir(parents=True)
    (home / ".codex" / "hooks" / START).write_text(packaged_scripts()[START])
    res = _init(home, "--hook")
    assert res.exit_code == 0, res.output
    assert not (home / ".codex" / "hooks.json").exists()
    assert (home / ".claude" / "settings.json").exists()


@pytest.mark.parametrize("with_profile", [False, True])
def test_init_hook_from_a_project_is_unchanged(env, monkeypatch, tmp_path, with_profile):
    home, project = env
    if with_profile:
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "profile"))
    res = _init(project, "--hook", "--codex-hook")
    assert res.exit_code == 0, res.output
    commands = _commands(project / ".claude" / "settings.json")
    assert commands == {
        r.event: [f'"${{CLAUDE_PROJECT_DIR}}"/.claude/hooks/{r.script}'] for r in CLAUDE.registrations
    }
    assert (project / ".codex" / "hooks.json").exists()
    assert not (home / ".claude").exists()
    assert not (tmp_path / "profile").exists()


# -- allow rules are project settings only -------------------------------------


def _allow_note(settings: Path) -> str:
    return (
        f"  permission rules: not added to your user settings ({settings}): "
        "Bash(git worktree remove:*), Bash(git worktree prune:*), Bash(git worktree unlock:*). "
        "Allow rules belong to project settings only; in user settings they would apply to "
        "every project."
    )


@pytest.mark.parametrize("with_profile", [False, True])
def test_init_hook_from_home_adds_no_allow_rules(env, monkeypatch, tmp_path, with_profile):
    """The user settings file gets the hooks and no permissions, and init says which rules it left out."""
    home, _ = env
    monkeypatch.chdir(home)
    if with_profile:
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "profile"))
    settings = tmp_path / "profile" / "settings.json" if with_profile else home / ".claude" / "settings.json"

    res = _init(home, "--hook")
    assert res.exit_code == 0, res.output
    data = json.loads(settings.read_text())
    assert list(data) == ["hooks"]
    assert _commands(settings) == {r.event: [f"~/.claude/hooks/{r.script}"] for r in CLAUDE.registrations}
    assert res.output.count(_allow_note(settings) + "\n") == 1
    if with_profile:
        assert not (home / ".claude" / "settings.json").exists()


def test_init_hook_from_home_merges_no_allow_rules_into_an_existing_file(env, monkeypatch):
    home, _ = env
    monkeypatch.chdir(home)
    settings = home / ".claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_text(json.dumps({"model": "opus"}))

    res = _init(home, "--hook")
    assert res.exit_code == 0, res.output
    data = json.loads(settings.read_text())
    assert sorted(data) == ["hooks", "model"]
    assert _allow_note(settings) in res.output


@pytest.mark.parametrize("with_profile", [False, True])
def test_init_dry_run_from_home_shows_the_skipped_allow_rules(env, monkeypatch, tmp_path, with_profile):
    home, _ = env
    monkeypatch.chdir(home)
    if with_profile:
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "profile"))
    settings = tmp_path / "profile" / "settings.json" if with_profile else home / ".claude" / "settings.json"

    res = _init(home, "--hook", "--dry-run")
    assert res.exit_code == 0, res.output
    assert res.output.count(_allow_note(settings) + "\n") == 1
    assert not settings.exists()


def test_init_from_home_without_hooks_prints_no_allow_note(env, monkeypatch):
    """No hook install, no settings write, nothing skipped to report."""
    home, _ = env
    monkeypatch.chdir(home)
    res = _init(home)
    assert res.exit_code == 0, res.output
    assert "permission rules" not in res.output
    assert not (home / ".claude" / "settings.json").exists()


@pytest.mark.parametrize("with_profile", [False, True])
def test_init_hook_from_a_project_still_adds_the_allow_rules(env, monkeypatch, tmp_path, with_profile):
    home, project = env
    if with_profile:
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "profile"))
    for flags in (("--hook", "--dry-run"), ("--hook",), ("--hook",)):  # the re-run merges into the file
        res = _init(project, *flags)
        assert res.exit_code == 0, res.output
        assert "permission rules" not in res.output
    data = json.loads((project / ".claude" / "settings.json").read_text())
    assert data["permissions"] == {"allow": [
        "Bash(git worktree remove:*)", "Bash(git worktree prune:*)", "Bash(git worktree unlock:*)",
    ]}
    assert not (home / ".claude").exists()
    assert not (tmp_path / "profile").exists()


def test_init_hook_from_a_project_merges_the_allow_rules_into_an_existing_file(env):
    _, project = env
    settings = project / ".claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_text(json.dumps({"permissions": {"allow": ["Bash(ls:*)"], "deny": ["Read(.env)"]}}))

    res = _init(project, "--hook")
    assert res.exit_code == 0, res.output
    assert json.loads(settings.read_text())["permissions"] == {
        "allow": [
            "Bash(ls:*)",
            "Bash(git worktree remove:*)", "Bash(git worktree prune:*)", "Bash(git worktree unlock:*)",
        ],
        "deny": ["Read(.env)"],
    }


@pytest.mark.parametrize("with_profile", [False, True])
def test_allow_rules_already_in_the_user_settings_are_left_alone(env, monkeypatch, tmp_path, with_profile):
    """Rules an earlier release merged there stay: init neither completes the set nor removes them."""
    home, _ = env
    monkeypatch.chdir(home)
    if with_profile:
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "profile"))
    settings = tmp_path / "profile" / "settings.json" if with_profile else home / ".claude" / "settings.json"
    assert _init(home, "--hook").exit_code == 0
    data = json.loads(settings.read_text())
    permissions = {
        "allow": ["Bash(ls:*)", "Bash(git worktree remove:*)", "Bash(git worktree prune:*)"],
        "deny": ["Read(.env)"],
    }
    settings.write_text(json.dumps({"permissions": permissions, **data}, indent=2) + "\n")
    before = settings.read_bytes()

    res = _init(home, "--hook")
    assert res.exit_code == 0, res.output
    assert settings.read_bytes() == before
    assert _allow_note(settings) in res.output

    # A run that does merge a hook into the file still leaves its permissions as they were.
    data = json.loads(settings.read_text())
    del data["hooks"]["SessionStart"]
    settings.write_text(json.dumps(data, indent=2) + "\n")
    res = _init(home, "--hook")
    assert res.exit_code == 0, res.output
    after = json.loads(settings.read_text())
    assert after["permissions"] == permissions
    assert _commands(settings)["SessionStart"] == [f"~/.claude/hooks/{START}"]
    after["hooks"] = {event: after["hooks"][event] for event in json.loads(before)["hooks"]}
    assert json.dumps(after, indent=2).encode() + b"\n" == before


# -- hooks update and doctor follow CLAUDE_CONFIG_DIR ---------------------------


@pytest.mark.parametrize("with_profile", [False, True])
def test_update_and_doctor_use_the_user_settings_claude_code_reads(env, monkeypatch, tmp_path, with_profile):
    home, project = env
    profile = tmp_path / "profile"
    if with_profile:
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(profile))
    read = profile / "settings.json" if with_profile else home / ".claude" / "settings.json"
    _install_scripts(home)
    before = _user_settings(read, async_post_compact=True)

    result = _doctor(home, project)
    assert not result.passed
    assert f"{read}: palinode's PostCompact hook is registered with \"async\": true" in result.message

    [reg] = _update()["registrations"]
    assert reg["path"] == str(read)
    assert reg["changes"] == ["made the PostCompact hook synchronous"]
    assert read.read_text() != before
    assert "async" not in read.read_text()
    assert _doctor(home, project).passed


def test_with_a_profile_the_default_user_settings_are_not_walked(env, profile):
    home, project = env
    _install_scripts(home)
    default = home / ".claude" / "settings.json"
    before = _user_settings(default, async_post_compact=True)

    result = _doctor(home, project)
    assert result.passed, result.message
    assert str(profile / "settings.json") in result.message
    assert str(default) not in result.message
    assert _update("--force")["registrations"] == []
    assert default.read_text() == before


def test_with_a_profile_from_home_the_default_file_is_not_a_project_file(env, profile, monkeypatch):
    """From $HOME, ~/.claude/settings.json keeps user-level rules with CLAUDE_CONFIG_DIR set too."""
    home, _ = env
    monkeypatch.chdir(home)
    _install_scripts(home)
    (home / ".claude" / "hooks" / START).unlink()
    default = home / ".claude" / "settings.json"
    before = _user_settings(default, events={"SessionEnd", "UserPromptSubmit", "PostCompact"})

    # As a project file init writes, the missing registration would be added
    # unasked; as a user file, it is only reported.
    report = _update()
    assert report["registrations"] == []
    assert [(k["path"], k["event"]) for k in report["registrations_kept"]] == [(str(default), "SessionStart")]
    assert default.read_text() == before
    assert not (home / ".claude" / "hooks" / START).exists()

    # --force adds it in the user form, as it does with the variable unset.
    [reg] = _update("--force")["registrations"]
    assert reg["path"] == str(default)
    assert _commands(default)["SessionStart"] == [f"~/.claude/hooks/{START}"]
    assert not (profile / "settings.json").exists()


#: An older release's session-start script; ``ship`` makes it a shipped version.
STALE_START = "#!/bin/bash\n# palinode-session-start.sh, an older release's copy\nexit 0\n"


def test_with_a_profile_from_home_update_refreshes_the_default_files_scripts(env, profile, monkeypatch):
    """~/.claude/settings.json is the home directory's project file: its stale script is refreshed."""
    home, _ = env
    monkeypatch.chdir(home)
    ship(monkeypatch, START, STALE_START)
    _install_scripts(home)
    stale = home / ".claude" / "hooks" / START
    stale.write_text(STALE_START)
    default = home / ".claude" / "settings.json"
    before = _user_settings(default)

    warned = _doctor(home, home)
    assert not warned.passed
    assert f"{stale} (installed unstamped" in warned.message

    report = _update()
    assert report["settings_checked"][:3] == [
        str(profile / "settings.json"), str(default), str(home / ".claude" / "settings.local.json"),
    ]
    [refreshed] = [h for h in report["hooks"] if h["action"] == "updated"]
    assert refreshed["path"] == str(stale)
    assert refreshed["settings"] == [str(default)]
    assert stale.read_text() == packaged_scripts()[START]
    assert report["registrations"] == []
    assert default.read_text() == before
    assert not (profile / "settings.json").exists()
    assert _doctor(home, home).passed


def test_with_a_profile_from_a_project_the_default_file_is_still_not_checked(env, profile):
    home, project = env
    _install_scripts(home)
    _user_settings(home / ".claude" / "settings.json")
    checked = _update()["settings_checked"]
    assert str(profile / "settings.json") in checked
    assert str(home / ".claude" / "settings.json") not in checked


def test_without_a_profile_from_home_the_default_file_is_checked_once(env, monkeypatch):
    home, _ = env
    monkeypatch.chdir(home)
    _install_scripts(home)
    default = home / ".claude" / "settings.json"
    _user_settings(default)
    report = _update()
    assert report["settings_checked"].count(str(default)) == 1
    assert {h["path"]: h["settings"] for h in report["hooks"]} == {
        str(home / ".claude" / "hooks" / name): [str(default)] for name in SCRIPTS
    }


def test_with_a_profile_force_adds_the_user_form_to_it(env, profile, monkeypatch):
    """The launcher-profile case: the profile's settings lack SessionStart; --force adds it there, in the user form."""
    home, project = env
    _install_scripts(home)
    settings = profile / "settings.json"
    _user_settings(settings, events={"SessionEnd", "UserPromptSubmit", "PostCompact"})

    [reg] = _update("--force")["registrations"]
    assert reg["path"] == str(settings)
    assert _commands(settings)["SessionStart"] == [f"~/.claude/hooks/{START}"]
    assert not (home / ".claude" / "settings.json").exists()


# -- doctor: the two user settings files disagree -------------------------------


def test_doctor_warns_when_the_two_user_settings_files_differ(env, profile):
    home, project = env
    _install_scripts(home)
    default = home / ".claude" / "settings.json"
    _user_settings(default)
    _user_settings(profile / "settings.json", events={"SessionEnd", "UserPromptSubmit", "PostCompact"})

    result = _doctor(home, project)
    assert not result.passed and result.severity == "warn"
    assert str(profile / "settings.json") in result.message
    assert str(default) in result.message
    assert f"only in {default}: SessionStart {START}" in result.message
    assert "Installed palinode hooks differ" not in result.message
    assert "both user settings files" in result.remediation


def test_doctor_divergence_needs_both_files_and_a_difference(env, profile):
    home, project = env
    _install_scripts(home)
    default = home / ".claude" / "settings.json"
    _user_settings(default)
    assert _doctor(home, project).passed  # the profile has no settings file
    _user_settings(profile / "settings.json")
    assert _doctor(home, project).passed  # the same hooks in both


def test_doctor_divergence_needs_claude_config_dir(env):
    home, project = env
    _install_scripts(home)
    _user_settings(home / ".claude" / "settings.json")
    assert _doctor(home, project).passed
