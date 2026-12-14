"""Shared test fixtures.

The cold-embed gate in ``palinode.indexer.reconcile``
(``_embeds_deferred``) runs a real ``probe_embed`` against the configured
Ollama URL the first time a process indexes anything. Unit tests have no
Ollama, so without intervention every mocked-embedder test would silently
take the deferred (FTS-only) path and fail its vector assertions. Default
the suite to a proven-warm embed path; cold-path tests
(``test_cold_save_fast_return.py``) re-patch explicitly.
"""
from __future__ import annotations

import atexit
import copy
import os
import pathlib
import shutil
import tempfile

import pytest

# ---------------------------------------------------------------------------
# Hermeticity: run before anything imports ``palinode.core.config``.
#
# This module is imported by pytest before any test module is collected, and it
# imports nothing from ``palinode`` at module level, so the block below runs
# before the config singleton is first built. Keep it that way: a ``palinode``
# import above this line would resolve the config from the developer's
# environment before it is neutralised.
# ---------------------------------------------------------------------------

# Opt-in switches for the test harness itself, not palinode configuration.
# ``PALINODE_TEST_*`` names are kept by prefix; these two predate that rule.
_KEPT_PALINODE_ENV = frozenset({
    "PALINODE_CORRECTION_BASELINE",
    "PALINODE_GUARD_SCOPE_SANDBOX",
})


def _neutralise_palinode_env() -> str:
    """Drop the developer's ``PALINODE_*`` env and point ``PALINODE_DIR`` at a sandbox.

    The suite used to inherit whatever the shell exported. With ``PALINODE_DIR``
    naming a client-only config whose ``services.api.host`` is remote, every run
    aborted at collection with the bearer-auth bind-gate INTERNALERROR; with it
    unset, the process default is ``~/palinode``, so importing the API server or
    the watcher read that store's config and created ``logs/`` and ``.audit/``
    inside it.

    Unsetting alone is not enough: the unset default is the real ``~/palinode``.
    So ``PALINODE_DIR`` is always set, to an empty per-process directory, unless
    a harness names one explicitly via ``PALINODE_TEST_DIR`` (a subprocess
    session that needs its own sandbox store, for instance).
    """
    for name in list(os.environ):
        if (
            name.startswith("PALINODE_")
            and not name.startswith("PALINODE_TEST_")
            and name not in _KEPT_PALINODE_ENV
        ):
            del os.environ[name]

    explicit = os.environ.get("PALINODE_TEST_DIR")
    if explicit:
        os.environ["PALINODE_DIR"] = explicit
        return explicit
    sandbox = tempfile.mkdtemp(prefix="palinode-pytest-dir-")
    atexit.register(shutil.rmtree, sandbox, ignore_errors=True)
    os.environ["PALINODE_DIR"] = sandbox
    return sandbox


def _disable_git_auto_maintenance() -> None:
    """Stop git from running background gc/maintenance in test repositories.

    Every commit can end in ``git maintenance run --auto`` (detached on recent
    git), which creates and deletes ``objects/maintenance.lock`` while the test
    that made the commit is copying or removing the repository. ``shutil``
    then fails on a file that vanished between listing and copying. Set via
    ``GIT_CONFIG_*`` so it reaches every git process the suite starts, palinode's
    own commits and clones included, without touching any repository's config.
    Appends to an existing ``GIT_CONFIG_COUNT`` rather than replacing it.
    """
    try:
        count = int(os.environ.get("GIT_CONFIG_COUNT", "0"))
    except ValueError:
        count = 0
    for key, value in (("gc.auto", "0"), ("maintenance.auto", "false")):
        os.environ[f"GIT_CONFIG_KEY_{count}"] = key
        os.environ[f"GIT_CONFIG_VALUE_{count}"] = value
        count += 1
    os.environ["GIT_CONFIG_COUNT"] = str(count)


SANDBOX_PALINODE_DIR = _neutralise_palinode_env()
_disable_git_auto_maintenance()


def pytest_configure(config: pytest.Config) -> None:
    """Pin the terminal environment so a local run matches CI.

    Several CLI tests assert plain substrings against ``rich``-rendered output.
    ``rich`` colourises when ``FORCE_COLOR``/``CLICOLOR_FORCE`` is present in the
    environment *regardless of its value* — so a developer who exports either one
    sees a handful of CLI tests fail on embedded ANSI escapes while CI (no TTY,
    no forcing var) stays green. Tests that fail only on your machine train you
    to ignore local failures, which is the same "green means nothing" problem as
    a flaky abort. No test asserts colour is present, so pinning it off is safe.
    """
    os.environ.pop("FORCE_COLOR", None)
    os.environ.pop("CLICOLOR_FORCE", None)
    os.environ.setdefault("NO_COLOR", "1")


def _snapshot_config(obj: object) -> dict:
    """Deep-snapshot a palinode config object as a nested plain dict."""
    snap: dict = {}
    for key, value in vars(obj).items():
        if type(value).__module__.startswith("palinode") and hasattr(value, "__dict__"):
            snap[key] = _snapshot_config(value)
        else:
            snap[key] = copy.deepcopy(value)
    return snap


def _restore_config(obj: object, snap: dict) -> None:
    """Restore a snapshot *in place*, preserving every nested object's identity."""
    for key, value in snap.items():
        current = getattr(obj, key, None)
        if isinstance(value, dict) and type(current).__module__.startswith("palinode"):
            _restore_config(current, value)
        else:
            setattr(obj, key, value)


# ---------------------------------------------------------------------------
# Per-test isolation.
#
# Every test pays for this, ~10,000 times a run, so it is one fixture rather
# than a dozen: each separate autouse fixture costs pytest a setup and teardown
# dispatch whether or not its body does anything. The guards are the same; each
# is described where it is applied below. Seams that no test reassigns without
# ``monkeypatch`` are patched once per session instead (``_session_seams``).
# ---------------------------------------------------------------------------

# Developer environment a test must never inherit. Unset for the duration of
# each test and put back afterwards; a test that covers one sets it itself.
#
# ``CODEX_HOME`` / ``CLAUDE_CONFIG_DIR``: hook discovery (``palinode hooks``,
# doctor's ``hooks_current``, ``controls status``, ``palinode init --hook``)
# honours them before ``~/.codex`` and ``~/.claude``, and a wrapper-launched
# session often exports them. Unset, the fake ``HOME`` a test sets decides.
#
# ``PALINODE_MCP_SURFACE`` / ``PALINODE_MCP_READ_ONLY``: win over the config,
# so the developer's surface or read-only setting would leak into MCP tests.
_ENV_UNSET_PER_TEST = (
    "CODEX_HOME",
    "CLAUDE_CONFIG_DIR",
    "PALINODE_MCP_SURFACE",
    "PALINODE_MCP_READ_ONLY",
)


def _no_backoff_sleep(_seconds: float) -> None:
    return None


@pytest.fixture(scope="session", autouse=True)
def _session_seams():
    """Patch, once, the module seams every test wants the same way.

    *Warm embed gate.* The cold-embed gate in ``palinode.indexer.reconcile``
    (``_embeds_deferred``) probes the configured Ollama the first time a process
    indexes anything; with none under test every mocked-embedder test would
    take the deferred (FTS-only) path. Default to a proven-warm path;
    cold-path tests (``test_cold_save_fast_return.py``) re-patch explicitly.

    *Scalar embed bridge.* Write-path tests historically replace the public
    ``embed()`` seam to model success, outage and partial failure. Production
    reconciliation calls ``embed_many()``; when a test has replaced
    ``embed()``, route the batch through that replacement so the test still
    exercises its intended condition instead of contacting a real Ollama.
    Tests that patch ``embed_many()`` directly override this normally.

    Session scope is safe because the bridge decides per call (it compares
    ``embedder.embed`` against the original at call time) and every test that
    replaces either seam does so through ``monkeypatch``, which restores the
    session value on teardown. No test reloads either module.
    """
    from palinode.core import embedder
    from palinode.indexer import reconcile as reconcile_mod

    original_embed = embedder.embed
    original_embed_many = embedder.embed_many

    def embed_many(texts):
        if embedder.embed is not original_embed:
            return [embedder.embed(text) for text in texts]
        return original_embed_many(texts)

    patcher = pytest.MonkeyPatch()
    patcher.setattr(reconcile_mod, "_embeds_deferred", lambda client: False)
    patcher.setattr(embedder, "embed_many", embed_many)
    try:
        yield
    finally:
        patcher.undo()


class _TestDirs:
    """Fresh, empty directories for tests that never ask for ``tmp_path``.

    ``tmp_path`` is a fixture with its own setup, name sanitising and numbered
    directory bookkeeping; forcing it on every test, most of which never touch
    disk, was a measurable share of the per-test overhead. A test that does not
    request ``tmp_path`` still gets a directory of its own, unique for the
    session and created empty, so the config it sees points nowhere shared.
    """

    def __init__(self, root: pathlib.Path) -> None:
        self._root = root
        self._count = 0

    def fresh(self) -> pathlib.Path:
        self._count += 1
        path = self._root / str(self._count)
        path.mkdir()
        return path


@pytest.fixture(scope="session")
def _test_dirs(tmp_path_factory: pytest.TempPathFactory) -> _TestDirs:
    return _TestDirs(tmp_path_factory.mktemp("test-dirs"))


@pytest.fixture(autouse=True)
def _per_test_isolation(request: pytest.FixtureRequest, _test_dirs, _default_db_path):
    """Isolate one test from the process-wide state the suite shares.

    In order:

    1. **Config singleton.** ``palinode.core.config.config`` is module-level
       state that ~30 fixtures mutate (``config.memory_dir``,
       ``config.git.auto_commit``, …), often restoring it after ``yield``.
       Pytest cannot register that teardown when fixture setup mutates config
       and then raises before ``yield``, which pointed later tests at a deleted
       ``tmp_path`` or left ``git.auto_commit`` off. The snapshot is taken
       before anything else here and restored in ``finally``, so the
       setup-failure leak cannot escape a test. It is a safety net, not a
       licence: a fixture that mutates global state should still use
       ``monkeypatch`` or register a finalizer before its first mutation.
    2. **Environment** in ``_ENV_UNSET_PER_TEST``, unset for the test.
    3. **Full MCP surface.** The shipped default is ``core``, and a core server
       refuses every other tool. Most MCP tests exercise one full-surface
       tool's behaviour, not the surface, so they run on ``full``. A test about
       the surface or the default sets ``PALINODE_MCP_SURFACE`` (which wins over
       the config) or reads a fresh ``Config()``.
    4. **Store paths.** ``config.memory_dir`` and ``config.db_path`` point at
       the test's own directory: ``tmp_path`` when the test (or any fixture it
       uses) asks for it, otherwise a fresh empty directory from
       ``_test_dirs``. The process defaults are the developer's real store
       (``~/palinode``) and database. ``db_path`` is resolved to an absolute
       path when config loads, so a fixture that patches only ``memory_dir``
       does *not* move it; redirecting both per test kills the whole class
       rather than patching offenders one at a time. A test that wants other
       paths overrides these, because its own patch runs afterwards.
    5. **Doctor search roots.** An empty ``config.doctor.search_roots``
       enables the production fallback, which walks the user's entire home
       directory: slow, machine-dependent, and able to discover a developer's
       real databases. It is pinned to the same test directory. A test that
       covers the fallback opts out with
       ``@pytest.mark.doctor_real_search_roots``; keep that marker narrow.
    6. **Ollama backoff.** There is no Ollama under test, so a request that
       reaches the real embedder fails with a connect error and the shared
       client backs off before each retry: about five seconds of sleeping per
       call, for the same refusal. The retries still happen and the circuit
       still opens; only the wait is gone. Patched per test because some
       tests swap the shared client. Tests of the backoff itself build their
       own ``OllamaClient`` with an injected ``sleep``.
    7. **Rate limiter.** The process-wide counters are cleared for the test
       and restored afterwards.
    8. **Default database guard.** See ``_check_default_db_untouched``.
    """
    from palinode.api import rate_limit
    from palinode.core import ollama_client
    from palinode.core.config import config

    snapshot = _snapshot_config(config)
    saved_env: dict[str, str] = {}
    client = saved_sleep = None
    counters = rate_limit._rate_counters
    saved_counters = None
    guard_before = None
    try:
        for name in _ENV_UNSET_PER_TEST:
            if name in os.environ:
                saved_env[name] = os.environ.pop(name)

        config.tool_surface = "full"
        config.mcp_read_only = False

        if "tmp_path" in request.fixturenames:
            test_dir = request.getfixturevalue("tmp_path")
        else:
            test_dir = _test_dirs.fresh()
        config.memory_dir = str(test_dir)
        config.db_path = str(test_dir / ".palinode.db")
        if request.node.get_closest_marker("doctor_real_search_roots") is None:
            config.doctor.search_roots = [str(test_dir)]

        client = ollama_client.get_ollama_client()
        saved_sleep = client._sleep
        client._sleep = _no_backoff_sleep

        saved_counters = counters.copy() if counters else {}
        counters.clear()

        guard_before = _default_db_stamp(request, _default_db_path)
        yield
        _check_default_db_untouched(request, _default_db_path, guard_before)
    finally:
        if saved_counters is not None:
            counters.clear()
            counters.update(saved_counters)
        if client is not None:
            client._sleep = saved_sleep
        os.environ.update(saved_env)
        _restore_config(config, snapshot)


@pytest.fixture
def _isolated_rate_counters() -> dict:
    """The process-wide limiter counters, already cleared for this test."""
    from palinode.api import rate_limit

    return rate_limit._rate_counters


@pytest.fixture(scope="session")
def _default_db_path() -> pathlib.Path | None:
    """The db path the process resolves to before any test patches it."""
    from palinode.core.config import config

    return pathlib.Path(config.db_path) if config.db_path else None


_TESTS_ROOT = pathlib.Path(__file__).resolve().parent

# Suite directories under ``tests/`` where the process default database is the
# subject of the test, not an accident — exempt from the guard below.
#
# ``tests/live/`` drives a *running* server against the memory dir the harness
# just exported as ``PALINODE_DIR``, so ``config.db_path`` resolves to exactly
# the database those tests are supposed to fill. Every live save therefore
# trips a guard whose premise — "touching the resolved default means you forgot
# to redirect" — only holds for suites that run against ``tmp_path``. There is
# nothing to redirect to here: the real directory *is* the fixture. (An exported
# ``PALINODE_DIR`` is now replaced by a sandbox at the top of this file; a
# harness that wants the session to resolve its directory exports
# ``PALINODE_TEST_DIR`` instead.)
#
# Named here rather than shadowed from a ``tests/live/conftest.py`` so the
# exemption sits one screen from the guard it narrows. It should read as
# deliberate, because it is, and it must stay exactly this wide: any other
# suite that finds the guard inconvenient is the offender the guard is for.
_DEFAULT_DB_GUARD_EXEMPT_DIRS = ("live",)

# Exemption per test module path: every test in a module shares the answer,
# so the path is resolved once per module rather than once per test.
_EXEMPT_BY_MODULE: dict[object, bool] = {}


def _exempt_from_default_db_guard(item: pytest.Item) -> bool:
    """True when *item* lives under an exempt suite directory."""
    path = getattr(item, "path", None)
    cached = _EXEMPT_BY_MODULE.get(path)
    if cached is not None:
        return cached
    try:
        relative = item.path.resolve().relative_to(_TESTS_ROOT)
    except (AttributeError, ValueError):
        exempt = False
    else:
        exempt = bool(relative.parts) and relative.parts[0] in _DEFAULT_DB_GUARD_EXEMPT_DIRS
    if path is not None:
        _EXEMPT_BY_MODULE[path] = exempt
    return exempt


def _default_db_stamp(request: pytest.FixtureRequest, default_db: pathlib.Path | None):
    """``(exists, mtime)`` of the default database, or None when unguarded."""
    if default_db is None or _exempt_from_default_db_guard(request.node):
        return None
    try:
        return True, default_db.stat().st_mtime_ns
    except FileNotFoundError:
        return False, 0.0


def _check_default_db_untouched(
    request: pytest.FixtureRequest, default_db: pathlib.Path | None, before
) -> None:
    """Fail the test that opened a store at the *process default* db path.

    ``config.db_path`` is resolved to an **absolute** path when config loads.
    Patching ``config.memory_dir`` afterwards therefore does NOT move it — the
    store still opens wherever the default pointed. A fixture that patches only
    ``memory_dir`` and then invokes anything that opens a store is writing
    somewhere real.

    Where that lands is environment-dependent, which is what made this hard to
    see: on the dev rig it produced a stray ``.palinode.db`` beside the code and
    looked like a cosmetic litter problem, while on a developer machine the same
    code writes into **their actual memory database**. The symptom was reported;
    the mechanism is the same either way.

    Guarding the resolved default rather than the repo root catches both. The
    check is mtime-based because the file usually already exists — absence is
    not the signal, mutation is.

    Scoped away from ``_DEFAULT_DB_GUARD_EXEMPT_DIRS``, where writing the
    resolved default is the whole point of the suite. ``tests/`` and
    ``tests/integration/`` stay guarded; see that constant for why.
    """
    if before is None:
        return
    try:
        after = (True, default_db.stat().st_mtime_ns)
    except FileNotFoundError:
        after = (False, 0.0)
    if after != before:
        pytest.fail(
            f"{request.node.nodeid} wrote to {default_db} — the process "
            "default database. It opened a store without redirecting "
            "`config.db_path`, which is absolute and unaffected by patching "
            "`config.memory_dir`. Patch both:\n"
            "    monkeypatch.setattr(config, 'memory_dir', str(tmp_path))\n"
            "    monkeypatch.setattr(config, 'db_path', str(tmp_path / '.palinode.db'))"
        )


# Modules whose behaviour depends on the host OS, matched against the test
# file's basename. Every item they collect gets the ``platform_sensitive``
# marker, which is what the macOS PR lane selects (``-m platform_sensitive``);
# the full suite still runs on macOS after merge and nightly (main-ci.yml).
#
# Kept here, as globs over file names, rather than as ``pytestmark`` lines
# scattered through ~60 modules: the PR lane's coverage is then reviewable in
# one place, and a new ``test_watcher_*`` or ``*_hook`` module joins it without
# anyone remembering to. A single test elsewhere can opt in with an explicit
# ``@pytest.mark.platform_sensitive``.
_PLATFORM_SENSITIVE_MODULES = (
    # Filesystem events: watchdog's FSEvents backend on macOS, inotify on Linux.
    "test_watcher*.py",
    # Hook scripts run as subprocesses: shell, env, HOME and argv handling.
    "*hook*.py",
    "test_subprocess_argv_form.py",
    # Service definitions and the doctor checks that inspect them (launchd
    # plists on macOS, systemd units on Linux).
    "test_doctor_service_checks.py",
    "test_docker_compose.py",
    "test_deploy_*.py",
    # Path handling: /var -> /private/var, case-insensitive APFS, symlinks,
    # relative-path normalisation, worktree and memory-dir resolution.
    "*path*.py",
    "test_security_toctou_read.py",
    "test_worktree_reconcile.py",
    "test_setup_worktree.py",
    "test_list_read.py",
    "test_git_tools_write_cleanup.py",
    "test_cli_init.py",
    "test_mcp_config_*.py",
    # Modules with explicit ``sys.platform`` / ``platform.system()`` branches.
    "test_cli_mcp_smoke.py",
    "test_doctor_consolidation_last_run.py",
    "test_doctor_consolidation_schedule.py",
    "test_doctor_memory_dir_writable.py",
    "test_doctor_config_drift.py",
)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Tag items from ``_PLATFORM_SENSITIVE_MODULES`` with ``platform_sensitive``."""
    from fnmatch import fnmatch

    marker = pytest.mark.platform_sensitive
    for item in items:
        name = item.path.name
        if any(fnmatch(name, pattern) for pattern in _PLATFORM_SENSITIVE_MODULES):
            item.add_marker(marker)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Make session teardown deterministic w.r.t. palinode's background writers.

    Tests that exercise ``POST /reindex`` or construct a ``PalinodeHandler``
    directly leave a 10 s debounce timer armed. Those daemon timers used to fire
    during pytest's capture teardown (``ValueError: I/O operation on closed
    file``) and, when one was mid-write as the interpreter finalized, took the
    whole run down with ``_enter_buffered_busy`` / SIGABRT — exit 134 *after*
    every test had passed.

    Two steps, in order:

    1. Stop the timers. ``palinode.indexer.watcher`` registers the same call via
       ``atexit``; doing it here as well moves cleanup ahead of pytest's capture
       teardown instead of after it.
    2. Detach palinode's module-level *stream* handlers. They bound
       ``sys.stderr`` at import — i.e. pytest's capture replacement — so any
       straggler (an abandoned ``doctor`` check finishing late, a third-party
       thread) would write into a closed buffer. File handlers stay attached;
       they own a real file, not a captured stream.
    """
    import logging
    import sys

    watcher_mod = sys.modules.get("palinode.indexer.watcher")
    if watcher_mod is not None:
        watcher_mod.shutdown_handlers()

    names = [n for n in logging.root.manager.loggerDict if n.startswith("palinode")]
    for name in [*names, "palinode"]:
        logger = logging.getLogger(name)
        for handler in list(logger.handlers):
            if isinstance(handler, logging.StreamHandler) and not isinstance(
                handler, logging.FileHandler
            ):
                logger.removeHandler(handler)
