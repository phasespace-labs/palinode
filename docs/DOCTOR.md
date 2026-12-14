# `palinode doctor` — diagnostic guide

`palinode doctor` is a read-only diagnostic command that inspects a running Palinode installation and reports silent-misconfiguration bugs that would otherwise look like data loss. It is the tool you reach for when search returns less than you expected, when "save" feels like it didn't stick, or when something used to work and now does not. It is deliberately scoped: doctor *diagnoses*, it almost never *repairs*. The cases where it does repair are explicitly whitelisted and described below — they never touch user data.

The command exists because Palinode's worst failure mode is *silent success*. Every component can report healthy while serving wrong, stale, or orphan data — for example, after a directory rename in which `palinode.config.yaml` and `PALINODE_DIR` drift apart, the watcher can keep writing to a phantom database for hours while the API serves an unrelated empty one. Doctor is the runtime audit that surfaces those drifts before they become incidents.

Three surfaces share one engine:

- **CLI** — `palinode doctor` (with `--json`, `--check`, `--verbose`, `--fix`, `--yes`, `--dry-run` flags)
- **API** — `GET /doctor?fast=true&canary=false`
- **MCP** — `palinode_doctor` (fast subset, sub-500ms) and `palinode_doctor_deep` (full run with network probes, 10–15s)

The CLI is the canonical surface; the API and MCP tools call into the same `palinode.diagnostics` registry. Read-only by default. `--fix` is CLI-only and applies only to the three whitelisted actions described in [The `--fix` whitelist](#the---fix-whitelist).

---

## Quickstart

```bash
palinode doctor                  # text report with ✓ / ⚠ / ✗ markers
palinode doctor --json           # machine-parseable
palinode doctor --verbose        # also print remediation for passing checks
palinode doctor --check db_path_resolvable   # run one check by name
palinode doctor --fix            # apply whitelisted fixes (per-action y/N prompt)
palinode doctor --fix --dry-run  # show what --fix would do, change nothing
palinode doctor --fix --yes      # CI-friendly: apply fixes without prompting
```

Exit code is `0` when no checks failed and `1` when at least one check failed (regardless of severity). See [Exit codes](#exit-codes).

A typical first response to "memory feels broken" is:

```bash
palinode doctor                  # 1. read the diagnosis
palinode doctor --check phantom_db_files --verbose   # 2. zoom in on suspect check
palinode doctor --fix --dry-run  # 3. preview safe fixes if any apply
```

---

## The check catalog

The checks are grouped in six categories. Severity is one of `info`, `warn`, `error`, `critical`; `passed=True` means the check did not detect a problem (a passed `info` check still appears in the report so the operator can see the resolved state).

### Path integrity

Pure-disk checks. Cheap, no network.

| Check | Severity ceiling | Catches |
|---|---|---|
| `memory_dir_exists` | critical | `PALINODE_DIR` points at a missing or non-directory path |
| `memory_dir_writable` | critical | `memory_dir` exists but the running user cannot create files in it |
| `db_path_resolvable` | error | `db_path` parent missing, or the file is not openable as SQLite |
| `db_path_under_memory_dir` | warn | `db_path` resolves outside `memory_dir` (the rename-drift signature) |
| `phantom_db_files` | critical | One or more `.palinode.db` files exist outside the configured path |
| `multiple_palinode_dirs` | warn | `PALINODE_DIR` env var disagrees with the `memory_dir` actually loaded from YAML |

#### `memory_dir_exists`

Verifies `Path(config.memory_dir)` exists and is a directory. Without it nothing else works, so this is the single critical-severity gate. Failure prints the resolved path and the `mkdir -p` command. **Fixable via `--fix`** (creates the directory).

#### `memory_dir_writable`

Verifies the running user can create files in `config.memory_dir`. A directory that exists
but is not writable passes `memory_dir_exists` and then fails every save, which is what a
read-only mount, an ownership mismatch, or a hand-tightened mode all look like.

Checks `os.W_OK | os.X_OK`, because creating a file inside a directory needs search
permission as well as write. Uses `os.access` rather than writing a probe file, matching
`audit_log_writable`; that is advisory and can disagree with a real write, but doctor should
not leave files in your memory directory to answer a question.

When `memory_dir` is absent or is not a directory the check passes with a message saying it
did not apply. `memory_dir_exists` already reports that case and one cause should not
produce two failures. Not fixable via `--fix`.

#### `db_path_resolvable`

Verifies the configured `db_path` is openable by SQLite in read-only mode and that its parent directory exists. Uses `PRAGMA schema_version` to validate the SQLite header, which catches a non-SQLite file masquerading as the DB. Full `PRAGMA integrity_check` is left to deeper future checks because it can be slow on large stores.

When the parent directory is missing the remediation tells you to edit `palinode.config.yaml` rather than auto-creating it — a missing parent is almost always a typo or a stale config, not a fresh-install case.

#### `db_path_under_memory_dir`

Resolves both paths and checks that `db_path` is inside `memory_dir`. This is the most common rename-drift signature: the operator updated `PALINODE_DIR` after a directory move but `db_path` in YAML still points at the old location. The remediation tells you to update `palinode.config.yaml`. Doctor does not move the DB (that is data motion; see [The `--fix` whitelist](#the---fix-whitelist)).

#### `phantom_db_files`

The marquee check. Walks a list of plausible roots looking for any `.palinode.db` files that are *not* the configured path:

- `${memory_dir}`
- `${HOME}`, `${HOME}/palinode`, `${HOME}/palinode-data`
- `/var/lib/palinode`
- A handful of historical paths used during development (these are harmless on systems that don't have them)
- Anything listed under `doctor.search_roots` in `palinode.config.yaml`

Files are filtered by SQLite magic bytes (`SQLite format 3\0`) and deduplicated by inode. For each candidate, doctor opens it read-only and reports its size, `chunks` row count, and mtime. If any non-canonical DB is found, severity is **critical** — a stale process may still be writing to it.

The remediation prints the suggested `mv ${stale_path} ${stale_path}.bak` command. **Doctor never executes the move**, even with `--fix`. Phantom DBs often hold partial writes from a stale watcher; the operator must verify the configured DB has the data they expect before any move.

To pin the search roots on production hosts (or to isolate tests):

```yaml
# palinode.config.yaml
doctor:
  search_roots:
    - /srv/palinode/data
    - /opt/palinode-archive
```

When `doctor.search_roots` is non-empty, **only** the listed paths are searched — the built-in list is bypassed.

#### `multiple_palinode_dirs`

Compares `$PALINODE_DIR` against `config.memory_dir`. Env vars override YAML inside `load_config()`, so editing YAML and forgetting to unset the env var is a common silent footgun. When the env var is unset, the check passes with an info-style message. When set and matches, also passes. When set and differs, warns and tells you exactly which line to edit and which env var to unset.

### Service health

Network checks. Tagged `deep`, so the fast MCP tool and `GET /doctor?fast=true` skip them.

| Check | Severity | Catches |
|---|---|---|
| `api_reachable` | error | `palinode-api` not running, or returns non-200 |
| `api_status_consistent` | error | API `/status` reports chunk count that disagrees with the on-disk DB |
| `watcher_alive` | error | `palinode-watcher` not running |
| `watcher_indexes_correct_db` | critical | Watcher process has stale `PALINODE_DIR` in its env |

#### `api_reachable`

GETs `http://${services.api.host}:${services.api.port}/health` with a 2s timeout. Any exception or non-200 response is an error with the systemd-status command in the remediation.

#### `api_status_consistent`

Compares the API's reported chunk count (`/status.chunks`) against a direct SQLite open of the configured `db_path`. This catches the case where the API is talking to the wrong or an empty database after a path change. Tolerance: the check allows the API count to be greater than the disk count (consolidation legitimately compresses many files into fewer chunks); the reverse is always suspicious.

Fix is by restart, not by data motion: `systemctl --user restart palinode-api`. If the divergence persists, the configured `db_path` itself is wrong — see `phantom_db_files`.

#### `watcher_alive`

On Linux, probes `systemctl is-active` on the **system** manager first and `systemctl --user is-active` second, accepting either shipped unit name — `palinode-watcher.service` (the `deploy/systemd/` default) or `palinode-indexer.service` (the installer's `WATCHER_UNIT_NAME` override, which the check also honours when it is exported) — and names the manager and unit that answered. It falls back to scanning `ps -ef` for a process whose command line contains `palinode.indexer.watcher`, and only suggests installing a unit when no unit is active under either manager. On macOS, only the `ps` scan is available because Palinode does not currently ship a launchd unit.

#### `watcher_indexes_correct_db`

The check that catches the four-hour incident pattern. Reads `/proc/<pid>/environ` for the watcher process and compares its `PALINODE_DIR` against the doctor's currently-resolved value. When they differ, severity is **critical**: the watcher is still writing to the old store and new saves are silently going to a phantom DB.

Remediation: `systemctl --user restart palinode-watcher`. If that does not pick up the new env, the systemd unit's `Environment=` block is stale — compare it with the templates under `deploy/systemd/`.

**macOS limitation.** `/proc` does not exist on macOS, so this check returns `severity=info` with a "not supported on macOS" message. `ps -Eww -p <pid>` exists but requires SIP-relaxed permissions and is not portable across versions. Proper support is planned alongside a launchd unit.

### Config drift

Config-vs-runtime consistency checks. No network. All `fast` except `consolidation_schedule_effective`, which shells out to `crontab` and is therefore `deep`.

| Check | Severity | Catches |
|---|---|---|
| `env_vs_yaml_consistency` | warn | An env var is overriding a non-default YAML value |
| `mcp_config_homes` | warn | Multiple MCP client config files have divergent `palinode` entries |
| `process_env_drift` | warn / info | A running palinode-{api,mcp,watcher} has stale `PALINODE_DIR` |
| `prompts_current` | warn / info | The store's consolidation prompts lag the ones shipped with this release |
| `hooks_current` | warn / info | An installed palinode Claude Code or Codex hook differs from the copy shipped with this release |
| `mcp_tool_surface` | info | Reports the MCP tool surface this install serves (`core` or `full`, and where it was set) and the estimated schema tokens of each, so the session-start cost of `full` is visible |
| `consolidation_targets_tagged` | warn / info | A consolidation target document carries body bullets but no `<!-- fact:id -->` markers, so every pass over it proposes nothing |
| `consolidation_schedule_effective` | warn / info | The cron line runs a `--days N` lookback that differs from the configured one, so the config states a scope no pass actually uses; or the nightly's catch-up bound is tighter than the activity gate's ceiling, which drops notes |
| `consolidation_last_run` | error / warn / info | Consecutive consolidation passes have failed — error at a streak as long as the nightly's catch-up bound (the streak that pushes a watermark past it), warn at two |

#### `env_vs_yaml_consistency`

Re-reads `palinode.config.yaml` directly (without going through `load_config`) and compares each YAML value against the corresponding env-var override:

- `PALINODE_DIR` vs `memory_dir`
- `OLLAMA_URL` vs `embeddings.primary.url`
- `EMBEDDING_MODEL` vs `embeddings.primary.model`

Bare defaults are not flagged — only when YAML *explicitly* sets a non-default value that the env var shadows. The remediation tells you which one is winning (env always wins post-`load_config`) and lists the line to edit or the env var to unset.

#### `mcp_config_homes`

Reuses the canonical-locations walker from `palinode mcp-config --diagnose` to inspect every MCP client config home: `~/.claude.json`, `~/Library/Application Support/Claude/claude_desktop_config.json`, the 3p variant, the integration fallback, the Linux equivalent, project-local `.mcp.json`, and others. For each file present, it extracts the `palinode` server entry and warns when multiple files have entries whose contents disagree.

This is the "I edited the wrong MCP config file" footgun. Two configs both containing palinode entries are not necessarily wrong (a global plus a project-local is a legitimate setup) — the warning fires when the entries *differ*. See `docs/MCP-CONFIG-HOMES.md` for the full canonical-location matrix per client/platform.

#### `process_env_drift`

For every running palinode-{api,mcp,watcher}, reads `/proc/<pid>/environ` (Linux) and compares its `PALINODE_DIR` against the resolved config value. False-positive avoidance is built in:

- One process of a given kind with drift → **warn** (high confidence: rename-and-forgot).
- Two or more of the same kind running → **info**: treated as a deliberate side-by-side setup (test + prod, two memory dirs).
- macOS / Windows / anywhere without `/proc` → **info**, declined with a clear message.

When the API runs the check on itself (`GET /doctor` from inside the API process), it skips its own PID — the API's environ is necessarily what the API sees, so the comparison is meaningless.

#### `prompts_current`

Consolidation prefers the prompts in the **memory store** (`$PALINODE_DIR/specs/prompts/*.md`) over the packaged ones, because they are yours to edit. A store keeps whatever prompt files it was provisioned with, so a release that changes a prompt changes nothing on a store that predates it: the new behaviour ships, and is reachable only where somebody refreshed the files. Nothing else in doctor looks at that.

The check compares the `version:` frontmatter of every packaged prompt against the store's copy of the same filename.

"Packaged" means the prompts inside the install (`palinode/prompts/`), so the check works the same on a `pip install` as in a checkout.

- Warn: a store copy declares an older `version:` than the packaged one ("lags"), declares a different one ("differs from" — a locally bumped or hand-edited prompt), declares none where the packaged one does, or is absent from the store entirely. The message names each file with both versions; the remediation is [`palinode prompt sync`](CLI.md#palinode-prompt-sync), which replaces only the copies you have not edited and reports the rest.
- Info: every versioned prompt matches. The message also states how many packaged prompts declare no `version:` — those cannot be compared, and are reported as uncovered rather than counted as current.
- Info: the store has no `specs/prompts/` at all (a fresh or prompt-less store). The message names the missing path. Consolidation still runs — the runner falls back to the packaged copies — but nothing there is yours to edit until `palinode init` or `palinode prompt sync` provisions it.
- Info: this install has no packaged prompts at all. Only reachable on a damaged install; reinstall palinode. The message names the path it looked for.

Tagged `fast`: a bounded read of a handful of small files, no network.

#### `hooks_current`

`palinode init --hook` copies the Claude Code hook scripts once, and later runs skip them. An install keeps the hook it started with while the server and the packaged hooks move on. Release smokes install the current hook fresh, so they never see the stale copy. It shows up only as recall or capture behaviour that a release was supposed to have fixed.

The check walks the Claude Code settings cascade relative to the current directory (the user file, `$CLAUDE_CONFIG_DIR/settings.json` when `CLAUDE_CONFIG_DIR` is set and `~/.claude/settings.json` otherwise, then `.claude/settings.json` and `.claude/settings.local.json`; run from your home directory with `CLAUDE_CONFIG_DIR` set, `~/.claude/settings.json` too, under the user file's rules), Codex's hook layers (`hooks.json` and `config.toml` under `$CODEX_HOME`, default `~/.codex`, and under `.codex/`), and the project's Cursor `.cursor/hooks.json` and Antigravity `.agents/hooks.json`. It compares every palinode hook script byte-for-byte with the packaged copy, and every palinode registration with what this release writes. Hooks that are not palinode's are ignored. The rules are the ones [`palinode hooks update`](CLI.md#palinode-hooks-update) applies, so the diagnosis and the fix agree.

- Warn: a palinode hook differs from the packaged copy, or is registered but missing. The message names each path with its installed and packaged `palinode-hook-version` stamps; copies from before the stamp existed show as `unstamped`. A copy that matches no palinode release is named as edited. The remediation is `palinode hooks update`, run from the same directory (`--dry-run` first to see the diff), and `--force` for an edited copy.
- Warn: a palinode registration an earlier release wrote needs a repair (async, an unquoted `${CLAUDE_PROJECT_DIR}`, an old timeout, the project form `"${CLAUDE_PROJECT_DIR}"/.claude/hooks/…` in the user settings file), or a registration a newer release added is missing from a file `palinode init` writes. `palinode hooks update` fixes both.
- Warn, fixed by hand: a registration in a form palinode does not write that is async or uses `${CLAUDE_PROJECT_DIR}` unquoted.
- Warn: with `CLAUDE_CONFIG_DIR` set, `$CLAUDE_CONFIG_DIR/settings.json` and `~/.claude/settings.json` both exist and register different palinode hooks. Sessions with the variable read only the first, and sessions without it only the second. The message names both files and the hooks only one of them registers.
- Warn, not fixable by the command: a symlinked hook whose target differs. Refresh the file the link points to.
- Info: every registered palinode hook matches, or none is registered. The message also notes registrations you changed or removed, and ones a newer release added that are missing from a file you put together yourself; `palinode hooks update --force` sets them to what palinode writes.

Tagged `fast`: a few small local reads, no network.

#### `consolidation_targets_tagged`

Consolidation addresses facts by id: the runner harvests only the bullets carrying `<!-- fact:id -->`, and the executor's operations name those ids. A target document whose bullets have no markers is therefore *inert* — the pass collects its daily notes, finds nothing it can address, proposes nothing, and reports `status: success`. On one real store that ran 79 consecutive nightly times against a 449-bullet status document appended entirely by session-end, which never minted markers.

The check reads every `projects/*-status.md`, plus the target of any project a recent daily note mentions (which catches a plain `projects/<slug>.md` target the glob misses), and compares body bullets against markers. Frontmatter is excluded on both counts — a `- project/foo` under `entities:` is YAML, not a fact.

- Warn: a target has body bullets and zero markers. The message names each file with its untagged-bullet count; the remediation is a ready-to-run [`palinode bootstrap-ids --file <path>`](CLI.md#palinode-bootstrap-ids) per file (idempotent, committed with provenance).
- Info: every target either carries markers or has no body bullets yet. One marker is enough — a partially tagged document is normal, since consolidation tags what it rewrites.
- Info: the store has no `projects/` directory, or no target documents in it.

Session-end mints an id on each line it appends, so this fires on stores that predate that fix and on documents built by hand or by an importer that does not mint — not on ongoing use.

Tagged `fast`: one directory glob plus a bounded read of the recent daily notes, no network.

#### `consolidation_schedule_effective`

`palinode.config.yaml` declares the consolidation lookback — `consolidation.lookback_days` for the weekly pass, `consolidation.nightly.lookback_days` for the nightly one. The cron line that runs the pass may also pass `--days N`, and when it does the argument wins: the entry point takes `--days` from its arguments and falls back to the configured value only when it is absent. Nothing announced the override, and on one real host the two disagreed in both directions for months — a nightly declaring 1 running 3, a weekly declaring 7 running 3. The cost is not the scope itself but the reasoning done from the wrong number: a failed nightly was diagnosed against a one-day window it never had.

So the check reports the **effective** lookback whether or not it disagrees. Most of its value is the passing result — "nightly: `--days 1`, matching `consolidation.nightly.lookback_days=1`" is the line that ends the question.

One thing the check does not say by itself, because the number can be the same on both sides: for the **nightly**, `--days N` and `consolidation.nightly.lookback_days` are no longer a window. The nightly selects on a per-project watermark; that number is its catch-up bound (see [OPERATIONS.md](OPERATIONS.md#consolidation-scheduling)). The divergence this check reports is still exactly as worth knowing — a cron line and a config declaring different bounds is the same defect it always was. The check calls the nightly's number a catch-up bound throughout and the weekly's a lookback, matching which one it is.

Separately, the check compares the nightly's *effective* catch-up bound against `consolidation.auto_gate.max_hours_elapsed`. `NightlyConfig.lookback_days`'s own comment says a bound shorter than that ceiling drops notes the gate itself chose to wait on — the gate may legitimately let a pass go that long before firing at its ceiling, and a cold or long-failed watermark older than the bound is clamped with the gap never caught up. This fires even when the cron line and the config agree with each other; agreeing on a bound that is still too tight is a different defect from the mismatch above, and this check is the one place both are visible together.

It looks in `/etc/cron.d/*`, `/etc/crontab`, and `crontab -l` for the invoking user; when doctor is not root it also tries `crontab -l -u root`, so that "I could not see root's crontab" is said rather than assumed. Files in `/etc/cron.d` whose names fall outside run-parts' `[A-Za-z0-9_-]` rule are skipped **because cron skips them** — a `palinode.bak-20260531` sitting in that directory is inert, and reporting its schedule as live would be worse than saying nothing. They are named in the output either way.

- Warn: a line's `--days N` differs from the configured value (the message gives both numbers and states that cron wins); two lines invoke the same pass, so there is no single effective value; a line cannot be read — an unparseable schedule (cron will not run it either), or a non-integer `--days` or a trailing `--days` with no value, which the entry point rejects with exit 2 so no pass runs from that line (the attached `--days=3` form is read as 3); or the nightly's effective catch-up bound is tighter than `consolidation.auto_gate.max_hours_elapsed` (fires even with no cron entry at all, against the configured value).
- Info: the values agree, or the cron line passes no `--days` and the config genuinely governs.
- Info: no consolidation entry found, no readable cron source, or not Linux. Each names what it looked at and why it came up empty. **Never a failure** — a check that fails on every laptop is a check nobody reads on the host where it matters.

It reports only. It never edits a cron file or the config: which side should move is a judgement about what the weekly pass is *for*, and doctor does not have it. The schedule expression is printed but never compared against `consolidation.schedule`, because the crontab is an upper bound and the activity gate decides whether a tick does any work (see [OPERATIONS.md](OPERATIONS.md#consolidation-scheduling)) — flagging a difference there would fire on every host following the documented advice.

Tagged `deep`: a handful of small file reads plus a `crontab` subprocess.

#### `consolidation_last_run`

`consolidation_schedule_effective` says what should run; this one says whether it did. Every real consolidation pass — cron, `palinode consolidate`, `POST /consolidate` — appends its outcome to the activity gate's state file (`<memory_dir>/.palinode/consolidation-state.json`, under `runs`): start and finish time, mode, the runner's status (`success`, `partial`, `no_new_notes`, `no notes found`, or `error` when the pass raised), the failed project ids, and the lookback it ran. The check reads that history and reports, per mode, the last run and the number of **consecutive failed passes**, derived by walking back from the newest record to the last success — never a stored counter, so a hand-edited file cannot put the count and the history out of step.

The count is the number that matters, and what it costs changed when the nightly's window became a per-project watermark. A failed nightly no longer advances the mark, so its notes are selected again on the next run: the first failures cost delay, not notes. What a streak eventually costs is the **catch-up bound** — *B* days, `consolidation.nightly.lookback_days` or the `--days N` the pass actually ran — because once a project's mark is older than *B* the floor clamps it and the notes in the gap leave the nightly's view. The weekly does not catch them either: its own window (3 days by default, Sundays in the shipped crontab) reaches back only a few days from its own run. Before this check the only thing that said a nightly failed was the cron log; one real partial (the model's reply cut off at the token cap) was found by someone reading it by hand.

So the nightly has two thresholds from two different arguments: the error is the streak that actually drops notes (*B*), and the warn is fixed at two, because a nightly that has failed twice needs looking at whether the bound is 3 days or 30. On the shipped default (*B* = 7) that is warn at two, error at seven; a host that pins `--days 1` gets an error on the first failure, which is the truthful answer for a bound that thin.

- Error: a nightly streak as long as its catch-up bound, or three or more consecutive failed weekly passes.
- Warn: two consecutive failed nightly or weekly passes. For the nightly the message says what is *not* yet lost and how much catch-up is left. `partial` and `error` are failures; the idle statuses are not (a pass that selected nothing left nothing behind), and a `--dry-run` is never recorded, since a dry-run "success" would reset a real streak.
- Info: the last pass succeeded, or the streak is below the warn threshold. The message still carries the facts — last run's status, time, `--days`, failed projects or the exception — plus when the last successful pass of each mode started, in hours, against its cadence. A store whose state file predates outcome records reports the gate's clock instead (the last successful start it knows of) and says outcomes are kept from this release on.
- Info: no state file, or one that cannot be read or parsed. Names the path and the reason. **Never a failure** — on a laptop that consolidates by hand the absence is expected, and the message says so when no palinode cron is shipped for the platform.

The remediation names where to read the cause (the runner logs it: `finish_reason=length` for the token cap, an open circuit for an unreachable endpoint, a prose-only reply) and the hand-run that recovers the missed days; an on-demand pass records its outcome too, so a success resets the streak. The cron log itself is not read — palinode does not know where the crontab redirected it.

Tagged `fast`: one small JSON read.

### Index sanity

| Check | Severity | Catches |
|---|---|---|
| `chunks_match_md_count` | warn (error if ratio < 0.5) | Partial reindex, fresh empty DB, or watcher stopped early |
| `db_size_sanity` | warn | DB has shrunk by >50% since last doctor run (the phantom-empty-DB signature) |
| `reindex_in_progress` | info / warn | A reindex is currently running (or appears stuck) |
| `projection_current` | warn | Indexed chunks still derived under an older current-text projection (or none) — retired facts can still rank |

#### `chunks_match_md_count`

Counts `*.md` files under `memory_dir` and compares to the `chunks` row count in the configured DB. Consolidation legitimately compresses many files into fewer chunks, so the check tolerates `chunks > 0` even with a low ratio. Below 0.5 the severity escalates to error.

The remediation tells you to confirm no reindex is currently running (via `reindex_in_progress`) before running `palinode reindex` — otherwise two reindexes can race.

#### `db_size_sanity`

Maintains an append-only baseline log at `${memory_dir}/.palinode/db_size.log`, one line per doctor run:

```
<ISO-8601-UTC-timestamp> <size-bytes> <chunks-count>
```

On first run, records a baseline and passes. On subsequent runs, warns if the current DB size is less than 50% of the most recent recorded size — the "phantom empty DB" signature where a fresh zero-byte DB silently replaced the real one. Best-effort: a log-write failure does not break the check.

If the warning fires after a deliberate consolidation that legitimately shrank the DB, simply truncate the log (`> $memory_dir/.palinode/db_size.log`) and re-run doctor to record a new baseline.

#### `reindex_in_progress`

Queries the API's `/status` endpoint and reports whether a reindex is running. Severity is `info` for both "idle" and "running"; it only escalates to `warn` when a reindex has been running for more than 30 minutes (likely stuck). When the API is unreachable, the check degrades gracefully to "unknown" rather than reporting a false alarm.

This check is also load-bearing as context for `chunks_match_md_count`: a low chunk count during an active reindex is normal, not a fault.

#### `projection_current`

The indexer derives each chunk's search text through a versioned current-text projection that removes the consolidation executor's retirement tombstones (`~~old~~ [superseded …]` / `[RETRACTED …]`) before FTS5 and the embedder see it, and stamps the row with the `PROJECTION_VERSION` it used. This check opens the DB read-only and counts chunks whose stamp is missing or older. Tagged `fast`.

- Pass: every indexed chunk is on the current projection version (or the store is empty / not yet initialised). The count is reported.
- Warn: some chunks are behind — a store indexed before the projection existed, or before a rules change. Those chunks still carry retired wording in the keyword and vector index, so an old assertion can rank beside its successor. Reconcile re-derives them as their files are visited (a save, the watcher, `palinode reindex`), so the number is migration progress; a chunk whose stored text already equals its projection is stamped in place without re-embedding. A schema without the column at all (the API has not started since the upgrade) reports every chunk behind.

Remediation: `palinode reindex` finishes the migration in one pass. If the embedder is cold, rows are re-derived keyword-searchable first and re-embedded on the next warm pass — the same deferral the save path reports.

### Disk and backup

| Check | Severity | Catches |
|---|---|---|
| `git_commit_ready` | warn | `git.auto_commit` is on but `memory_dir` is not a git repo, or no commit identity resolves there — every save reports `git_committed: false` |
| `git_remote_health` | warn | Memory store has no offsite backup, or unpushed drift > 50 commits |
| `store_tree_clean` | warn | More than 10 modified or untracked files in `memory_dir` — a writer is skipping its commit |
| `audit_log_writable` | warn | `audit.log_path` is relative (logs scatter across cwds) or unwritable |

#### `git_commit_ready`

Read-only probe of the auto-commit precondition: `git -C ${memory_dir} rev-parse --is-inside-work-tree` plus `git var GIT_COMMITTER_IDENT` (the same identity predicate `git commit` applies, so it honours `user.useConfigOnly` and the hostname-derived fallback). Tagged `fast`.

- Pass: `memory_dir` is a git repository and a committer identity resolves.
- Warn: `git.auto_commit` is enabled but `memory_dir` was never `git init`-ed, or no identity resolves (git would fail with `Author identity unknown`). In both cases the file lands on disk but the git-persistence guarantee is silently not in force — the save response carries `git_committed: false` with the reason in `git_error`.
- Info: `git.auto_commit` is disabled — nothing to check.

#### `git_remote_health`

Runs `git -C ${memory_dir} ls-remote origin HEAD` with an 8s timeout. Tagged `deep` because it makes network calls.

- Pass: remote reachable; reports unpushed commit count.
- Warn: remote unreachable (DNS, SSH key, URL, transient network) or unpushed count > 50.
- Info: `memory_dir` is not a git repo, or has no remote configured. This is not a failure — offline-only stores are valid — but the check surfaces the absence of an offsite backup channel as a forward-looking risk.

#### `store_tree_clean`

Runs `git -C ${memory_dir} status --porcelain --untracked-files=all` and counts modified and untracked files. Tagged `fast` (local, no network).

- Pass: the tree is clean, or has at most 10 uncommitted files (an operator's in-progress config edit is not drift). The count is reported either way.
- Warn: more than 10 uncommitted files. Every store write is supposed to commit with provenance, so a growing count means some writer is skipping its commit. `git status` stops being a "what changed" signal, and a `git checkout` or `git stash` would discard the drift.
- Info: `memory_dir` is not a git repository, or git is unavailable.

The complement to `git_remote_health`, which counts unpushed *commits* and says nothing about uncommitted *files*. The case that motivated it: the deferred description backfill wrote frontmatter without committing for two weeks, 572 files, on a store whose doctor was otherwise green.

To commit an existing backlog in one step on a live store:

```bash
git -C "$PALINODE_DIR" add -A -- people projects decisions insights research inbox daily
git -C "$PALINODE_DIR" commit -m "palinode: commit uncommitted store writes"
```

Then re-run doctor. If the count climbs again, find the writer: every store write must go through `palinode.core.git_tools`.

#### `audit_log_writable`

When `audit.enabled=true`, validates that `audit.log_path` is absolute and that its parent directory is writable. The default value (`.audit/mcp-calls.jsonl`) is *relative*, which means every directory `palinode` is invoked from gets its own log file — a silent-misconfiguration footgun. The check warns until the path is made absolute.

**Fixable via `--fix`** (creates the parent directory when the path is relative-and-anchorable under `memory_dir`; never creates the log file itself, never edits `palinode.config.yaml`).

### Forward-looking

| Check | Severity | Catches |
|---|---|---|
| `claude_md_palinode_block` | warn | Neither the global nor any project `CLAUDE.md` or `.claude/CLAUDE.md` has a `## Memory (Palinode)` block |

#### `claude_md_palinode_block`

Walks `~/.claude/CLAUDE.md` (the global Claude Code config) and, in cwd and each of its ancestors up to `$HOME`, the two files Claude Code reads for a project: `CLAUDE.md` and `.claude/CLAUDE.md`, which is where `palinode init` writes the block. A passing result names the files it found the block in. Warns when *none* of them carry the `## Memory (Palinode)` block heading (`palinode init` and `doctor --fix` share one detector for this — see below — so a file that merely mentions "palinode" in prose does not pass).

Rationale: this is the #1 install-day footgun for self-hosted users. The MCP tools register and work fine, but the LLM never reaches for them at session boundaries unless told to. A passing palinode install with no CLAUDE.md block is technically correct and operationally invisible.

**Fixable via `--fix`** (appends a Memory (Palinode) block to an *existing* `CLAUDE.md` in cwd — never creates the file from scratch; that file is user-owned).

---

## The `--fix` whitelist

`--fix` is a deliberately narrow surface. Doctor is reached for *while degraded reasoning is happening*, and any data-touching action under that condition is unsafe. The whitelist is locked at three actions, all of which create directories or append to files; none move user data.

### What `--fix` CAN do

| Check | Action |
|---|---|
| `memory_dir_exists` | Create the configured `memory_dir` (with parents) when it is missing. |
| `audit_log_writable` | When `audit.log_path` is relative and missing, create its parent directory anchored under `memory_dir`. Never creates the log file itself — the audit subsystem owns that. |
| `claude_md_palinode_block` | Append a Memory (Palinode) block to an *existing* `CLAUDE.md` in the current directory. Never creates `CLAUDE.md` from nothing. Idempotent — declines if a `Memory (Palinode)` header already exists. |

### What `--fix` CANNOT do

It cannot:

- Move or delete `.palinode.db` files (including phantom ones). Phantom DBs may contain partial writes from a stale watcher; the operator must inspect them first. The remediation prints a suggested `mv … .bak` command but doctor never executes it.
- Edit `palinode.config.yaml`, `.mcp.json`, or any client MCP config file. Editing user config from a degraded state is exactly the wrong move.
- Restart `palinode-api`, `palinode-watcher`, or any other service. Process lifecycle belongs to systemd / launchd / the operator.
- Run `palinode reindex` or `palinode rebuild-fts`. These are heavy operations that should be invoked deliberately.

The principle is conservative-by-default: doctor's worst-case output is a verbose "everything is fine," not "I fixed something invisibly."

### `--fix` flow

```bash
palinode doctor --fix
```

For each failed check:

- **No fix registered** → prints the manual remediation and continues.
- **Fix registered** → prints the fix's verb-phrase and prompts `Apply fix? [y/N]`. Default-decline on EOF or empty input.
- **`--yes`** → apply without prompting (CI-friendly).
- **`--dry-run`** → print what *would* be done; change nothing.

Fix exceptions are caught and reported (a buggy fix never crashes doctor). After `--fix` runs, doctor exits based on the *original* check results — re-run `palinode doctor` to confirm the fixes took effect. This is intentional: re-running expensive deep checks automatically would be a footgun.

### `--json` and `--fix` together

`--fix` is suppressed in `--json` mode (interactive prompts conflict with structured output). A note is printed to stderr and the JSON is emitted normally.

---

## MCP tools

Two tools are registered. The names disambiguate intent so the LLM picks correctly without reading argument descriptions.

### `palinode_doctor` (fast)

Calls `GET /doctor?fast=true`. Runs only checks tagged `fast`: pure filesystem, pure SQLite, no network probes, no canary writes. Target: under 500ms. Use this when the user asks "what's wrong with palinode?" or "why isn't search returning anything?" — almost every silent-misconfiguration bug is detectable from disk state alone.

### `palinode_doctor_deep`

Calls `GET /doctor?canary=true` (full run, network probes included). Takes 10–15s in the steady state. Use this when:

- The fast subset reports unclear results.
- You need to verify the API and watcher are actually responding, not just configured correctly.
- You are about to claim "everything's fine" and want to back the claim with the full surface.

Both tools are read-only. `--fix` is never available via MCP — fixes are CLI-only by design.

### When the LLM should call which

A reasonable default: try `palinode_doctor` first; escalate to `palinode_doctor_deep` only when the fast result is ambiguous or the user explicitly asks for a full check. Calling `_deep` reflexively burns ~10s on every "is it working?" question; calling `fast` first respects the user's time and catches the great majority of failures.

---

## Common failure modes and how doctor catches them

These are the recurring incident shapes that motivated each check. Names are anonymized; each is a real pattern.

### After a directory rename: phantom-DB drift

**Shape.** An operator renamed the data directory and updated `PALINODE_DIR`, but `db_path` in `palinode.config.yaml` still pointed at the old location. The watcher restarted and silently auto-created a fresh empty DB at the renamed-away path. The real DB sat untouched at the old path. The API connected to whichever DB the runtime resolved first; search returned partial or empty results for hours.

**Which checks catch it.**

- `db_path_under_memory_dir` — warns immediately: `db_path` resolves outside `memory_dir`.
- `phantom_db_files` — critical: surfaces every `.palinode.db` not at the configured path, with size and chunk count for each.
- `watcher_indexes_correct_db` — critical: surfaces a watcher whose process env disagrees with the resolved config.
- `multiple_palinode_dirs` — warn: `PALINODE_DIR` env vs YAML `memory_dir` mismatch.

**Resolution.** Inspect each phantom DB (`palinode doctor --check phantom_db_files --verbose`), confirm the configured DB has the data you expect, then `mv ${stale} ${stale}.bak`. Edit `palinode.config.yaml` so `db_path` is under `memory_dir`. Restart the watcher.

### The "0 chunks" alarm

**Shape.** Post-deploy, `/health` reported `chunks=0` while the on-disk DB clearly had thousands of rows. The endpoint was correct in that it was reading *some* DB; it just wasn't the configured one.

**Which checks catch it.**

- `api_status_consistent` — error: compares `/status.chunks` against a direct SQLite open of `config.db_path`.
- `chunks_match_md_count` — warn or error depending on ratio: catches "fresh empty DB" against a non-empty `memory_dir`.
- `db_size_sanity` — warn: catches the DB-size cliff between baseline and current.

**Resolution.** Restart `palinode-api` if the running process has stale `db_path`. If that does not resolve it, the configured `db_path` itself is wrong — fall through to the phantom-DB workflow above.

### "MCP edits had no effect"

**Shape.** Operator edits `~/.claude.json` to add or fix a `palinode` server entry. Restarts Claude Desktop. Nothing changes. Eventually discovers Claude Desktop on macOS reads `~/Library/Application Support/Claude/claude_desktop_config.json`, not `~/.claude.json`.

**Which checks catch it.**

- `mcp_config_homes` — warn: lists every config file with a palinode entry and notes when entries diverge.

**Resolution.** `palinode mcp-config --diagnose` for the full table. Edit the file your client actually reads (see `docs/MCP-CONFIG-HOMES.md` for the canonical location per client/platform). Consider removing stale entries from the other files.

### "Tools work but the LLM never uses them"

**Shape.** `palinode_search` and `palinode_save` are registered and respond correctly when invoked manually, but the LLM never calls them at session boundaries. Memory feels absent without ever failing.

**Which checks catch it.**

- `claude_md_palinode_block` — warn: neither the global `~/.claude/CLAUDE.md` nor any project `CLAUDE.md` or `.claude/CLAUDE.md` in scope has a `## Memory (Palinode)` block.

**Resolution.** `palinode init` scaffolds the Memory (Palinode) block; `palinode doctor --fix` appends it to an existing `CLAUDE.md`. The block tells the LLM to call `palinode_search` at session start, `palinode_save` at milestones, and `palinode_session_end` before `/clear`.

---

## Output formats

### Text (default)

```
Palinode Diagnostics

  ✓ memory_dir_exists: Memory directory exists: /home/user/palinode-data
  ✓ db_path_resolvable: db_path is openable as SQLite (read-only)
  ⚠ db_path_under_memory_dir: db_path is outside memory_dir
      Update db_path in palinode.config.yaml to a path inside memory_dir,
      then restart palinode-api.
  ✗ phantom_db_files: 1 stale .palinode.db file outside configured path
      Move or back up these files. The watcher or a stale process may
      have written to one of them with stale env. Verify the configured
      DB at /home/user/palinode-data/.palinode.db contains the data you
      expect, then `mv /home/user/old-data/.palinode.db
      /home/user/old-data/.palinode.db.bak`. Never delete without backup.
  ...

Diagnosis: Critical issues detected.
```

Markers: `✓` green (passed), `⚠` yellow (warn), `✗` red (error/critical), `ⓘ` blue (info). Color is suppressed when stdout is not a TTY (piped, CI). Remediation prints for any failed check; `--verbose` also shows it for passing checks.

### `--json`

The JSON body is a flat array of check-result objects:

```json
[
  {
    "name": "phantom_db_files",
    "severity": "critical",
    "passed": false,
    "message": "1 stale .palinode.db file(s) outside configured path",
    "remediation": "Move or back up these files. ..."
  },
  {
    "name": "memory_dir_exists",
    "severity": "critical",
    "passed": true,
    "message": "Memory directory exists: /home/user/palinode-data",
    "remediation": null
  }
]
```

The schema is intentionally minimal and stable. `severity` is one of `info|warn|error|critical`.

### `GET /doctor`

The API endpoint wraps the same array in a summary envelope:

```json
{
  "results": [
    { "name": "...", "severity": "...", "passed": true, "message": "...", "remediation": null }
  ],
  "summary": {
    "total": 18,
    "passed": 17,
    "failed": 1
  },
  "params": {
    "fast": false,
    "canary": false
  }
}
```

Query params:

- `fast=true` — run only checks tagged `fast`. Skips network probes. Target: sub-500ms.
- `canary=false` — accepted for forward-compatibility with deep canary-write checks; currently a no-op pass-through.

Default: full run, no canary writes.

---

## Configuration

### YAML

```yaml
# palinode.config.yaml
doctor:
  search_roots:
    - /srv/palinode/data
    - /opt/palinode-archive
```

`doctor.search_roots` extends — actually, *replaces* — the built-in plausible roots that `phantom_db_files` walks. When the list is empty (the default), the built-in roots are used. When non-empty, **only** the listed paths are searched. This lets production deployments pin the exact set of roots and lets tests isolate themselves to `tmp_path` directories.

### Environment variables

Doctor reads the same env vars the rest of Palinode honors (`PALINODE_DIR`, `OLLAMA_URL`, `EMBEDDING_MODEL`). It does not introduce its own. The `env_vs_yaml_consistency` check inspects the relationship between the env-var values and the YAML values; it does not consume any new variable.

### State files

| Path | Purpose |
|---|---|
| `${memory_dir}/.palinode/db_size.log` | Append-only baseline for `db_size_sanity`. One line per doctor run: `<UTC-ISO-8601> <size-bytes> <chunk-count>`. Truncate to reset the baseline. |

---

## Exit codes

| Code | Meaning |
|---|---|
| `0` | All checks passed (or `--fix` succeeded for every fixable failure). |
| `1` | At least one check failed, or `--fix` declined a prompt. |

The CLI uses two codes — pass or fail — rather than splitting `warn` and `error` into separate exit codes. Severity is in the JSON body for scripts that need finer granularity. CI scripts that want to gate on warnings can parse the JSON for `severity == "warn"` rather than relying on exit code alone:

```bash
palinode doctor --json | jq -e '.[] | select(.passed == false)' >/dev/null && echo "issues" || echo "clean"
```

`--fix` does not re-run checks after applying fixes; the post-fix exit code reflects the original results. Run `palinode doctor` a second time to confirm the fixes took.

---

## Related documentation

- `docs/HOW-MEMORY-WORKS.md` — what doctor is checking against.
- `docs/MCP-CONFIG-HOMES.md` — the canonical-location matrix that feeds `mcp_config_homes`.
- `docs/DEPLOYMENT-GUIDE.md` — when to run doctor in the deploy lifecycle.
- `docs/QUICKSTART.md` — first-install verification with `palinode doctor`.
- `palinode doctor` is intended to be the operator-facing surface; this guide stays focused on behavior rather than internal implementation history.

---

## `palinode lint` — memory health linter

`palinode lint` is a companion to `doctor` focused on *memory content* rather than infrastructure. It scans `PALINODE_DIR` for structural problems:

- Missing frontmatter fields (`id`, `type`, `category`)
- Orphaned files (no entity refs and not referenced by others)
- Stale active files (not updated in 90+ days)
- Potential heuristic contradictions (multiple active files for the same entity slug)
- Missing `entities:` lists and `description:` fields
- Core file count (warn if > 10)
- Wiki drift (frontmatter entities vs body `[[wikilinks]]`)
- Relative dates ("yesterday", "last Tuesday") that will rot, each with the absolute date it resolves to — or `unresolvable` and why

```bash
palinode lint               # text report (default)
palinode lint --format json # machine-parseable
```

### Deep contradiction check (`--deep-contradictions`)

The default lint contradiction check is heuristic (same-slug active files). For semantic contradiction detection — an old Decision says X but a new one says NOT X — use the opt-in flag:

```bash
palinode lint --deep-contradictions
```

This flag:

1. Collects all `type: Decision` memories.
2. Embeds each body via the configured embedding backend.
3. For pairs that share at least one `entities:` entry and have cosine similarity above the threshold (default 0.75), sends both bodies to the configured LLM endpoint.
4. The LLM classifies each pair as `CONTRADICTION`, `AGREEMENT`, or `UNRELATED`; only contradictions are surfaced as findings.

Tuning flags:

| Flag | Default | Description |
|---|---|---|
| `--similarity-threshold` | `0.75` | Cosine similarity floor for candidate pairs (0–1). Lower = more candidates. |
| `--max-llm-calls` | `50` | Hard cap on LLM calls per run. Top pairs by similarity are evaluated first. |

The default `palinode lint` (no flag) makes **no LLM calls**. The LLM endpoint used is `consolidation.llm_url` / `consolidation.llm_model` from `palinode.config.yaml`.
