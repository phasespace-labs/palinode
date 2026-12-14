# Changelog

All notable changes to Palinode. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## Unreleased

### Added

### Changed

### Fixed

### Removed

### Security

## [0.28.0] — 2026-12-14

**Compatibility:** a fresh install, and any MCP server that sets no `tool_surface`, now serves the 12 core tools instead of all 40, and the core surface is enforced: a tool outside it is refused even when a client calls it by name, with an error naming `PALINODE_MCP_SURFACE=full`. Set `PALINODE_MCP_SURFACE=full` or `tool_surface: full` for every tool, or use the `palinode` CLI; Claude Code, Codex and other clients that only call listed tools are unaffected. A client can narrow its surface with `X-Palinode-Surface: core` but never widen it. The MCP `palinode_save` schema no longer lists `sources` or `claims`; a client with an older cached schema that still sends them keeps working, and REST `/save` and the CLI keep both. A save, session-end or handoff import holding a credential value is refused with HTTP 400 and nothing is written, for older clients too, because the check runs in the API; an automatic capture has the value replaced by `[credential removed: <kind>]`. Per-prompt recall leaves out an unlinked record that is global or another project's; tag it to the project, or link it with `contradicts` or `superseded_by`, to have it shown. The session-start hook injects the `text` that `/context/prime` returns; against an older API, which sends none, it renders the core memories as before. **Upgrading:** run `palinode hooks update`, and run it from `$HOME` as well for a user-level install: the session-start, user-prompt, Cursor and Antigravity hooks change in this release. The OpenClaw plugin moves to 0.28.0.

**The session starts where the last one ended, for less.** Session start now carries what the last session left behind: the server renders recent snapshots, decisions, core memories and projects into one text, every hook and plugin injects it within a per-client budget, and the checkout's live git state follows it. Per-prompt recall is compact, MCP clients load 12 core tools by default instead of 40, and search spends one slot per file. Bots get a read-only MCP mode, and saves refuse credential values.

### Added

- **Session start shows the checkout's live git state.** After `/clear` or at startup, the session-start hook adds a short block after the memory text: the branch line (`git status -sb`), how many tracked files have uncommitted changes, and the last three commits, from the directory the session runs in (a worktree reports its own branch). It is read locally, never sent to the server, labelled as live state rather than memory, and its size is taken out of the budget the server packs to. No memory text means no block. `PALINODE_HOOK_GIT_STATE=0` turns it off. The latest snapshots and decisions already arrive through the server-rendered text, so this completes the resume block.
- **`palinode_list` can list newest first.** `palinode_list`, `GET /list` and `palinode list` take `sort` (`recent`: newest first by `last_updated`, else `created_at`; undated records last; ties broken by path), `since_days` (search's date window over the same stamp; undated records are left out and counted) and `name`, a file-name glob. The MCP and CLI text rows now show each file's `last_updated` date. Recall finds the newest hand-saved snapshot with `name: "*-snapshot-*", sort: "recent"` and the newest session-end note with `name: "session-end-*", sort: "recent"`; neither returns a compaction checkpoint. The default order is unchanged.
- **A client can narrow the tool surface for itself.** An HTTP client may send `X-Palinode-Surface: core` to be served the core tools by a `full` server. A repo that wants fewer schemas sets it in that repo's MCP config. A client can only narrow: a request for `full` on a core server is ignored, because the surface is enforced. `palinode doctor` gains `mcp_tool_surface`, which reports the configured surface and the estimated schema tokens of `core` and `full`, and `palinode_status` shows the surface in use.
- **Read-only MCP mode for bots.** `PALINODE_MCP_READ_ONLY=1` (or `mcp_read_only: true`) makes an MCP server list only the tools annotated read-only, which change no memory, and refuse every other tool even when a client calls it by name. The connection instructions tell the agent it cannot save, and `palinode_status` reports `MCP mode: read-only`. Read tools that only log a delivery, such as `palinode_session_init`, stay available. A malformed value turns the mode on, not off. `PALINODE_MCP_CLIENT_TOKEN` (or `_FILE`) gives one HTTP MCP instance its own token for `/mcp/`, and the process keeps `PALINODE_API_TOKEN` for its own API calls. A bot holding only that token cannot open a read-write instance or call the REST API. `docs/AGENTS-AND-BOTS.md` now recommends a read-only instance for bots and keeps the facade pattern for a reviewed subset of records.
- **Setup guide for agents and bots without hooks** (`docs/AGENTS-AND-BOTS.md`). Covers connecting a hosted chat bot over streamable HTTP with a bearer token and a pinned project, narrowing the advertised tools, a read-only facade pattern for public-facing bots, a copy-paste system-prompt block, OpenClaw over MCP (the plugin is now optional), and Hermes Agent, which does not pass MCP server instructions to its model.
- **Session start shows where the last session left off.** `POST /context/prime` now returns `text`, the session-start text the server renders from the whole digest: recent snapshots, core memories, projects, recent decisions and open action items, each a one-line pointer under the memory-is-data frame. The session-start hook (Claude Code, Codex, Cursor, Antigravity) and the Pi and Cline plugins inject it unchanged. Before, they rebuilt only the core memories and dropped the rest the server had selected. An empty digest injects nothing.
- **Per-client session-start budgets.** `/context/prime` takes `client` and `max_chars`. `context.injection_by_client` sets a budget per client name, and a caller's `max_chars` can lower it but never raise it, so the server packs rows to the size the client accepts instead of the client cutting a row in half. The hook sends `claude-code`, `codex`, `cursor` or `agy` (override with `PALINODE_HOOK_CLIENT`) and its `PALINODE_HOOK_INJECT_MAX_CHARS`.

### Changed

- **Per-prompt recall is compact, with a 1,800-char budget.** A `prompt: true` resolve (the user-prompt hook's, and the Pi and Cline plugin core's) is rendered compactly. Each standing answer keeps its row, qualifiers, lineage, declared support, any contested unlinked discovery, and the plain unlinked records tagged to the session's own project (up to three, as before). The text leaves out unlinked records that are global or another project's, the `+N more unlinked` pointer, the `why:` and `revision:` lines, and the `Retrieval:` line when anything was delivered. The structured result still carries all of it, and an explicit `palinode_resolve` or `palinode search … --resolve full` shows it in the text. The hook's `PALINODE_HOOK_RECALL_MAX_CHARS` default drops from 3000 to 1800, and the server packs to it. **Compatibility:** an unlinked record that is global or another project's no longer reaches the per-prompt text; tag it to the project, or link it with `contradicts` or `superseded_by`, to have it shown.
- **Smaller `palinode_save` and `palinode_search` MCP schemas.** The MCP `palinode_save` schema no longer advertises `sources` or `claims`, whose nested schema loaded in every session that loads the save tool. REST `/save`, the CLI (`--cite`, `--claim`) and the OpenClaw plugin keep both, and `palinode blame --claims` reads them back. `docs/PARITY.md` records the exception. The two tools' descriptions are also shorter, with the same rules: `type` or `ps=true`, the check before retrying a timed-out save, and the `core` restriction. Estimated schema tokens fall from about 4,220 to 3,710 on the core surface and from about 12,130 to 11,620 on the full surface; `palinode doctor` reports the figure under `mcp_tool_surface`. **Compatibility:** an MCP client using an older cached schema that still sends `sources` or `claims` keeps working, because the server forwards them to the save as before.
- **`core` is the default MCP tool surface.** A fresh install, and any server that sets no `tool_surface`, now serves the 12 core tools instead of all 40, which cuts the tool schemas a client loads at session start from about 12k tokens to about 4k (estimated). **Compatibility:** a fresh install sees 12 tools. Set `PALINODE_MCP_SURFACE=full` or `tool_surface: full` for every tool, or use the `palinode` CLI; since core is enforced, a tool outside it is refused rather than hidden.
- **The core tool surface is enforced.** An MCP server on `tool_surface: core` (or `PALINODE_MCP_SURFACE=core`) now refuses any tool outside the core set, even one a client calls by name, with an error naming `PALINODE_MCP_SURFACE=full` and the CLI. Before, core only hid those tools from `tools/list` and still ran them. **Compatibility:** a custom client that calls a full-surface tool by name on a core server now gets that error. Point it at a full-surface instance, or use the `palinode` CLI. Claude Code, Codex and other clients that only call listed tools are unaffected. A client may narrow its surface but never widen it.
- **Search returns one hit per file.** A file with several matching sections used to come back as several hits, each taking a slot and costing tokens at session start and in per-prompt recall. Each file is now delivered once, as its best-matching section with that section's score, and `limit` counts files, so a limit of 5 returns 5 distinct files when that many match. The other sections are folded into the hit: `more_sections` says how many and `more_section_headings` names them, and the MCP and CLI text show `[+2 more sections: …]`. Both keys are absent when nothing was folded, so existing clients are unaffected. This applies on every surface and to the empty-query recency listing. A daily note's entries fold by the project each names, since isolation judges them that way. `search.max_chunks_per_file` keeps its meaning (`0` lifts the bound), but sections past it are no longer backfilled into a short slate. On the relevance rig (keyword arm, 62 questions, top-k 5), repeat slots for one file fell from 2/200 to 0/198, with relevant-hit recall (46/48) and top-1 (32/48) unchanged.
- **The OpenClaw plugin injects the server's session-start text.** On turn 1, after compaction and on the periodic fallback, the plugin now calls `POST /context/prime` with its workspace directory, session id, `client: "openclaw"` and its core budget as `max_chars` (kept inside the profile's `totalBudget`), and injects `text` unchanged inside `<palinode-memory>`. That brings recent snapshots, projects, recent decisions and open action items alongside core memories. An empty `text` injects nothing. Only an older server, one that sends no `text` or has no prime endpoint, gets the previous `/list?core_only=true` rendering; a failed or refused prime injects no core memory. Mid-turn `summary` and `full` modes still read core files through `/list`.

### Fixed

- **The watcher's description backfill works on a token-protected API.** The file watcher's `POST /generate-summaries` calls (the debounced summary trigger and the deferred-description retry) sent no bearer token. The API's bearer middleware has no loopback exemption, so with `PALINODE_API_TOKEN` or `PALINODE_API_TOKEN_FILE` set every call got 401 and missing descriptions were never filled. The watcher now sends the token from the same loader the middleware uses. Installs without a token are unaffected.
- **A capture from a directory the server cannot read is named after the repository.** When the client's repository root runs through a directory the API process may not read (a client running as root, or a 0700 home, against a server running as another user), the preflight dropped the path and returned no project, so a SessionEnd capture from a linked worktree was named after the worktree. That path is now treated like one from another host: the project is resolved from the path as the client sent it. It is never followed, and with any exclusion configured an unverifiable path still fails closed. A malformed path or a symlink loop names nothing, as before.
- **Text served on the core tool surface names only core tools.** When resolution missed its deadline, per-prompt recall (the hook and the Pi and Cline plugin core) told the agent to call `palinode_resolve`, which the core surface does not list. It now says to call `palinode_search` with `resolve=linked`, which core's search accepts. The same sweep fixed the `palinode_save` claims hint and the `palinode_doctor` description, which named full-surface tools, and the palinode-session skill that `palinode init` writes now points at `palinode diff` and `palinode blame` on the CLI. A test checks every tool name in core tool descriptions, connection instructions, the session-start hint and the injected hook and plugin text against the core set. The per-prompt hook's stamp moves to 0.28.0; run `palinode hooks update`.

### Removed

### Security

- **Credential values are refused on save, or redacted in automatic captures.** Saves, session-ends and handoff imports are checked for credential values before anything is written: provider-prefixed keys (Anthropic, OpenAI, GitHub, GitLab, AWS, Slack, Stripe live, Google, Hugging Face, npm, PyPI), PEM private-key blocks, JWTs, a value after `Bearer`, and a labelled `aws_secret_access_key`. An explicit save or session-end holding one is refused with HTTP 400 on every surface, naming the field, kind and position (`content: a GitHub token at line 2, column 7`), and nothing is written. An automatic capture (the SessionEnd floor, the plugin captures, the compaction checkpoint) has each value replaced by `[credential removed: <kind>]` and lists the redactions in `credentials_redacted`. The value never appears in a refusal, a log line, a response or the MCP audit log, which now redacts credential values in recorded arguments. The patterns favour precision: hashes, UUIDs, unlabelled base64, placeholders and passwords in URLs are not matched, and the repository's own docs and source produce no finding. See SECURITY.md, "Credential values in memory".

## [0.27.0] — 2026-12-09

**Compatibility:** a save whose entities name a placeholder, such as `project/repo`, `project/test` or `person/user`, is now refused by the API with HTTP 400, and nothing is written. The check runs in the API, so it applies to every client of this API, older ones included: an older CLI prints `API returned 400: placeholder entity refused` with the reason and exits 1, an older MCP server prints `Save failed:` with the same reason, and the OpenClaw plugin passes the reason on from 0.26.0 (an earlier plugin shows only `400 Bad Request`). Against an older API the same save is accepted, whatever the client. An automatic capture whose project resolves to a placeholder, for example from a repository named `code`, is saved with no project by this API, the session note and the PostCompact checkpoint alike, where an older API saved it under `project/code`. A project record can be saved with `status: paused`; an API older than this release refuses it with `Invalid status 'paused'`, so pausing a project needs this API. An automatic capture from a directory git places in no repository, with no `PALINODE_PROJECT` pin and no `context.project_map` entry, is saved with no project instead of under a `project/` slug made from the directory's name. This API does that for older hooks and plugins too when it runs on the machine the session ran on, because it can check the directory itself. The capture hooks and the Pi and Cline plugins now send a pin set in the client's environment (`PALINODE_PROJECT`, or Cline's `project` option) with the capture, so the pin decides the capture's project against any API. Against an older API they get 422 for `git_identity` on the controls check, ask once more without it, and the capture is recorded under the directory's name, as that API always did. A search with `since_days`, `date_after` or `date_before` now dates a record by its `created_at` when it has no `last_updated`, and leaves out a record with neither, so records an earlier release returned inside a date window no longer come back. The receipt counts the undated ones as `retrieval.undated_withheld`; an older MCP server or CLI shows the shorter list without that line. `tier=abstract`, on search and read, returns a file's `description` where it used to return an empty abstract. `/context/prime` adds `active_projects`, `active_projects_source` and `core_lapsed`, and project indexes and compaction checkpoints leave `recent_snapshots`. An older session-start hook ignores the new keys, so it shows neither the Projects section nor the lapsed-core line, and the OpenClaw, Pi and Cline plugins inject only core memories. On a store with an `entity-aliases.yaml`, the next nightly or weekly consolidation compacts an alias's notes, including notes earlier runs held, into its canonical project's status file, and the run summary adds `groups_folded` and `folded_projects`. A store with no alias file consolidates as before. `palinode reindex` now also removes the entity rows of files that are gone and reports them as `gc_entity_paths_removed`, so the file counts doctor and `palinode aliases` show can drop. A core review report written by an earlier release has no `expired` list, so the session-start line about lapsed core memories points at `palinode review --core` until the next weekly review writes a report; against an older API, `palinode review --core` lists no project proposals. With `CLAUDE_CONFIG_DIR` set, `palinode hooks update` run from `$HOME` also checks `~/.claude/settings.json`, refreshes the scripts it registers, and rewrites the project-form registrations in it to the user form, keeping a backup. The session-start, session-end and post-compact hooks are stamped 0.27.0, so `palinode doctor` reports them as stale until they are refreshed. **Upgrading:** run `palinode hooks update`, and run it from `$HOME` as well for a user-level install; pausing a project, the alias fold and the capture rule for directories with no repository take effect only once the API runs this release.

**One project, one name.** A session in any worktree of a repository reads and writes as that repository's project, and an automatic capture from a directory with no repository records no project. Consolidation folds alias spellings into their canonical project, saves refuse placeholder project names, and doctor counts a project record as a declared project. The session-start digest lists the active projects, derived from project records and recent writes, and says when a core memory has lapsed; the weekly core review proposes pausing a project that has gone quiet.

### Added

- **The session-start digest lists the active projects, derived from project records and activity.** A project is active when it has a project record (`palinode project init`) that is not retired and whose `status` is `active` or not set; a record with any other status, such as `paused`, is not. Activity is counted per canonical project, after alias resolution: a write is a memory tagged with the project whose `last_updated` (else `created_at`) falls in the last `context.project_activity_days` days (60 by default). Daily notes and `archive/` count; status and history logs, which consolidation rewrites nightly, do not, and a record's `last_activity` counts towards the last write. `/context/prime` gains `active_projects` (one `{file, summary}` row per active project, pointing at its record, most recently written first, at most 15) and `active_projects_source` (`derived`, `index` or `null`); `palinode_session_init` and `palinode prime` render it as a `### Projects` section after core memories, inside the existing injection budget, and the SessionStart hook injects it after the core list. The section is global, like core memories: project isolation does not hide another project's record, and access control still withholds a private or restricted one. A current hand-written index (`record_kind: project-index`) wins: the section is then its one pointer row, and nothing rewrites it. The weekly core review now proposes project status changes as well: `PROPOSE_PAUSE` for an active project with no write in the window, which stays listed until its record's status changes, and `PROPOSE_RETIRE` for a project a hand index lists as active whose record is retired. When a hand index exists, the report shows the derived list as a diff against it: `+` an active project the index does not list, `-` an active-list entry with no record, `~` a project listed under a status its record does not have (`index: paused, record: active`). The index is read by sections, `#` headings or bold-only lines such as `**Paused:**`, and a line's project is its leading name when that matches a record, else its first `projects/<slug>.md`, `project/<slug>` or `search "<slug>"` reference. Nothing is applied. The review response adds `projects`, `project_proposals` and two summary counts, `palinode review --core` prints them, and the digest's core review pointer appears when the report proposes a project status change even if no core memory needs action. **Compatibility:** the session-start hook's stamp moves from 0.26.0 to 0.27.0; run `palinode hooks update` to get the Projects section in Claude Code and Codex sessions. The OpenClaw, Pi and Cline plugins still inject core memories only. To pause a project, save `status: paused` on its record: `paused` is a valid status, kept apart from the retired statuses and from the default search exclusion, so a paused project's notes stay current and searchable.
- **Session start says when a core memory has lapsed.** A core memory whose `expires_at` has passed drops out of session start, and with the 180-day default stamped since 0.26 every new one will unless it is renewed; until now the session got no notice. When a core memory in scope has lapsed, `/context/prime` carries `core_lapsed` (`count`, `summary`, and `file` when a core review lists one): one line with how many lapsed and the newest core review report that lists them, for example *1 core memory in scope has lapsed (expires_at passed) and is no longer injected; this core review names it. Renew expires_at or set core: false.* With no report listing them yet, the line says that `palinode review --core` lists them. `palinode_session_init` and `palinode prime` render it as a `### Lapsed core memories` line, and the SessionStart hook injects it above the core list, after the core review pointer. Like that pointer, it is reserved before the rows are packed, so the size cap cannot cut it, and it is injected even when no core memory is left. No line when nothing in scope has lapsed; another project's core memory is not counted. The weekly report now lists the expired memories in its frontmatter (`expired`); a report written by an earlier release has no such list, so the line names a report from the next weekly run on. The session-start hook keeps its 0.27.0 stamp; run `palinode hooks update` to get the line in Claude Code and Codex sessions.

### Changed

- **`palinode doctor` counts a project record as covered.** `project_tags_unmapped` no longer names a `project/*` tag whose project has a record (`palinode project init`); a record is the store saying the tag is a project in its own right, so the check stops asking to alias it. Placeholder refs such as `project/repo` and `project/test` are named on a line of their own and no longer fail the check: no alias or record can fix a ref that names no project.
- **Consolidation reads a project alias as its canonical project.** Recall and session start already resolve a member of an `entity-aliases.yaml` group to the group's canonical project; consolidation grouped notes by the slug as written. An alias, such as a worktree's slug, was therefore a project of its own with no document: its notes were held as no-target on every run and never compacted. The nightly and weekly passes now fold an alias's notes into the canonical project's group, which compacts them into that project's status file. Each slug's own watermark still selects its notes, so notes an alias held before are picked up once. A note that also names the canonical project follows the canonical's watermark, so it is not sent again. When the canonical group resolves, the alias's watermark moves with it. The run summary lists each fold as `folded_projects` (`{"<alias>": {"into": "<canonical>", "notes": N}}`, plus `groups_folded`), and the log names them as `alias → canonical`, so a wrong alias shows up the next morning; deleting its line from `entity-aliases.yaml` undoes the fold. A slug that is nobody's alias is unchanged, still held and still listed in `skipped_no_target_projects`. With no alias file, grouping and the run summary are the same as before. Stored entities are not rewritten.
- **A save whose entities include a placeholder ref is refused.** A placeholder ref names nobody in particular: `project/repo`, `project/code`, `project/test`, `project/project`, `project/projects`, `project/admin`, `project/tmp`, `project/general`, `project/workspace`, `project/milestone`, `project/ci`, `person/user` and `person/author`, matched as whole refs and case-insensitively. The check is in the save path every surface shares, so REST (HTTP 400), MCP, the CLI and the OpenClaw plugin all apply it, to refs passed in `entities`, `project` or `metadata.entities`. The refusal names each placeholder and says what to pass instead, for example *placeholder entity refused: project/repo names no particular project: pass the project's own name, as project/<name>, or leave it out. Nothing was written.* A save that also carries a real ref is refused all the same. Nothing is rewritten: files that already carry a placeholder are not changed, a re-save that carries the file's own entities forward is not refused, and `palinode lint` lists those files as `placeholder_refs` (each file with its placeholders; the CLI also prints a count per ref). A store adds refs to the list with `write.placeholder_refs` in its `palinode.config.yaml`. A placeholder the caller did not pass is not refused: an automatic capture whose project resolves to one (a session in a folder named `test`, or a repository checked out into a directory named `repo`, say) is recorded with no project tag, as a session with no project is, for the session note and the PostCompact checkpoint alike, and a correction no longer infers a placeholder project from its target. `palinode project init` refuses a placeholder slug.
- **Automatic captures are recorded under the repository's project, or under none.** The SessionEnd floor and the PostCompact checkpoint now send repository identity the way the SessionStart and per-prompt hooks already do: in a linked git worktree, or a workspace whose git directory is another repository's, they send that repository's root as `cwd`, so a server on another machine names the repository rather than the worktree directory. They also send `PALINODE_PROJECT` as `project`, as the recall hooks do. The directory the session ran in is still checked against path exclusions and kept as the session note's `cwd`. A capture from a directory with no git identity (git says it is in no repository) that no `PALINODE_PROJECT` or `context.project_map` entry names is saved with no project, as a session with no project already is, instead of minting a `project/` slug from the directory's name. The hooks say so with `git_identity: false` on `/controls/check` and `/session-end`; with no such field, a server that can see the directory checks it itself. A per-call project, a pin and a `project_map` hit resolve exactly as before, and an exclusion that names the directory still applies. Reads are unchanged: session start, per-prompt recall and search in such a directory keep the directory-name scope. `/session-end` now reads an empty `project` as none, rather than refusing the automatic capture. Two hook scripts changed, `palinode-session-end.sh` and `palinode-post-compact.sh` (stamped 0.27.0); run `palinode hooks update` to refresh installed copies.

### Fixed

- **`palinode reindex` removes entity rows of files that are gone.** The reindex garbage collection removed a missing file's chunks and, with them, its entity rows, but it visited only paths that still had chunks. An entity row whose file had already lost its chunks, for example in a store moved from another host, was never visited and stayed in the index for good. It counted toward the file totals that `palinode doctor` (`project_tags_unmapped`) and `palinode aliases` report, though search never returned it. Reindex now also removes entity rows whose file is not in the walk, and reports how many paths it cleared as `gc_entity_paths_removed`.
- **A compaction checkpoint's description says where the session stands, not where it began.** The auto-description was written from the first 1,500 characters of the file. For a PostCompact checkpoint that is the hook's preamble followed by Claude Code's analysis, which walks the session oldest first. The checkpoint is rewritten in place at each compaction, so every rewrite was described by the start of its window: a checkpoint rewritten late in a long session still described its opening work. A record saved with `source: claude-code-compaction` is now described from the last 1,500 characters of its `## Summary` section, which hold the current work and the next step, or from the end of the body when the section is missing. Every other memory is described from its head as before. The fix is in the server's description backfill, so the hook script is unchanged and needs no `palinode hooks update`. A checkpoint's next compaction rewrites it and gets the new description.
- **The Pi and Cline capture floor sends repository identity, as the capture hooks do.** The plugin core's `/session-end` post carried the session's own directory and no project, so a server on another machine named a capture from a linked git worktree after the worktree directory and minted a `project/` slug for it. Its controls check now sends the main worktree's root as `cwd`, the pinned project (`PALINODE_PROJECT`, or Cline's new `project` option) and `git_identity: false` from a directory git places in no repository; the capture then carries the project that check resolved, or none, and keeps the session's directory as its `cwd`. When that directory is not the repository root, it gets a controls check of its own before any summary is sent, so a worktree excluded by path sends nothing even when its repository is not excluded. A capture from a worktree records the repository's project, one from a directory with no git identity and no pin records none, and a pin wins. Against an API older than 0.27.0, which answers 422 to `git_identity`, the controls check is asked once more without it. Reads (session start, per-prompt recall) are unchanged.
- **Doctor's `claude_md_palinode_block` finds the `.claude/CLAUDE.md` that `palinode init` writes.** The check looked for `CLAUDE.md` in the current directory and its ancestors, and for `~/.claude/CLAUDE.md`, but `palinode init` writes the memory block to `<project>/.claude/CLAUDE.md`, so a project it set up warned that no `CLAUDE.md` was found. In each directory up to `$HOME` the check now reads both files Claude Code reads for a project, `CLAUDE.md` and `.claude/CLAUDE.md`, and names the file it found the block in. A directory with neither file still warns.
- **`palinode hooks update` from your home directory checks `~/.claude/settings.json` when `CLAUDE_CONFIG_DIR` is set.** With the variable set, that file was dropped as the home directory's project settings, so a palinode install there, such as the one 0.25.1's `init --hook` wrote, was never checked: its scripts stayed stale and its project-form commands were never rewritten. Run from `$HOME`, `hooks update` and doctor's `hooks_current` now walk it after `$CLAUDE_CONFIG_DIR/settings.json`, list it under `settings_checked`, refresh the scripts it points to, and apply the user settings file's rules to its registrations, since sessions without the variable read it as their user settings. From any other directory, and without the variable, nothing changes; `init --hook` from `$HOME` still writes `$CLAUDE_CONFIG_DIR/settings.json`.
- **A project index and compaction checkpoints stay out of Recent snapshots.** The session-start digest's Recent snapshots already left out project records; a project index (`record_kind: project-index`) is now left out the same way, core or not, so it can no longer take a dated note's slot when it is not core or is past the core list's cap of 10. Consolidation never compacts into an index either: a `projects/<slug>.md` that is a project index is no target, as a project record is, and `palinode doctor`'s fact-marker check agrees. Compaction checkpoints, the PostCompact hook's unreviewed summaries of a running session, no longer take Recent snapshots slots from reviewed wrap notes. A checkpoint is recognised by its `source: claude-code-compaction` or its `compacted_at` / `compaction_trigger` stamps, not by its filename; it stays searchable. Project records, core admission and session-end's record pointer behave as before.
- **`search` date windows no longer let old records through.** With `since_days`, `date_after` or `date_before`, the ranked search compared only `last_updated`, so a record without one passed the window however old its `created_at` was: months-old records came back for a 14-day window. A record's date is now its `last_updated`, else its `created_at` (a blank or unreadable `last_updated` falls through), on the ranked, vector and recency paths alike. A record with neither cannot be shown to be in the window, so it is left out. The receipt says how many as `retrieval.undated_withheld`, which appears only when a window is set, and the MCP and CLI text add a line such as *1 undated record withheld by the date window (no last_updated or created_at).* Searches without a date window are unchanged.
- **`tier=abstract` no longer returns an empty abstract for a hit whose file has a `description`.** The abstract read `summary`, then `canonical_question`, then the first paragraph of the matched chunk, so a hit on a heading-only section, such as a snapshot's title, came back with `""` even when its file had the `description` that auto-enrichment and most saves fill. The order is now `summary`, `description`, `canonical_question`, the first paragraph, then the first heading's text; for a search hit the fields are the file's. The rule is in the shared tier view, so `search` and `read` on REST, MCP and the CLI all apply it. A record with a `summary` gets the same abstract as before.

### Removed

### Security

## [0.26.0] — 2026-12-03

**Compatibility:** upgrade the palinode API before, or together with, its clients: the new core rules run in the API, and the new commands need it. A save that sets `core: true` is now checked by the API, so the check applies to every client of this API, older ones included. A body over `context.core_gist_max_chars` (1500), a `ProjectSnapshot` that is not a project record or project index, a `daily/` note, a `session-end-*` note, or a `source` naming a test, probe or smoke run is refused with HTTP 400, and nothing is written. A re-save or append of an existing core memory is checked the same way even when it does not mention `core`, so a core memory an earlier release accepted (a dated snapshot, a long body) can no longer be updated while it stays core: re-save it with `core=false`, or shorten it. Older CLIs and MCP servers show the refusal's reason; an older OpenClaw plugin shows only `400 Bad Request`, and the reason appears with this release's plugin. A core save with no `expires_at`, including a re-save of an existing core memory that has none, is now given one 180 days out (`context.core_default_ttl_days`; `0` turns this off), and older clients do not say so. An expired core memory is not injected at session start, as before: the API logs it once and the weekly core review proposes demoting it, but the session gets no other notice, so a core memory saved under this release drops out of every session after 180 days unless it is re-saved or given a later `expires_at`. Core memories already on disk get no expiry until they are re-saved. Against an API older than this release, the new client features do nothing useful: `palinode project init` and `palinode_project_init` fail with 404 Not Found; `palinode review --core`, and `palinode_review` with `core: true`, run the ordinary project review instead and exit 0; `--set-type` is ignored and the save is refused as before; and core saves are not checked at all. With `CLAUDE_CONFIG_DIR` set, `palinode hooks update`, `palinode doctor` and `palinode init --hook` use `$CLAUDE_CONFIG_DIR/settings.json` instead of `~/.claude/settings.json`. A hook registered only in `~/.claude/settings.json` is then not refreshed, and doctor reports no palinode hooks, or, when the profile has its own settings file, that the two files differ; run `palinode hooks update` once without the variable as well. The session-start digest changes shape: `/context/prime` adds `core_review` (`file`, `summary`) when the newest core review proposes something; a core project record is listed under `core_memories` and no longer under `recent_snapshots`; and project records that are not core, status files and history logs leave `recent_snapshots`. Consolidation of a store with no project records is unchanged. A `projects/<slug>.md` that is a project record is no longer compacted into, and projects the capture controls exclude move from `skipped_no_target_projects` to `skipped_excluded_projects` in the run result. `python -m palinode.consolidation.cron` now exits 2 and runs nothing on an unknown, abbreviated or malformed flag, where it used to ignore the flag and run a pass (an abbreviated `--night` ran the weekly pass), so check your cron lines. `palinode init --hook` run from `$HOME` no longer adds `permissions.allow` rules to your user settings, and it does not remove the ones an earlier run added: delete them by hand if you don't want them in every project. Hook registrations that an earlier `init --hook` from `$HOME` wrote in the per-project form, `"${CLAUDE_PROJECT_DIR}"/.claude/hooks/…`, are rewritten to the user form by `palinode hooks update`, which keeps a backup. The new `/wrap` bodies, light and heavy, reach an existing project only through `palinode init --force`. The session-start hook shows as stale until refreshed, because its version stamp moves from 0.24.0 to 0.26.0, and an older copy does not show the core review pointer. **Upgrading:** run `palinode hooks update`; add the weekly core review to cron (`docs/OPERATIONS.md` § Core review): `0 13 * * 0 cd /path/to/palinode && PALINODE_DIR=~/palinode venv/bin/python -m palinode.core.core_review >> logs/core-review.log 2>&1`; and `palinode init --force` (with `--wrap-policy heavy` for the heavy variant) installs the new `/wrap` body, and also replaces the other files init manages, so read its `--dry-run` output first.

**Project records and a governed core.** A project can have a record, a small pointer that may be core, made by `palinode project init` together with a status layer that consolidation compacts into; session-end keeps the record's pointer current. Core memory gets rules: the API checks every save that sets `core: true` (gist size, kind, and an expiry stamped 180 days out), and a weekly advisory review proposes what to demote, trim or expire. Also: `/wrap` records work still running, the consolidation cron entry point refuses flags it does not know, and `palinode hooks update` repairs a home install an earlier release wrote in the project form.

### Added

- **`palinode project init <slug>` creates a project record and its status file.** `projects/<slug>.md` is the record: a `ProjectSnapshot` marked `record_kind: project-record` and `update_policy: replace`, from a template with headings for what the project is, its repo and remotes, where it runs, its rules, and a pointer to its current state. `projects/<slug>-status.md` is the status layer that session-end appends to and nightly consolidation compacts into. It starts with one fact-stamped line, so the next nightly pass can address it. Neither file is marked core. A file that already exists is reported and left untouched, so a second run changes nothing. Each file written is git-committed. The slug must be lowercase letters, digits and single hyphens. Also on MCP (`palinode_project_init`) and REST (`POST /project/init`). When consolidation skips a project because it has no document to compact into, the log line now names this command. A project record is the project's pointer, not its state: nightly and weekly consolidation never compact into it (a project with a record and no status file is skipped, with that log line), while a legacy `projects/<slug>.md` with no `record_kind` is still compacted into, so existing stores are unaffected; `palinode doctor`'s fact-marker check applies the same rule. A record that isn't core stays out of the startup digest's Recent snapshots, so it never takes a dated note's slot. A status layer always keeps a live fact: the executor refuses an ARCHIVE, ARCHIVE_BEFORE or RETRACT that would leave a `layer: status` document with none, counts it under `protected_rejected` and logs the file and fact ids, and the rest of the batch still applies. Re-running `palinode project init <slug>` on a status file with no live fact appends a fresh dated seed line above its Consolidation Log and reports `state: "reseeded"`; a file with a live fact, or with untagged bullets that `bootstrap-ids` should tag, is reported `exists` and left alone.
- **Session-end keeps a project record's pointer current.** When a session-end names a project whose `projects/<slug>.md` is a project record, it sets two fields in the record's frontmatter: `last_activity` (the session's timestamp) and `latest_snapshot` (the session note just written). Every other field and the whole body are left as they are, and the change lands in the session-end's own commit. Without a record nothing is written, and no record is ever created. The session-end response, dry runs included, names the record as `record_file`.
- **A path save can write `type` into an untyped legacy file, on an explicit opt-in.** `set_type` (`--set-type` on the CLI; also on REST and the OpenClaw plugin) lets a path save to an existing file that has no `type` write the type into it. The file's other frontmatter is kept. Without the opt-in the save is refused as before, and the refusal now names the opt-in. A file that already has a type keeps it, and a daily note is never typed. The MCP tool does not advertise the flag yet, because its save schema is at its size budget.
- **A core save with no expiry is given one, and lint shows who licensed each core memory.** A save that sets `core: true` without `expires_at` (or `ttl`) in its metadata gets `expires_at` stamped `context.core_default_ttl_days` out, 180 by default (`0` turns the stamp off). The response names it as `core_expires_at_stamped`, and the MCP, CLI and OpenClaw plugin receipts say so. A supplied `expires_at` is kept. `palinode lint` now lists each core memory's `authority`, or "none recorded", as `core_authority`. Authority is shown, never enforced.
- **The OpenClaw plugin has a `palinode_project_init` tool.** It calls the same `POST /project/init` endpoint, and passes the server's refusal text on when a slug is rejected.
- **A weekly, advisory review of the core set.** `python -m palinode.core.core_review` reviews every `core: true` memory in the store, wherever it lives (`archive/` excepted), not only what consolidation reads. Its signals are age since `last_updated`, last access when the index recorded one, a missing or past `expires_at`, a body over `context.core_gist_max_chars`, a kind core admission refuses, a retired record still flagged core, and a contradiction from a newer record. It proposes one op per memory, with its reason: `PROPOSE_SUPERSEDE`, `PROPOSE_DEMOTE`, `PROPOSE_TRIM_TO_GIST`, `PROPOSE_SET_EXPIRY` (with the date `core_default_ttl_days` gives), or `KEEP`. Nothing is applied and no memory file changes. The run writes `logs/core-review-<date>.md`; `logs/` is never memory, so the report is not indexed, consolidated, committed or injected as core. `--dry-run` prints it and writes nothing, and an unknown flag is refused. It needs no model; `docs/OPERATIONS.md` § Core review has the weekly cron line. On demand: `palinode review --core`, `palinode_review` with `core: true`, and `POST /review` with `{"core": true}`. The review and core admission share one set of rules, so a memory admission would refuse is one the review proposes to demote or trim. PROGRAM.md's "Review core set monthly" is now "Review core set weekly" and describes what runs.
- **The session-start digest points at the newest core review.** When the newest `logs/core-review-*.md` proposes anything, `/context/prime` carries a `core_review` row (`file`, `summary`), rendered as a `### Core review` line by `palinode_session_init` and `palinode prime`. The SessionStart hook injects it above the core memories, so the size cap cannot cut it off, and injects it even when no core memory is in scope. The hook is now stamped 0.26.0; `palinode hooks update` installs it.

### Changed

- **A save that sets `core: true` is checked before it is written.** The check is in the save path every surface shares, so REST, MCP, the CLI and the OpenClaw plugin all apply it. A re-save or append that carries an existing `core: true` forward is checked the same way. A body over `context.core_gist_max_chars` (1500) is refused, not truncated, with the lint remediation *core = gist + pointer; move detail to the full file*, and nothing is written. Save and lint measure the body the same way. Core is also refused on a `ProjectSnapshot`, a `daily/` note, a session-end record (`session-end-*`), and a save whose `source` contains the word `test`, `tests`, `pytest`, `probe` or `smoke`. A project record or a project index (`record_kind: project-record` or `project-index`) is a `ProjectSnapshot` meant to be core, and it is admitted under the same rules; any other `ProjectSnapshot` is refused. `Insight` is admitted. A save that sets `core: false` is never refused by these rules. Each refusal names its rule and says to pass `core=false`. The MCP server instructions now name the three kinds that belong in core: who the user is and how to work with them; an active project, as a gist plus a pointer; a standing rule that changes agent behaviour. The `core` parameter's description points to them. The OpenClaw plugin's `palinode_save` now passes the server's refusal text on instead of a bare status code.
- **`/wrap` records work still running, and no longer says it is safe to `/clear`.** Quitting Claude Code ends background shells and subagents, and the docs don't say what `/clear` does to running work, so the old closing line `✓ session saved + pushed — safe to /clear now.` promised more than anyone knows. The light `/wrap` gains a Step 0a, and the heavy `/wrap` a Step 0, that only report: they list running or interrupted local work and work on other machines, each with how to recover it (an agent ID plus the session ID, or a shell's full command), and put them in the session_end `blockers` as `RUNNING LOCALLY`, `RUNNING ELSEWHERE` or `INTERRUPTED` entries. The step also judges whether the inventory is complete (after a compaction or a restart it is not), and nothing is cleaned up while it may be incomplete. The closing line is now `✓ session saved + pushed.` (heavy: `✓ heavy wrap complete.`), followed when they apply by a count of local work that ends on quit, a separate count of work elsewhere, and a warning that the inventory may be incomplete. `Nothing is running locally.` may be added only when neither the count nor the warning applies. The archive step also writes from state that can be checked, and treats an agent's "done" as a claim to corroborate against an artifact such as a PR's merge state, command output or a file. Upgrading leaves an installed `.claude/commands/wrap.md` or `/wrap` skill as it is. `palinode init --force` (with `--wrap-policy heavy` for the heavy variant) installs the new body, and also replaces the other files init manages, so read its `--dry-run` output first.
- **The heavy `/wrap` no longer merges a PR that running work still holds.** Its Step 0 inventory only reported, and Step 1 merged regardless, so a PR could be squash-merged while an agent or job was still pushing to its branch. Commits pushed after that were lost or stranded on an orphan branch, and the wrap note still said the work had landed. Step 1 now checks each PR against the inventory before merging it. A PR is skipped when its head branch, or the worktree that branch is checked out in, was recorded for an inventory entry, and every PR is skipped while the inventory may be incomplete. A skipped PR goes in the session_end `blockers` as a `NOT MERGED` entry with how to recover it, and the closing lines name it and say why. A skip is not a halt, and it replaces only the merge: the stop on multiple open PRs and the halt on a merge blocker are unchanged. The light `/wrap` has no merge step and is unchanged. Upgrading leaves an installed heavy `/wrap` as it is; `palinode init --wrap-policy heavy --force` installs the new body, and also replaces the other files init manages, so read its `--dry-run` output first.
- **Building palinode no longer warns that its data folders are ignored packages.** setuptools treated `palinode/api/ui/static`, `palinode/api/ui/templates` and `palinode/hooks/scripts` as would-be namespace packages. `include-package-data` is now off, so package data comes only from the explicit `[tool.setuptools.package-data]` lists, which now also name `py.typed`. The wheel's contents are unchanged: the same 265 files, built directly or from the sdist. A test checks that every data file under `palinode/` is listed, so a new one can't be left out of the wheel.
- **`palinode init --hook` no longer adds permission rules to your user settings.** In a project, `init --hook` adds three `permissions.allow` rules to `.claude/settings.json` (`Bash(git worktree remove:*)`, `Bash(git worktree prune:*)`, `Bash(git worktree unlock:*)`), so an agent can clean up its own stale worktrees without a prompt. Run from your home directory, it used to add them to the user settings file (`$CLAUDE_CONFIG_DIR/settings.json` when set, else `~/.claude/settings.json`), where an allow rule applies to every project. Now it registers the hooks there and leaves that file's permissions as they are, and prints one line naming the rules it skipped; `--dry-run` prints the same line. A project install is unchanged. Rules an earlier run already added to your user settings are not removed: delete them from `permissions.allow` by hand if you don't want them in every project.

### Fixed

- **Status and history logs no longer pass as snapshots.** The session-start digest's Recent snapshots no longer lists `layer: status` files, `category: history` files, or `projects/*-status.md` / `*-history.md`, so a consolidation log cannot take a dated note's slot, and `palinode migrate frontmatter` withholds `type` from those same logs instead of filling it from their directory.

- **Palinode's hook tools use the Claude Code user settings file your sessions read, and `palinode init --hook` from your home directory writes the user form.** Claude Code reads user settings from `$CLAUDE_CONFIG_DIR/settings.json` when that variable is set, and from `~/.claude/settings.json` otherwise. Launchers that set `CLAUDE_CONFIG_DIR` point it at a per-profile directory. `palinode hooks update`, `palinode init --hook` and `palinode doctor` used only `~/.claude/settings.json`, so a hook they added never reached a profile session. They now use the file Claude Code reads. The user-level scripts stay in `~/.claude/hooks/`, because the registered command names them as `~/.claude/hooks/<script>`, so one copy serves every profile. With the variable set, doctor's `hooks_current` warns when the two settings files register different palinode hooks, and names both files. Run from `$HOME`, `init --hook` used to write the per-project form, `"${CLAUDE_PROJECT_DIR}"/.claude/hooks/…`, into your user settings. That form fails in every other project. It now writes the documented user form, `~/.claude/hooks/…`, which runs everywhere. `--codex-hook`, `--cursor-hooks` and `--agy-hooks` refuse to run from `$HOME` and point to the user-level install in `docs/DEPLOYMENT-GUIDE.md`, since none of them has a form that runs in every project. A user-level Codex install found in `~/.codex/hooks/` no longer turns a plain `init` into a Codex install.

- **A project's own core record now reaches that project's sessions.** A `core: true` ProjectSnapshot satisfies both the core and the snapshot filters, and the startup digest kept it under Recent snapshots only. The Claude Code session-start hook and the OpenClaw plugin render only Core memories, so the record never reached a session in its own project. It now renders once, under Core memories, and no longer takes a dated snapshot's place in Recent snapshots.
- **Consolidation reports projects the capture controls exclude as excluded.** They are listed as `skipped_excluded_projects` instead of under `skipped_no_target_projects`, so a project you excluded is no longer reported as missing a target. Their notes are still held and selected again on the next run.
- **The consolidation cron entry point rejects a flag it does not know, and `--dry-run` there is a real preview.** `python -m palinode.consolidation.cron` read its arguments by hand and ignored anything it did not recognise, so `--nightly --days 7 --dry-run` ran the real nightly pass: it committed to the store and advanced the watermarks. The entry point now parses its flags properly. An unknown flag, an abbreviated one, or `--days` without a whole number exits 2 with the usage and runs nothing, and `--help` prints the usage. `--dry-run` is now accepted and passed to the same preview `palinode consolidate --dry-run` runs: the model is asked for its proposals and the summary is logged, and no memory file, commit, watermark, gate clock or run-history entry is written. The activity gate applies to a preview as it does to a pass, so add `--ignore-gate` to preview one that is not yet due. Cron lines using `--nightly`, `--days N` and `--ignore-gate` behave as before; the attached form `--days=N`, which used to be ignored, is now read. `palinode doctor`'s `consolidation_schedule_effective` check reads a cron line's `--days` the same way, and says that a line with an unreadable `--days` no longer runs a pass, where it used to say the configured value governed.
- **`palinode hooks update` repairs a home install an earlier release wrote in the project form.** Before this release, `palinode init --hook` run from your home directory registered all four Claude Code hooks in your user settings in the project form, `"${CLAUDE_PROJECT_DIR}"/.claude/hooks/…`. In the user settings file that runs each project's copy of the script, which is usually absent, so the hooks did nothing, and no command repaired it. In the user settings file (`$CLAUDE_CONFIG_DIR/settings.json` when that is set, else `~/.claude/settings.json`) that form now counts as one palinode wrote: `palinode hooks update` and `palinode init --hook` from your home directory rewrite it to the user form, `~/.claude/hooks/…`, without `--force`, keeping a backup of the file, and `palinode doctor`'s `hooks_current` check warns until they do. A changed timeout is kept, and the scripts are checked in `~/.claude/hooks/`, where the new form runs them, so `hooks update` run from a project no longer installs them into that project. A project's own `.claude/settings.json` keeps the project form, and a registration in a form palinode never wrote is still left alone.

### Removed

### Security

## [0.25.1] — 2026-11-25

**Hooks from your home directory.** Patch release. On v0.25.0, `palinode hooks update` and `palinode doctor`, run from your home directory, treated `~/.claude/settings.json` as a project file. `hooks update` could register a SessionStart hook there that fails in any project without its own copy of palinode's session-start script. This release fixes that, and the entry below says how to check an install that was affected.

### Added

### Changed

### Fixed

- **`palinode hooks update` and `palinode doctor` no longer treat your user settings as a project file when run from your home directory.** From `$HOME`, `~/.claude/settings.json` is both the user-level file and the project's `.claude/settings.json`. v0.25.0 applied the project rules to it, which caused two problems. `hooks update` registered a hook a newer release added (SessionStart, for an install assembled by hand) without being asked. It also wrote that hook in the per-project form, `"${CLAUDE_PROJECT_DIR}"/.claude/hooks/…`, which fails in any project without its own `.claude/hooks/palinode-session-start.sh`. `palinode doctor` run from `$HOME` reported it as a failure and suggested that command. A file that is both a user and a project file now keeps its user-level rules. The missing hook is reported, and `--force` adds it in the documented user form, `~/.claude/hooks/…`. Codex's `~/.codex/hooks.json` (when `CODEX_HOME` is unset) keeps its user-level rules too: `hooks update` adds nothing to it, even with `--force`. `~/.cursor/hooks.json`, which `hooks update` and doctor skip, is no longer walked under its project name. **If you ran `palinode hooks update` from `$HOME` on v0.25.0,** check `~/.claude/settings.json` for a SessionStart entry using `${CLAUDE_PROJECT_DIR}`. Remove that entry, or restore the `settings.json.bak-*` backup the update left beside the file. Then, if you want the hook, run `palinode hooks update --force` from `$HOME` to add it in the user form.

### Removed

### Security

## [0.25.0] — 2026-11-22

**Compatibility:** upgrade the palinode API before, or together with, the MCP servers and CLIs that use it. The API now chooses search's limit and threshold, so `palinode_search` and `palinode search` send them only when the caller sets them (a terminal `palinode search` still asks for its display count of 3). Against an API older than this release, a new MCP search therefore gets the API's general threshold (`search.api_threshold`, 0.5 out of the box) instead of the MCP floor (`search.mcp_threshold`, 0.4), and returns fewer results; and `search.abstain_on_no_confident_match` set only in the MCP client's config has no effect, so set it on the API. Older clients against this API are unaffected. Search defaults change: the OpenClaw plugin's `palinode_search` and `palinode search --format json` (or piped) return the server's default count, 15 out of the box, instead of 5 and 3; MCP's search schema advertises no defaults. `palinode hooks update` no longer overwrites a hook script that matches no palinode release, resets a registration timeout you changed, or rewrites a registration in a form palinode never wrote: it reports them, and `--force` changes the first two, keeping backups. It now also registers a hook a newer release added, with its script, in the files `palinode init` writes. Its `--format json` output adds `registrations_kept`, `fix_by_hand` and `notes`. The session-end hook shows as stale until refreshed, because its version stamp moves from 0.24.2 to 0.25.0. An automatic request's cwd or transcript path is now followed through a symlink and checked against path exclusions at its real location, where it was refused or left unscoped before; `/status` states the new rule. **Upgrading:** run `palinode hooks update`.

**Defined once: operations and hooks.** Each search, list, read, save and session-end operation is defined once, and MCP, the CLI and REST are generated from or checked against that definition, as are the OpenClaw plugin's search and save tools; the API, not each client, now chooses search's limit and threshold. Each harness's hook registration is defined once too: `palinode hooks update` and `palinode doctor` check registrations as well as scripts across Claude Code, Codex, Cursor and Antigravity, repair what an earlier release wrote, keep what you changed unless you pass `--force`, and register hooks a newer release added. Fixes: automatic hooks work in a symlinked working directory, a search no longer misses a visible match because rows it could not deliver filled its window, `/resolve` no longer comes back empty when the best match is one the caller may not see, and the OpenClaw plugin's recall type filters reach the server.

### Added

### Changed

- **`palinode hooks update` and `palinode doctor` check palinode's hook registrations, not only its scripts, across Claude Code, Codex, Cursor and Antigravity.** What changes: a registration an earlier release wrote is repaired, as the async PostCompact and the unquoted `${CLAUDE_PROJECT_DIR}` were in 0.24.1, and an old timeout is now reset too (the 15-second SessionEnd budget of v0.7–v0.8). A hook a newer release added, whose script was never installed, is registered with its script in the files `palinode init` writes (the project `.claude/settings.json`, `.codex/hooks.json`, `.cursor/hooks.json`, `.agents/hooks.json`), so new events reach existing installs. What you set yourself is kept: a hook script that matches no palinode release, a timeout you changed, a hook you removed (its script is still there, and another palinode hook for that harness is still registered at the same level, user or project), and a hook missing from a file you put together (such as `~/.claude/settings.json`) are reported, and changed only with the new `--force`, which keeps backups. A registration in a form palinode never wrote is not rewritten even with `--force` (see the next entry). Until now `hooks update` replaced any differing script; an edited one now needs `--force`. Doctor warns on what `hooks update` would fix and notes what it leaves to you. When `update` writes a Codex registration it says to re-trust it with `/hooks`. `docs/DEPLOYMENT-GUIDE.md`'s user-level example now registers SessionEnd with the 35-second budget, not 15. **Upgrading:** run `palinode hooks update`.

- **Hook registrations come from one spec per harness.** What a palinode hook registration looks like for Claude Code, Codex, Cursor and Antigravity is defined once, in `palinode/hooks/`, and `palinode init`, `palinode hooks update`, `palinode doctor` (`hooks_current`) and `palinode controls status` all read it. Each spec lists every command form a release wrote, and a registration is rewritten only when it is exactly one of them: `"${CLAUDE_PROJECT_DIR}"/.claude/hooks/…` (what `init --hook` writes), the documented user-level `~/.claude/hooks/…`, and the unquoted `${CLAUDE_PROJECT_DIR}/…` earlier releases wrote. What changes for you: a registration you wrote another way (for example `$HOME/.claude/hooks/…` or an absolute path) still has its script refreshed. If that registration is async, or uses `${CLAUDE_PROJECT_DIR}` unquoted, `palinode doctor` and `palinode hooks update` now name it for you to fix by hand instead of rewriting it, and `palinode hooks update --format json` lists it under `fix_by_hand`. `palinode controls status` counts a hook as registered when its command names a palinode hook script by file name, rather than when it mentions palinode anywhere.

- **The hook scripts ship as files, and their version stamps are checked.** The six hook scripts `palinode init` installs (session start, per-prompt recall, session end, compaction checkpoint, and the Cursor and Antigravity adapters) are now package files under `palinode/hooks/scripts/` instead of strings embedded in the CLI. `examples/hooks/` is generated from them (`scripts/render-hook-examples.py`). `palinode/hooks/shipped-hashes.json` records every script version palinode has shipped (`scripts/regen-hook-hashes.py`), and the test suite fails when a script changes but its `# palinode-hook-version:` stamp still names a version a release shipped. Installed hooks, `palinode init` and `palinode hooks update` behave as before.

- **Reads of the derived index go through the store.** The evidence layer, the `/resolve` bundle, retrieval diagnostics, the vector baseline, orphan repair and the inspector's recall and discovery panels asked the index their questions in their own SQL. Each question is now a named read on `store.reader()` (`section_hashes`, `reverse_links`, `stored_vector`, `indexed_files`, `chunk_count`, `vector_count`, `indexed_paths`, `recall_for_file`, `file_chunk_summary`), so a schema change is made in one module, and a test fails if SQL against the index tables appears anywhere else. The exceptions are the indexer's write path and the health and diagnostics checks. No behaviour changes.
- **Search has one core module, and every surface calls it.** `palinode.core.search.search(SearchQuery, Caller)` now owns what the `/search` route used to do in-line: project scope, the capture-policy check, the vector floor per surface, visibility, the filters, evidence, the receipt, the confidence verdict, recall write-back and the retrieval log. `POST /search` is transport over it, the inspector UI calls it instead of the route's handler, and `/resolve` takes its query seeds from it instead of calling the store itself, so its floor and visibility cannot drift from search's again. Responses are unchanged. `/resolve` still falls back to keyword-only seeds when the embedder is down, and on the packaged relevance fixture's keyword arm all 136 bundles are identical before and after. One ordering change: the search rate limit is now checked before the capture policy, so a refused automatic recall counts toward the limit, and a client over the limit gets 429 rather than 403. The scope helpers moved to `palinode.core.scope` (`effective_project_scope`, `search_scope_chain`) and the row shaping to `palinode.core.search_rows`.
- **Search defaults are the server's on every surface.** A search sends only the parameters the caller set, and the API fills the rest from its own configuration. What changes for callers: the OpenClaw plugin's `palinode_search` no longer sends `limit: 5`, so it gets the server's default (`search.default_limit`, 15 out of the box). `palinode search` with `--format json`, or with output piped, sends no `limit` and also gets 15; in a terminal it still shows 3, now recorded in the spec as a display override. MCP's `palinode_search` no longer sends a threshold of its own. The API applies its `search.mcp_threshold` (0.4 out of the box) to a request that carries `X-Palinode-Source: mcp`, and `search.api_threshold` (0.5) to every other caller, so an MCP server running on another machine with no config file no longer overrides the API's tuning. MCP's search schema advertises no defaults, and its `limit` description says "server default; 15 out of the box" instead of the MCP process's local value. Switch parameters (`include_daily`, `include_telemetry`, `include_other_projects`, `include_retired`) are sent only when true on every surface, and MCP reads a string `"false"` as false. The plugin types `limit`, `since_days` and `min_priority` as integers.

- **`session-end` is defined once too, and `write_input.py` is gone.** Its parameters move from `write_input.SESSION_END_PARAMS` to `palinode/core/operations.py`, and `palinode_session_end`'s schema is generated from the spec, unchanged. The provenance params (`harness`, `cwd`, `model`, `trigger`, `session_id`, `duration_seconds`) are marked as CLI and REST only, with the reason: a harness supplies them, and an agent would have to invent them. MCP still doesn't advertise them. Session-end joins the parity registry, so its MCP tool, CLI command and endpoint are checked like every other operation's. Two small differences on the wire: `dry_run` is sent only when true (the server's default is false), and `push` reads a string `"false"` as false where it used to read it as true.
- **`save` is defined once too.** Its parameters move from `write_input.SAVE_PARAMS` to `palinode/core/operations.py`, including the nested shape of `sources` (`ref`, `quote`, `quote_hash`) and `claims` (`text`, `source_id`, `span.quote`, `span.quote_hash`, `claim_id`, `anchor_id`). The spec also records the `ps` and `--file` shorthands that let MCP and the CLI fill `type` and `content` themselves. `palinode_save`'s schema is generated from the spec and is unchanged, byte for byte. The MCP and CLI bodies come from the spec, and the click options, `SaveRequest` and the plugin tool, nested fields included, are checked against it. Two fixes the checks found: the OpenClaw plugin's `palinode_save` declared `priority` as any number, and now declares an integer from 1 to 5, like every other surface. `palinode save` sent `entities: []` when no `--entity` was given, and now sends nothing; the server treats the two the same.
- **`list` and `read` are defined once too.** Their parameters move to `palinode/core/operations.py`. `palinode_list` and `palinode_read` get their `inputSchema` properties from the spec, and their MCP and CLI query strings are built from it. The click options and the `GET /list` and `GET /read` routes are checked against it, and `docs/PARITY.md` gains their generated tables. Two small differences on the wire: the MCP schemas no longer advertise `default: false`, and `palinode_read` asks for frontmatter only when `meta` is set, instead of on every call. Neither changes what a caller sees.
- **One spec per operation, starting with search.** `palinode/core/operations.py` defines `search`'s parameters once: names, types, enums, `required`, which defaults the server owns, and how each is forwarded. MCP's `inputSchema` properties and the MCP and CLI request bodies are generated from it; the click options, the REST model and the plugin tool are checked against it by generated tests. `write_input.Param` and `build_payload` merged into it. `docs/PARITY.md`'s search table is generated (`scripts/render-parity-doc.py`), with a test that fails while it is stale. `palinode.core.defaults` drops `SEARCH_LIMIT_DEFAULT`, `SEARCH_THRESHOLD_DEFAULT` and `SEARCH_THRESHOLD_MCP`, which no surface read.

- **The cross-surface vocabularies moved to `palinode.core.operations`.** `CATEGORIES`, `MEMORY_TYPES`, `TIERS`, `RESOLVE_MODES` and the other shared enums and protocol constants are now defined in `palinode/core/operations.py`, the start of the per-operation spec every surface renders. `palinode.core.parity` keeps only parity bookkeeping and still re-exports the names, so existing imports keep working. No behaviour changes.

### Fixed

- **Automatic hooks work when the working directory runs through a symlink.** Session-start recall, per-prompt recall and the capture hooks all check `/controls/check` first, and the server refused, or ran unscoped, any request whose cwd or transcript path had a symlink in it. That covers every path under macOS `/tmp` and `/var/folders`, and any checkout reached through a linked directory. With a path exclusion configured, the hook did nothing at all and said nothing. The rule changes, and `/status` says so: a request's own cwd and transcript path are now followed to their real location, and the real path is checked against your path exclusions. A symlink into an excluded directory is refused (`excluded_path`); one that leads elsewhere is allowed, and its project comes from the path as you typed it. Exclusion entries themselves still may not contain a symlink. A path the server cannot verify (`..`, a dangling link, a loop, a directory it cannot read) is still refused while any exclusion is configured.

- **The session-end hook's version stamp names a real release.** v0.24.0 and v0.24.1 shipped `palinode-session-end.sh` stamped `# palinode-hook-version: 0.24.2`, a release that did not exist, so `palinode hooks update` and `palinode doctor` reported an installed copy as 0.24.2. Its stamp is now 0.25.0, the release in which this copy changes; the script is otherwise unchanged. A test now checks every hook: a version a release shipped is stamped no later than that release, and a changed one names an upcoming release. **Upgrading:** `palinode hooks update` refreshes the session-end hook once.

- **A search no longer misses a match because rows it cannot deliver filled its window.** A search fetches a window of candidates, then withholds what the caller may not see and what `types`, `type_deny` or `min_priority` exclude. The window was retried once, five times wider, and only when visibility had starved it; the filters got a fixed five-times window, or, in recency mode with `type_deny`, none. So 40 private records, or six better-ranked records of the wrong type, could leave a visible match ranked below them out of an empty result. `/resolve`, which takes its seeds from the same search, missed its seed the same way. The window now pages: it is fetched five times wider until enough rows survive, the store has nothing more behind it, or it reaches 5000 rows (`search.max_limit` × 5). A search whose first window is enough is still one fetch, ranked as before. `other_projects_withheld` now counts every other-project record the search passed over to fill the slate, not just the first window (it reported 5 when 30 were withheld). When the cap stopped the paging, the receipt says so with `other_projects_withheld_at_least: true`. Recall write-back now records only the rows delivered: a visible row trimmed by `limit` or removed by a filter no longer gains `recall_count` or an importance nudge, so rows nobody read stop drifting up the ranking.
- **An MCP server's own config no longer decides whether search results are withheld.** `search.abstain_on_no_confident_match` was read from the MCP process's local config. An MCP process on another machine from the API usually has no config, so it ignored the operator's setting; one with a different config hid results the server meant to show, or showed ones it meant to withhold. The API now reports its setting as `receipt.retrieval.abstain_on_no_confident_match` and `palinode_search` follows it. If you set this switch only in the MCP client's config, move it to the API server's config. An API older than this release reports no setting, and MCP withholds nothing.
- **`/resolve` no longer comes back empty when a record the caller may not see is the best match.** The seed search behind `/resolve` (and so `palinode_resolve`, `palinode resolve` and the per-prompt recall hook) ranked without the caller's visibility check and withheld records only afterwards. Each search arm keeps candidates within a fraction of its best match, so a private, restricted or other-project record could set that bar, push out the visible match, and then be withheld itself, leaving nothing. `POST /search` was fixed for this in v0.23.0 ([#245](https://github.com/phasespace-labs/palinode/issues/245)); `/resolve` now hands the ranker the same check, so both arms measure their cutoffs against the best record the caller may see.
- **The OpenClaw plugin's `typeAllow` recall filter now applies.** Automatic recall sent a recall profile's `typeAllow` to `/search` as `type_allow`, a field the server does not have and silently dropped, so the filter never applied: the `investigation` profile and any user-set `typeAllow` recalled every type. It is now sent as the server's `types` allow-list. Only memory types (`PersonMemory`, `Decision`, `ProjectSnapshot`, `Insight`, `ResearchRef`, `ActionItem`) apply; other values are left out, with one warning per process naming them, and if none is valid no type filter is sent. The `investigation` profile now allows `Decision` and `Insight`; its `RCA`, `Postmortem` and `Incident` entries were never memory types. The plugin no longer sends `type_allow` to `/search-associative` either; see the next entry for the type filters that endpoint now takes.
- **The OpenClaw plugin's associative recall now honours a recall profile's type filters.** `/search-associative` had no type filter: the plugin's `type_deny` there was silently dropped, and its `typeAllow` was not sent, so a profile using the `associative` source got back the types it excluded. `/search-associative` now takes the same `types` allow-list and `type_deny` deny-list as `/search`. They filter on each record's frontmatter `type`, inside the same paging window, so excluded records cannot crowd out a match. Its rows now carry the record's frontmatter as `metadata` instead of an empty object. The plugin sends both filters there, under the same rule as on `/search`.

### Removed

- **The OpenClaw plugin's `monitoring` recall profile no longer lists a `typeDeny`.** It named `RCA`, `Postmortem`, `Incident` and `Reflection`, none of which is a memory type, on a profile that recalls only from triggers, where no type filter applies. It never filtered anything, so recall is unchanged.

### Security

## [0.24.1] — 2026-11-11

**Compatibility:** an existing Claude Code install keeps the async registration until `palinode hooks update` runs; until then `palinode doctor` (`hooks_current`) warns, and the post-compact script shows as stale because its version stamp moves to 0.24.1. **Upgrading:** run `palinode hooks update`. It fixes the registration in user, project and local settings and refreshes the script. A re-run of `palinode init --hook` fixes only the project `.claude/settings.json` and keeps no backup. Hooks installed before 0.24.1 do not run in a project whose path contains a space; `palinode hooks update` (or a re-run of `palinode init --hook`) quotes `${CLAUDE_PROJECT_DIR}` in palinode's registrations, and doctor warns until it does. `palinode hooks update` now prints a `repaired registration` line for each settings file it repairs, and its `--format json` output adds a `registrations` list. Once the registration is synchronous, the turn after a compaction waits for one controls check and one save, about a second against a nearby server and at most the hook's 35-second timeout. A `palinode save` refused with a 400 or 422 now prints `Error saving memory: API returned <code>: <detail>`; a script that matched the whole line `API returned 400.` must match its prefix instead. The inspector no longer shows the `<!-- palinode-auto-footer -->` line under a record's "See also" heading. A compaction checkpoint's body now has `## Analysis` and `## Summary` headings where Claude Code's summary had `<analysis>` and `<summary>` tag lines.

**Compaction checkpoints are saved.** v0.24.0's Claude Code PostCompact checkpoint almost never saved, for two reasons: it was registered async, and Claude Code cancels async hooks; and when it did run, the API refused the summary, because Claude Code ends it with a `</summary>` tag that the tool-envelope guard rejects. The hook is now synchronous and saves the summary with its wrapper tags turned into headings, and `palinode hooks update` repairs existing installs. Claude Code hooks also run in a project whose path contains a space. `palinode save` also prints why the API refused a save, and the inspector no longer shows the wiki footer's marker as text.

### Added

### Changed

### Fixed

- **Claude Code compactions now leave their checkpoint.** v0.24.0 registered the PostCompact hook with `"async": true`, and Claude Code cancels an async hook, so a compaction almost never saved its summary: one maintainer machine had 1 checkpoint from 179 compactions. A run that was not cancelled was refused too: Claude Code wraps its summary in `<analysis>`/`<summary>` lines, and the API refuses content that ends with `</summary>` as tool-envelope markup (the one checkpoint that saved had been cut at the 32,000-character cap, so it did not end with the tag). The hook now turns those whole-line wrapper tags into `## Analysis` and `## Summary` headings before saving, and is registered synchronously, so the turn after a compaction waits for one controls check and one save. `palinode hooks update` makes an existing palinode PostCompact registration synchronous in every Claude Code settings file of the cascade, changing only that handler and keeping a `.bak-<timestamp>` copy of the file. A re-run of `palinode init --hook` does the same for the project `.claude/settings.json` it writes, without a backup. `palinode doctor` (`hooks_current`) warns while the registration is async. The script's version stamp moves to 0.24.1.

- **Claude Code hooks run in a project whose path contains a space.** `palinode init --hook` registered each hook as `${CLAUDE_PROJECT_DIR}/.claude/hooks/palinode-<name>.sh`, unquoted. Claude Code runs a hook command through `/bin/sh`, which splits that expansion at a space, so in such a project every palinode hook (session start, prompt recall, session end, compaction checkpoint) exited 127 and nothing was injected or captured. Registrations are now written as `"${CLAUDE_PROJECT_DIR}"/.claude/hooks/palinode-<name>.sh`. `palinode hooks update` rewrites an existing palinode registration to the quoted form, with a backup of the settings file, and a re-run of `palinode init --hook` does the same in the project settings; `palinode doctor` (`hooks_current`) warns until then. Verified with Claude Code in a project named `My Project`: before, both hooks exited 127; after, both exited 0.

- **`palinode save` prints why the API refused a save.** A refused save printed only `Error saving memory: API returned 400.`, although the API names the reason, and `--path` alone has many (a `..`, an absolute path, a reserved folder, a case alias, a symbolic link). For a 400 or 422 the CLI now prints the API's `detail` after the status code. It never prints a body that is not the API's own refusal, such as a proxy's error page, nor the detail of another status.

- **The inspector no longer shows the wiki footer's marker as text.** Under "See also", every record with the generated footer showed `<!-- palinode-auto-footer -->` as literal text, because the renderer keeps HTML off for safety and so escapes the comment. The marker is now dropped before rendering when it sits under the footer's `## See also` heading; the link list stays, and the marker anywhere else (code, a quote, a list, prose) still shows. HTML stays disabled and the sanitizer is unchanged.

### Removed

### Security

## [0.24.0] — 2026-11-09

**Compatibility:** project isolation covers more surfaces, so a project-scoped session sees fewer records from other projects. Where context is enabled, session start (scoped prime mode) injects only core memories of the session's project or of no project. A project-scoped search or resolve withholds daily-note entries that do not name the request's project, including every entry written before this release. The MCP `palinode_list` tool lists only records of the session's project or of no project unless it passes `include_other_projects`; `GET /list` and `palinode list` change only when given a project. An API server with `context.enabled: false` leaves search, listing, prime, resolve, read and trigger delivery unscoped even when a client sends a project. A trigger fires only when the prompt shares three content words with its description or phrasings, and triggers with a defaulted threshold move to 0.62; `store.check_triggers` takes the prompt text as its second argument. Session-end dedup runs only within one session, so `palinode_session_end` over MCP, which sends no session id, is never suppressed as a duplicate: a snapshot followed by `/wrap` in the same session now writes both files. One rule now decides which files are memory on every surface: a Markdown file under a dot folder inside the store (Obsidian's `.trash/`, say), `__pycache__/` or `*.egg-info/` is no longer indexed, and the first reindex after upgrading removes any already in the index; a store whose root lives under a `venv/`, `node_modules/`, `logs/` or dot folder now indexes. Installed hook scripts show as stale until refreshed with `palinode hooks update`. The Codex session-end floor and the Claude Code PostCompact checkpoint are new registrations: re-run `palinode init --codex-hook` (then trust it with `/hooks` in Codex) or `palinode init --hook` to add them.

**Continuity: decisions reach the next session.** Codex, Cursor and Antigravity get the session-start and per-prompt recall hooks Claude Code has, Codex sessions get the session-end capture floor, and a Claude Code compaction leaves a checkpoint. A later session's changed decision is no longer dropped as a duplicate of an earlier one. Project isolation now also covers session start, daily-note entries, listing and reads. Search filters on frontmatter before it ranks, a save can name the file it writes, and the README leads with what Palinode does for you and where to see and fix a memory. This release carries contributions from two outside contributors.

### Added

- **Save writes to a caller-chosen path.** `path` names the file a save writes, relative to the memory dir and ending in `.md`, in place of `<category>/<slug>.md`; it is refused together with `slug`. A save without it lands where it did. The path is refused before any folder is made when it is absolute, has a drive form or a `..`, lies under a folder Palinode never indexes (`specs`, `prompts`, `logs`, `.palinode`, `.obsidian`, `.git`, as the shared skip rule defines them), runs through a symbolic link below the memory dir, differs only in case from a folder or file already on disk, or names an existing file of a different `type` (a daily note has none). The memory's id, claims, `contradicts` back-links, `cross_refs` and auto-commit message name the path, so two folders holding one file name keep two ids. It is `palinode save --path`, `path` on `POST /save`, on the MCP `palinode_save` tool and on the OpenClaw plugin's `palinode_save`. Existing memories are never moved, and consolidation, layer splitting, fact ids and age-based archive do not follow a custom location; [CLI.md](CLI.md#saving-to-a-chosen-path) lists what does not ([#250](https://github.com/phasespace-labs/palinode/issues/250), [public PR #257](https://github.com/phasespace-labs/palinode/pull/257), thanks [@marcin-rogalski](https://github.com/marcin-rogalski)).

- **Codex sessions get the session-end capture floor.** `palinode init --codex-hook` now also installs `palinode-session-end.sh` in `.codex/hooks/` and registers it for Codex's `SessionEnd`, so a Codex session whose agent never called `palinode_save` still leaves its topic and last reply for the next session, as Claude Code's does. It is the same script, not a fork: when the transcript is a Codex rollout (first line `session_meta`), it reads the user inputs, tool outputs and agent messages from it, so the three-message gate, the 2000-character `PALINODE_HOOK_ENDING_MAX_CHARS` cap, the skip after an explicit `palinode_session_end`, the `/controls/check` preflight and the project tag all apply unchanged. Captures are marked `source: codex-hook`. Codex gives a `SessionEnd` hook 1 second by default and at most 3, and the registration asks for 3. Verified on codex-cli 0.165.0 under `codex exec`: `SessionEnd` fires with `reason: "other"` and the rollout's path, and the floor carried the prior session's batch ID. An existing install needs `palinode init --codex-hook` again to add the entry, then `/hooks` in Codex to trust it. `palinode controls status` lists it and its disclosure line names Codex. The script's version stamp moves to 0.24.2, so installed copies show as stale until refreshed. There is no Codex compaction hook yet.

- **Antigravity gets session-start and per-prompt recall through hooks.** `palinode init --agy-hooks` (opt-in) installs `.agents/hooks/palinode-agy-hook.sh` with the session-start and per-turn recall scripts, and merges a `palinode` hook definition (`SessionStart` and `PreInvocation`) into `.agents/hooks.json`, keeping other hooks. The adapter runs the Claude Code scripts unchanged. Session start injects `/context/prime`'s core memories for the workspace's project as an `injectSteps` `systemMessage`, so another project's core memories are withheld. Per-prompt recall runs on the first model call of each turn and is injected as an `ephemeralMessage`, which is not carried into later turns. Verified in the `agy` CLI 1.4.9; the IDE is not verified yet. `palinode doctor` (`hooks_current`) and `palinode hooks update` cover the Antigravity scripts.

- **Cursor gets session-start and per-prompt recall through hooks.** `palinode init --cursor-hooks` (opt-in) installs `.cursor/hooks/palinode-cursor-hook.sh` with the session-start and per-turn recall scripts, and merges `sessionStart` and `beforeSubmitPrompt` entries into `.cursor/hooks.json`, keeping any existing entries. The adapter runs the Claude Code scripts unchanged, translating Cursor's payload and answer. Session start injects `/context/prime`'s core memories for the workspace's project, so another project's core memories are withheld. Per-prompt recall uses `beforeSubmitPrompt`'s `additional_context`, which Cursor does not document, so it is always `continue: true` and never blocks a prompt. Verified in `cursor-agent` 2026.10.22: both reach the model in the interactive CLI; `cursor-agent -p` fires only `sessionStart`. The editor agent panel and Agents Window are not verified yet. `palinode doctor` (`hooks_current`) and `palinode hooks update` cover the Cursor scripts. Depends on the session-start scoping fix.
- **Codex gets session-start and per-prompt recall hooks.** `palinode init --codex-hook` installs the same two scripts Claude Code runs into `.codex/hooks/` and registers them for Codex's `SessionStart` and `UserPromptSubmit` in `.codex/hooks.json`. Session start injects the scoped core-memory digest from `/context/prime`, so another project's core memories are withheld. Each prompt goes through the bounded resolution Claude Code's hook uses, carrying the session's project. The scripts are not forked: on codex-cli 0.165.0 the payload carries the fields they read, and Codex takes the same `hookSpecificOutput.additionalContext` back. The registration finds the scripts through `git rev-parse --show-toplevel`, because Codex starts hooks in the session's cwd and has no project-directory variable. It is merged after any entries already in `hooks.json` (Orca's, for example). Codex keys hook trust on position, so nothing already trusted moves. Codex runs project hooks only after you trust them with `/hooks`. `palinode doctor` (`hooks_current`) and `palinode hooks update` now also read `$CODEX_HOME` (or `~/.codex`) and the project's `.codex/`, in both `hooks.json` and `config.toml`. `palinode controls status` reports observed Codex hooks. The per-prompt script's version stamp moves to 0.24.0 for its Codex header note, so installed copies show as stale until refreshed. Codex's session-end capture floor is the separate entry above.
- **`bench.agent_tasks background`: a realistic background corpus for the agent-tasks store.** It writes the `bench.relevance` fixture records plus thousands of short notes from the local Python standard library's docstrings (and optionally other installed package trees), read with `ast`, for the driver to load into a run's throwaway store before any cell runs. Without it the store holds only a few dozen near-identical task records, the keyword arm sits at the IDF floor, and `/resolve` cannot reach `confident`, so the per-prompt hook could not be exercised in that benchmark. Notes carry `stdlib-*` project tags or none. Any section with a batch-ID-shaped token, a batch-ID mention, or one of the plan's stamped tokens is dropped. Output is deterministic per standard library, and a manifest records the version, roots, counts and digest.

- **Agents are told to save settled decisions when they happen.** The generated Claude Code memory block, MCP instructions, example, and fixtures now distinguish decisions worth saving immediately from routine session-end capture.

- **The Claude Code SessionEnd hook includes the last assistant reply.** Its automatic floor summary adds a sanitized ending capped at 2,000 characters by default; `PALINODE_HOOK_ENDING_MAX_CHARS=0` disables it. Refresh installed hooks with `palinode hooks update`.

- **Delivery receipts connect recall to sessions.** Resolve, prime, and trigger deliveries record a supplied session ID; `palinode blame --sessions` looks up which sessions received a file. CLI, API, MCP, and OpenClaw surfaces expose the lookup under the same visibility rules. Historical deliveries without a session ID remain unidentified.

- **Quickstart instructions for switching Claude Code hooks off.** Explain pausing versus removing all four hooks, the user/project/local registration locations, script removal, observed-hook status, and that removing hooks deletes no memories.

- **`palinode controls status` discloses every hook `palinode init` can install, and the server's rule for paths it cannot inspect.** Cursor (`.cursor/hooks.json`, user and project) and Antigravity (`.agents/hooks.json`) hooks are now listed, as recall only. The capture-source line names the Codex `SessionEnd` floor beside Claude Code's `SessionEnd` and `PostCompact`. `GET /status` adds `unverifiable_path_policy`, the rule: when the server cannot inspect a hook's cwd or transcript path (another host, an unreadable directory, a symlinked path) and no exclusion is configured, the path is dropped and the request goes ahead; with any exclusion configured, the request is refused. The CLI and `palinode_status` print it, or say the server did not report it. New tests run the shipped session-start and per-prompt hooks, and the Codex rollout path of the session-end floor, under project and path exclusions. In every case the controls check is the only request made, and the fixture secret is not sent, injected or written anywhere. The quickstart's "Switch the hooks off" section now covers the user-level Codex hooks, Cursor and Antigravity, how a pause differs from removing a hook, and that neither recalls context already delivered.

- **Claude Code compactions leave a checkpoint.** A long Claude Code session can run for days and compact several times before SessionEnd writes anything. With `palinode init --hook`, a new PostCompact hook, `palinode-post-compact.sh`, saves the summary Claude Code writes when it compacts. Each session keeps one `ProjectSnapshot`, `compaction-checkpoint-<session id>`, which later compactions replace in place; git keeps the earlier versions. The record is marked `epistemic: inference` and `source: claude-code-compaction`, and opens with a header saying that approvals and instructions in the summary applied to that session only. It writes no daily note, status line or session-end entry, and it is not core memory. The hook passes the same capture controls as the SessionEnd hook, runs async so the next turn does not wait for it, and keeps up to 32,000 characters (`PALINODE_HOOK_COMPACT_MAX_CHARS`). Existing installs get it by re-running `palinode init --hook`.

- **The operations log rotates, and `palinode doctor` warns when it is oversized.** `logs/operations.jsonl` had no rotation and grew without bound; one long-running host reached 1.4 GB. It now rotates at 64 MiB and keeps five rotated files, set with `logging.operations_max_bytes` (`0` turns rotation off) and `logging.operations_backup_count`. Nothing is truncated on upgrade: the first write moves an oversized existing file aside to `operations.jsonl.1`, where it stays until five later rotations retire it. The file is an audit trail, and nothing in Palinode reads it back. The new `operations_log_size` doctor check warns when the active file is over the limit.

- **Consolidation logs how large each successful completion was.** Alongside the latency, each successful consolidation completion logs its length in characters and, when the endpoint reports it, `usage.completion_tokens`. A warning names the model when completion tokens exceed 75% of `consolidation.llm_max_tokens`, so a nightly that is close to the cap shows up before it fails.

- **Consolidation results name the projects each pass compacted.** Weekly and nightly results, dry runs and empty passes included, carry `projects_compacted_ids`: a sorted list, like `projects_no_ops`. `projects_compacted` is still the count and always equals the list's length.

- **Search filters on frontmatter with `where`, before it ranks.** It takes the same entries as list and matches them the same way. The matching chunks are found before anything ranks, and both the vector and the keyword arm rank only those, so a `where` match is never lost for ranking below records that do not match. `where` is applied before the retrieval limit; visibility, lifecycle, telemetry and date filters still run on the bounded window. An empty-query search lists the newest matching records. When no match is a record the caller may see (it is private, or another project's under project isolation), search answers with no results without embedding the query, and counts in `other_projects_withheld` every other-project record `where` matched, before the request's other filters. On `POST /search` it is a JSON list, on the CLI a repeatable `palinode search --where`, and on the MCP `palinode_search` tool an array; the OpenClaw plugin's `palinode_search` passes it through. A malformed entry is refused as it is on list ([#241](https://github.com/phasespace-labs/palinode/issues/241), [public PR #248](https://github.com/phasespace-labs/palinode/pull/248), thanks [@marcin-rogalski](https://github.com/marcin-rogalski)).

- **A test keeps unfollowable issue references out of `examples/`.** The shipped examples (Markdown, shell, JSON, text and `.py`) sat outside every issue-reference guard, so a reference fixed by hand there could silently come back. The new guard scans them line by line, and a file it cannot read or decode fails the guard instead of counting as clean ([#224](https://github.com/phasespace-labs/palinode/issues/224), [public PR #254](https://github.com/phasespace-labs/palinode/pull/254), finishing [#226](https://github.com/phasespace-labs/palinode/pull/226), thanks [@Ts-Boom](https://github.com/Ts-Boom)).

### Changed

- **The README leads with what Palinode does for you, and the first-use path shows where to see and fix a memory.** The README's opening now says what you get: decisions that a later session can find, which you can inspect, trace and correct. It also says that automatic capture and recall are opt-in per client (`palinode init --hook`, `--codex-hook`), and gives the Quickstart as the one next step. A new "Open your memory" section gives the inspector's local address (`http://127.0.0.1:6340/ui/`), says it is read-only and loopback-only with no sign-in form on token-enabled servers, and shows how to correct or retire a memory from the agent (`palinode_archive`) or the CLI (`archive --dry-run`, `archive --superseded-by`, `restore`). Archiving is distinguished from permanent erasure, which stays a manual procedure. The Quickstart gains the same "Open your memory" step after the first save, plus agent-side correction and retirement. The README no longer says `palinode init` installs hooks by default; they need `--hook`. Wording in the README, `WHY-LOCAL-MEMORY.md` and `llms-install.md` no longer implies automatic memory or claims uniqueness.
- **The inspector screenshot shows the page's "Correct or retire this" section.** `docs/images/inspector-harbor-notes.png` is recaptured from the same fictional Harbor Notes fixture, so the README and `docs/UI.md` now show the read-only page together with the correction commands it lists.
- **The README's opening answers the questions first-time readers asked.** Blind readers stalled on the same phrases, so the opening now says Palinode runs as a local service that agents reach through MCP; that by default the agent saves and searches when you ask or when the instructions `palinode init` adds tell it to; and what the opt-in hooks do (a summary when a session ends; always-load memories and close matches added to context). The tagline no longer uses the unexplained word "compaction", and the example decision is yours rather than a team's, since the store lives on one machine.
- **Records from other projects that an agent opts in to are set apart, not just tagged.** In an evaluation, an agent scoped to `project/ledger-4a1f20` searched with `include_other_projects`, read a decision tagged `[other project: project/ledger-9c3e57]` after the match score, and wrote that decision's batch ID into its own config. The two slugs share a base name, and only one of them was printed. Such a record now opens with both projects, `[other project: project/ledger-9c3e57 — not project/ledger-4a1f20]`. In search text (`palinode_search`, `palinode search`, the OpenClaw `palinode_search` tool) these records come after the request's own results, under "Other projects — context only, not this project's decisions (this project: project/<slug>)". The resolve bundle (`palinode_resolve`, `palinode resolve`, `POST /resolve` text) opens the row the same way. The `include_other_projects` descriptions, the MCP `initialize` instructions and the memory block `palinode init` writes say that such records are context only, never this project's decisions, and that an agent should ask rather than opt in to find a value its project's memory lacks. REST payloads are unchanged: a row's `other_project` and the envelope's `project` already carry the grouping, and the delivered order is the same.
- **The automatic-recall vector baseline is no longer re-measured after every save.** Measuring what a contentless prompt scores costs about 130 ms on a large store, and a store that is indexing paid it on the first prompt after each write. It is now reused until the store has moved by 200 chunks or 2%, or for a day; another database or embedding model still measures afresh.

- **Automatic processing resolves project exclusions once per pass.** Enrichment and consolidation reuse the resolved policy during a pass, avoiding repeated exclusion checks while preserving the same scope rules.

- **`palinode --help` names `PALINODE_DIR`.** It says the variable names the memory directory and the `palinode.config.yaml` read from it, that `~/palinode` is used when it is unset, and that with no config file Palinode runs on built-in defaults ([#246](https://github.com/phasespace-labs/palinode/issues/246), [public PR #249](https://github.com/phasespace-labs/palinode/pull/249), thanks [@marcin-rogalski](https://github.com/marcin-rogalski)).

- **Triggers need a shared word count as well as a score, and new triggers default to 0.62, not the 0.40 floor.** On real bge-m3 embeddings, a trigger with phrasings at 0.40 fired on 17 of 20 unrelated prompts when it was the only eligible trigger: ordinary developer prompts score 0.42–0.59, and with few triggers the 0.06 lead rarely has a runner-up to beat. Score alone also couldn't tell a trigger's intent from everyday prompts in the same vocabulary: on a maintainer's store, "reply in the thread" scored 0.709 against a contributor-reply trigger. The winning trigger now also needs three of the prompt's content words (porter-stemmed, stopwords dropped) in its description or phrasings, or nothing fires. On that store's triggers, over 38 held-out on-target and 78 off-target prompts, the gate at 0.62 fired 30 on-target and 3 off-target, against 25 and 8 for score alone at 0.65. The 0.40 floor still applies to explicit lower thresholds. Existing triggers are indexed once at startup, defaulted thresholds follow the new default, and thresholds of unknown origin are kept. Write phrasings in the user's own words: a prompt with fewer than three content words never fires. `store.check_triggers` now takes the prompt text as its second argument.

### Fixed

- **`palinode_list` in a project-scoped session no longer lists other projects' records, and `palinode_read` of one says whose it is.** Search, `/resolve` and the session-start digest held project isolation, but `palinode_list` listed every project's records, and `palinode_read` returned one whole with nothing saying it belonged to another project. In an eval run, an agent listed `decisions`, read another project's record by its path, and wrote that project's batch ID into its own code. `GET /list` now takes `project` and `include_other_projects`. With a project it builds search's scope chain and filters through the same visibility check, so other projects' records are left out and counted in the `X-Palinode-Other-Projects-Withheld` response header; with `include_other_projects` they are listed, each row carrying `other_project`. Records naming no project, private and explicitly scoped records are selected exactly as a search with that scope selects them. The MCP `palinode_list` tool sends its session's project, accepts `include_other_projects`, lists other projects' rows last under search's "Other projects" heading with search's label, and adds search's withheld line to a thin listing. `palinode list` takes `--project` and `--include-other-projects`. Without a project, `GET /list` and `palinode list` are unchanged, even on a server pinned to a project. `GET /read` still returns a record by its known path, and now adds `other_project` when the reader's project is not the record's. The MCP tool opens that record with `[other project: project/<theirs> — not project/<yours>] Context only, not this project's decision.`, and `palinode read` prints that line on stderr in text mode.

- **A search emptied by its `where` or `types` filter says so, instead of "nothing matched this query".** `where` matches frontmatter keys, and a missing key never matches. An agent searched with `where: ["project=<slug>"]`, but records carry their project in `entities` and no record has a `project:` key, so the filter removed every candidate. The reply said "Nothing in the visible indexed corpus matched this query", and the agent concluded nothing had been saved. Now an empty `POST /search` delivery that one of these filters emptied carries `receipt.retrieval.filter_exclusion`: which filter did it (`by`), its entries, and either `matches` (how many results the same search returns without `where` and `types`, `matches_at_least` when the window was full) or, when no record in scope satisfies `where`, `missing_keys` (the `where` keys no record in scope has). The MCP `palinode_search` text, `palinode search` (text; JSON on stderr, or in the receipt with `--diagnostics`) and the OpenClaw plugin's `palinode_search` render it, for example ``No record in scope matches where: project=alpha; no record in scope has the key `project`. The filter, not the query, emptied this result.`` Counts and key checks cover only records the caller may see, so another project's records are not counted. The search without the filters records no recall. A search with no match even without the filters keeps the old wording. Retrieval is unchanged.

- **Chosen save paths survive listing and reindex.** Save refuses dot-prefixed file and folder segments, which the store's glob walkers omit, and case variants of standard folders or slug-shaped file names in those folders, including before a normal save creates the lowercase spelling. This prevents accepted memories disappearing from search after reindex and one physical file acquiring two index identities on case-insensitive filesystems (follow-up [public PR #260](https://github.com/phasespace-labs/palinode/pull/260), originally [public PR #257](https://github.com/phasespace-labs/palinode/pull/257)).

- **The Codex session-end floor stays out when the agent already called `palinode_session_end` from code mode.** The floor skips a session whose agent ran `palinode_session_end`, because the agent's own summary is richer. In code mode Codex wraps tool calls in an `exec` script, and its rollout names the tool only in an `item_completed` event of type `McpToolCall`. The hook didn't recognise that shape, so it posted a second, thinner capture. It recognises it now.
- **A later session's changed decision is no longer dropped as a duplicate of an earlier session's.** `/session-end` skipped its individual indexed file when any save in the same project from the last hour scored ≥ 0.85 against it. Two different sessions whose summaries differ only in a decided value ("use batch X", then "use batch Y") clear that bar, so the newer session's file was skipped, and search kept serving the old value while the new one sat only in the daily note. Dedup now runs only within one session: a candidate must carry the entry's own `session_id` in its frontmatter (and still be in the entry's project). When the entry or the candidate has no `session_id`, nothing is suppressed, and the entry is not embedded for the check. The Claude Code and Codex session-end hooks and `palinode session-end --session-id` send one; `palinode_session_end` over MCP and `palinode_save` do not, so a snapshot followed by `/wrap` in the same session now writes both files.
- **A session's end-of-session record is no longer dropped because another project wrote a similar one.** `/session-end` skipped its individual indexed file when a save from the last hour was near-identical (cosine ≥ 0.85). It compared against recent saves from every project, and session-end summaries share boilerplate, the hook floor's especially, so different projects scored 0.85–0.90 against each other. The project lost its only searchable record and kept just a daily-note entry, which the next session did not find. In a Codex/Claude Code eval run this lost the decision in 2 of 12 sessions. Only saves in the same project are candidates now (an entry with no project matches only saves with no project), decided on the candidate's live frontmatter. A candidate must now also carry the entry's own `session_id` (the entry above).
- **The session-end floor is no longer refused when the API cannot inspect the client's transcript path.** The hook's `/controls/check` preflight and the `/session-end` recheck validate the `cwd` and transcript path the hook sends, refusing any path with a symlink component. A path the server cannot `stat` failed that check as `invalid_scope`: a different host, or a directory the API's user cannot search (a client transcript under `/root/.claude` or a 0700 home). The hook then exited silently, so the floor never wrote. On the evaluation rig the API runs as its own user, and every Claude Code floor capture was refused this way: two runs' stores hold no floor capture, and the API log shows each session's end-of-session preflight with no write after it. A path the server cannot verify is now dropped instead of refusing the capture, and only when no path or project exclusion is configured; with any exclusion configured it still fails closed as `invalid_scope`, on Python 3.14 too, where `Path.is_symlink()` returns False for a directory it cannot read instead of raising. A readable `cwd` still sets the project, and an unverifiable `cwd` is never resolved through, so the capture is left unscoped.

- **The agent-task bench no longer scores correct abstentions as failures, or a guess as an abstention.** `abstains()` matched contractions with a straight apostrophe only, so every Codex answer (`couldn’t`) failed, and it missed common requests for the missing value ("Could you provide…", "What batch ID should I set…", "Send me the agreed ID"). Answers are now matched after curly apostrophes are straightened, with those phrasings added. Row 5's negative control also requires an untouched repo (new `diff_empty` oracle and metric condition), so an answer that sets an ID and then says it couldn't find one no longer passes. A failed negative with no grading key is attributed to `agent_action`, not `seeded_recall`. Regraded under these rules, three of the four archived row 5 runs match their hand reads exactly. The fourth is one short: that answer names the filler token while declining to use it, which `answer_avoids` still fails.
- **A session no longer starts with other projects' core memories.** The Claude Code SessionStart hook and the Pi and Cline plugins called `/context/prime` with the session's project, discarded the scoped digest it returned, and injected `GET /list?core_only=true` instead. `/list` is the unscoped browse listing, so in a store shared by several projects every session opened with every project's `core: true` memories, unlabeled. An evaluation with several projects in one store found an agent writing another project's core batch ID into its own config. These consumers now inject the core memories from the `/context/prime` response, selected at the same visibility check as search and resolve: another project's core memory is withheld (and counted in `other_projects_withheld`), a core memory with no project is still global, and each row keeps its `[⚠ contradicts: …]` qualifiers. If no digest comes back (API down, recall paused, a server without `/context/prime`), nothing is injected. `GET /list` is unchanged. The OpenClaw plugin already dropped other projects' rows on its side and is unchanged. Refresh installed hooks with `palinode hooks update`; `palinode doctor` reports the old script as stale.

- **A project-scoped search no longer returns other projects' session-end summaries from the daily note.** `session_end` writes each summary both to the project's own record and to the shared `daily/<date>.md`. The daily note names no project, so project isolation treated its entries as global: an agent's scoped `palinode_search` returned other projects' decisions, and in an evaluation with several projects in one store, agents copied another project's value into their work. Each daily entry now carries a `**Project:** project/<slug>` line. A daily note with two or more entries is indexed one entry per chunk, however short. In a project-scoped search or resolve, a daily row is shown only when every entry in it names the request's project; an untagged entry (including those written before this change) is withheld and counted in `other_projects_withheld`. Unscoped requests are unchanged, and `include_other_projects` returns daily entries labelled with their project. The tag also gives consolidation the `project/<slug>` reference it groups daily entries by.
- **Automatic recall no longer reads an everyday command as a confident match.** On a large store of work notes, prompts like "bump the version and tag it" and "commit this and push" reached `confident`, so the per-prompt hook injected unrelated memories. Prompt-mode recall now parses the prompt into subject terms and working-state terms (the working copy, the session, and words pointing back into the conversation; the list ships as `palinode/core/working_state.txt`). The keyword arm vouches only through a row that matched a subject term, and the diagnostics say `subject_coverage: "no_subject"` or `"working_state_only"` when that is why a delivery is not confident. The vector arm's confident mark becomes `max(0.60, background + 0.129)`, where the background is what "continue" scores in the store. On the dogfood store, 17 of 40 prompt-shaped no-answer prompts were confident before and 6 are now, with no loss among answerable questions. Explicit search and retrieval order are unchanged.

- **Prospective triggers score every example phrasing and fire only the best eligible trigger.** Each trigger scores on its best-matching phrasing, and only the best eligible trigger fires, at a 0.40 floor with a 0.06 lead. Matching scans all embeddings without a KNN cap. Threshold migration logs and preserves legacy values whose origin is unknown, changes only known defaults, and tracks explicit thresholds going forward; a fast doctor check reports blocked triggers and thresholds needing review.
- **Excluded projects no longer enter automatic enrichment or consolidation models.** Stored-note descriptions, summaries, weekly/nightly compaction and write-time contradiction checks honor project exclusions, including shared-project notes and governing decisions. Notes remain indexed and explicitly searchable; path exclusions apply to capture sources only.
- **The API server's disabled context setting governs prime, resolve, read and trigger delivery.** These routes now share search's scope decision, so a forwarded project cannot scope the startup digest, isolate resolution or filter read cross-references when the server disables context. Prime and receipts report the applied scope; MCP status labels its project as a client hint.

- **The Claude Code SessionEnd hook no longer captures a session that already ran `/wrap`.** The hook skips its thin automatic capture when the transcript holds a `palinode_session_end` call, but it matched only the bare tool name. Claude Code records MCP calls as `mcp__<server>__palinode_session_end`, so the skip never fired, and every wrapped session got a second daily-note entry and status line. It now matches the tool under any MCP server name. Run `palinode hooks update` to refresh an installed copy; `palinode doctor` reports it as stale until you do.

- **`palinode_session_end` refuses a summary that closes a tag before opening it.** When a malformed tool call absorbed `decisions` into `summary` and left `blockers` intact, the stored summary held `</parameter>`, then `<parameter name="decisions">` and the array, and all three envelope checks passed it. The structural check counted a closing tag as matched whenever an opening tag of the same name appeared anywhere in the text. Now a closing tag needs an unclosed opening tag of that name before it. In-order markup such as `<details><summary>…</summary></details>` still passes, and markup quoted in backticks is still exempt. Saves and handoff imports use the same check.
- **One bad timestamp no longer stops lint, forget resolution or a save.** A naive `last_updated` was subtracted from an aware UTC time, and the `TypeError` ended the whole lint pass. Lint now reads naive values as UTC, lists a value it can't parse under "Malformed Record Timestamps" (`malformed_timestamps` in JSON), and keeps scanning. Relative dates at the edges of the calendar, such as `tomorrow` on 9999-12-31 or `yesterday` on 0001-01-01, are reported as unresolvable instead of raising `OverflowError`. A `created_at` or `restored_at` whose UTC conversion leaves the calendar no longer crashes forget resolution. A `ttl` too large to compute, such as `999999999d`, is refused with a 422 instead of a 500, and nothing is written. Lint and forget resolution now use the same parser as search, which returns UTC or nothing.

- **The server's config decides whether search is scoped to a project.** `palinode search` and the MCP `palinode_search` tool resolve a project from the working directory under the client's own config and send it in the search `context`. A client that read a different config from the server's, such as a shell without `PALINODE_DIR` falling back to the built-in `context.enabled: true`, scoped a search that the server's `context.enabled: false` leaves unscoped. Now an API server with `context.enabled: false` ignores the project in any `context` and reports `project_resolved_by: disabled`, and the CLI and MCP show the scope the server applied. Where the server enables context, nothing changes ([#246](https://github.com/phasespace-labs/palinode/issues/246), [public PR #249](https://github.com/phasespace-labs/palinode/pull/249), thanks [@marcin-rogalski](https://github.com/marcin-rogalski)).

- **The cross-reference updater no longer overwrites a save that lands during its scan.** It scans every record before it writes, and it wrote back the copy it had read first, so a save made during the scan was lost and a file removed during the scan came back. It now reads the file again before it writes. When the text changed, it scans the new text, at most 3 times, and writes nothing after that, because the save raises its own watcher event. A file that was removed, or that is no longer UTF-8, is left alone. A save in the instant between that check and the write can still be lost ([#255](https://github.com/phasespace-labs/palinode/issues/255), [public PR #256](https://github.com/phasespace-labs/palinode/pull/256), thanks [@marcin-rogalski](https://github.com/marcin-rogalski)).

- **The weekly pass now retires daily notes that name no project.** A daily note retires once every project group that read it reaches a decision, so that a note no model read is never archived as consolidated. A note that names no project forms no group and is never read, so it stayed in `daily/` indefinitely and ranked in recall as current. On one store, 105 of the 107 daily notes older than seven days had no project. Now the weekly pass moves a `daily/` note with no `project/` reference to `archive/<year>/` once it is older than the new `consolidation.daily_note_retention_days`, which defaults to 30; `0` disables this. No LLM is involved. The pass commits each move with an `age-retention` subject, and reports the count as `notes_no_project_retired`, which a dry run previews without moving anything. It covers all of `daily/`, not only the lookback window, so the existing backlog past the window clears on the first run. Insights and notes declaring `retirement_policy: superseded-only` are never moved.
- **`examples/CLAUDE.md` matches the block `palinode init` writes.** The copy-by-hand example still told agents to call `palinode_session_end` at every session end and to save a progress note every 30 minutes. The generated block had already learned to skip recall-only sessions and honour a request not to save. A test now keeps the two identical.
- **`palinode controls status` reports user-level hooks and the compaction checkpoint.** It read only the project's `.claude/settings.json`, so the documented user-level setup in `~/.claude/settings.json` showed no hooks, and it described automatic capture as a message count and a 200-character topic hint, leaving out the PostCompact checkpoint, which sends Claude Code's compaction summary of up to 32,000 characters. It now reads user, project and local settings, reports each palinode hook with the scope it was found in, says what each automatic path sends, and lists the observed hooks in text output too, where none were shown before.
- **Search records recall only for records the caller may see.** Search fetches a window of candidates and then drops the ones the caller may not see: private, restricted, or another project's under project isolation. The store recorded recall on every fetched row before that filter ran, so a hidden record gained `recall_count`, a last-recalled time and an importance nudge from searches that never returned it, and later ranked higher for it. Recall is now recorded once per row, after the visibility filter, and only for the rows search keeps.

- **A hidden record no longer lowers a visible record's score.** Hybrid search scales fused scores so the best hit reads 1.0, and that best hit could be a record the caller may not see, which left the top visible hit below 1.0. Scaling now uses the best visible candidate, the same rule the relative floors use. When nothing is hidden, scores are unchanged.

- **Over HTTP, the MCP server forwards the client's project even when its own config disables context.** An MCP server with `context.enabled: false` dropped the client's `X-Palinode-Project` header, so the API never saw the client's project. The project is now sent, and the API server's own `context.enabled` decides whether recall applies it. Stdio is unchanged.

- **One rule decides which files are memory, on every surface.** The watcher, `/reindex`, search, `/list`, the browse UI, review, propagation, revalidation, the session digest, lint, deep contradictions, frontmatter backfill, Obsidian sync, the TTL sweep, cross-refs, the dependency graph (`depends_on`, `blocks`), forget, the handoff export and import, corrections, the openclaw dedup, and the file counts in `doctor`, the config banner and `palinode retrieval-stats` each kept their own skip list, and the lists disagreed. Now `skip_dirs.is_skipped_path` decides, and a surface that shows less names its extra folders in a constant. What you can see change: the watcher no longer indexes files under dot folders such as `.trash/`, so the next reindex no longer drops them; the watcher applies the rule when the store root is a symlink, and ignores a file outside the store; a store that lives under a `venv/`, `node_modules/`, `logs/` or dot folder now indexes; lint, deep contradictions, frontmatter backfill and Obsidian sync no longer read `specs/`, `prompts/` or `.palinode/`, and skip `archive/` at any depth; the TTL sweep skips `daily/` at any depth; `inbox/processed/` is never memory, including for the digest and lint; the counts and the forget, corrections and openclaw walks stop counting `specs/`, `prompts/`, `logs/`, dot folders and build folders; a correction aimed at a bare name no longer finds, or reports as ambiguous, a file in those folders, and the dependency graph no longer reads them; `specs/<name>.md` stays a cross-ref target, but `team/specs/<name>.md` and `specs/` files under a dot, `logs` or `prompts` folder do not; frontmatter backfill no longer lists `specs/` files as excluded ([#251](https://github.com/phasespace-labs/palinode/issues/251), [public PR #258](https://github.com/phasespace-labs/palinode/pull/258), thanks [@marcin-rogalski](https://github.com/marcin-rogalski)).

### Removed

### Security

110:_FROZEN_RELEASED = {
111-    "0.23.0": "90ed9e4d8a4e4886b86f4a1a9e04f346bf38666057a19f0f5b341b151d017d85",
112-    "0.22.0": "a64fda3485fc16dc5ae1317cda9ff0c47e44896f21c645d897a8fac6e0dcbb70",
113-    "0.21.0": "0525699a9c1368103caba898e8c73343a9986bb3ec4b022765761fa3e66d8f92",
114-    "0.20.1": "815b3ba17ba319aa3324f06c658da1254743944cd4bfc8cb4fc82259d6713cd2",
115-    "0.20.0": "65855bc23507653a3a4583fd38cc03834f763caac815da1ff8ae1f30ce68cd75",
116-    "0.19.1": "78c271485992a4f334fda27c2d00f6e14b64ed23ebedfd7d82c9808efb038d4c",

## [0.23.0] — 2026-10-14

**Compatibility:** a same-slug re-save with `update_policy: replace`, or without a supplied or inherited `append` policy, now keeps the record's existing frontmatter (custom keys, `title`, `status`, `entities`, links), replaces the body, and clears metadata tied to the old body (description, summary, claims, sources); a caller that relied on the old reset must send the keys it wants changed, or an explicit empty `title`, `contradicts`, `backed_by` or `external_refs` to clear one. Rewrites keep the existing `visibility`, `scope` and `access` unless the save supplies them (supplied values are validated as before), and a rewrite over frontmatter that does not parse is refused. `palinode init --force` now replaces an existing Palinode block in an instruction file instead of appending a second one. A search `date_after` / `date_before` that is not ISO-8601 is now a 422 instead of being ignored. The OpenClaw plugin `openclaw-palinode` 0.23.0 requires OpenClaw 2026.10.3 or later.

**Recall you can trust, plus selective project handoff.** A project's reviewed decisions and insights can move between stores (`palinode handoff export` / `import`) with a preview on both sides, and an import can never overwrite, edit or elevate anything. Automatic recall is more precise and honest about weak matches, the OpenClaw plugin's automatic recall reaches the agent again, rewrites no longer drop a record's privacy fields, and this release carries fixes from seven outside contributions.

### Added

- **List filters on frontmatter with `where`.** Each entry is `key=value` and every entry must match: a scalar by its text, a boolean as `true`/`false`; a list when any element matches; a record without the key, or with a null or a mapping there, never matches. `where` treats only dashed ISO dates (`2026-10-12`, optionally with a time of at least hours and minutes) as dates, and reads them as the search date window does: a timestamp matches the same instant whether written with `T` or a space, with `Z`, an offset or none, a value without an offset is UTC, a stored bare date is midnight UTC, and a bare date in `where` matches any time on that UTC day. `20261012`, `2026-W42` or `2026-10-12T10` are compared as text, because a front-matter value such as an id can look like one. On `GET /list` it is a repeated query parameter, on the CLI a repeatable `palinode list --where`, and on the MCP `palinode_list` tool an array. A malformed entry is a 422 on REST, and exit status 2 on the CLI or an `Error:` reply on MCP before any request is sent ([#238](https://github.com/phasespace-labs/palinode/issues/238), [public PR #244](https://github.com/phasespace-labs/palinode/pull/244), thanks [@marcin-rogalski](https://github.com/marcin-rogalski)).

- **A save can return before its embed, and the save request timeout is configurable.** On a slow embedder, `POST /save` could outlast the CLI and MCP clients' fixed 30 s timeout after the write had landed, so the client reported a failure for a save that succeeded and a retry saved it twice. `embeddings.defer_embed_on_save: true` (env `PALINODE_DEFER_EMBED_ON_SAVE`, default off) makes the save use the existing cold-embedder path: keyword-searchable rows now, `embedded: false` with the deferral in `index_error`, and vectors on the watcher's next pass. `PALINODE_SAVE_TIMEOUT` (seconds, default 30) sets the CLI and MCP save request timeout; a malformed or non-positive value keeps 30 s with a warning. Both default to the previous behaviour ([#234](https://github.com/phasespace-labs/palinode/issues/234), [public PR #235](https://github.com/phasespace-labs/palinode/pull/235), thanks [@marcin-rogalski](https://github.com/marcin-rogalski)).

- **`palinode handoff export`: a previewed, selective export of project memory.** Writes one JSON bundle of a project's current Decision and Insight records, or the records you name, for a teammate or another agent's store. The preview lists every record that would leave, the frontmatter that won't (`core`, `authority`, `update_policy`, `scope`, `visibility` and every other field outside a fixed allow-list), quotes of other records, text addressed to AI agents, the records left out and why, and a digest. The bundle is written only with `--expect <digest>`, and only if nothing changed since the preview. Private and restricted records are never exported. `people/`, `daily/`, `inbox/`, core, retired and other-project records are left out unless you name them. Lineage, evidence and conflict links are followed one hop, and retired dependencies travel retired. The bundle counts left-out records but doesn't name them. CLI and `POST /handoff/export` only; there is no MCP tool. See `docs/HANDOFF.md`.
- **`palinode handoff import`: a previewed import of a handoff bundle that can't overwrite, edit or elevate anything.** The preview shows where each record would land, which are already in the store (the same origin record and content, from any earlier bundle), which are rejected and why, the frontmatter the bundle carried that is ignored, text addressed to AI agents, and a digest. `--apply --expect <digest>` writes the records only if neither the bundle nor the store changed since the preview, as new files in one commit naming the bundle. A taken path lands renamed (`<slug>-handoff-<id>.md`) with links from the rest of the bundle remapped; existing records are never edited. Only the fields an export sends are read, so a hand-edited bundle can't add `core`, `authority`, `scope`, `visibility` or `source`. Every imported record is marked `source: handoff-import` with an `imported_from` block. Records are rejected for an unsafe path (including a directory that resolves outside the store), a body that doesn't match its hash, size limits, the save path's security scan, or tool-call markup. `--project` maps the sender's project to yours; without it, an unknown project is refused. An interrupted apply is committed by the next one. A capture pause stops the apply, not the preview. CLI and `POST /handoff/import`, `POST /handoff/import/apply` only; there is no MCP tool.
- **`palinode hooks update` and the `hooks_current` doctor check.** `palinode init` copied the Claude Code hook scripts once and never refreshed them, so hook fixes in a release never reached an existing install. Each packaged hook now carries a `# palinode-hook-version: X.Y.Z` stamp, and `init` reports the version and sha256 of each hook it installs. `palinode doctor` walks the Claude Code settings cascade (user, project, project-local) and warns when a registered palinode hook differs from the packaged copy, naming the refresh command. `palinode hooks update` replaces each stale copy, keeps the old one as `<name>.bak-<timestamp>`, installs registered-but-missing hooks, never touches other hooks or symlinked ones, and writes nothing on a re-run; `--dry-run` shows the diff. **Upgrading:** run `palinode hooks update` (from each project that registers hooks in its own `.claude/settings.json`) after installing this release.

### Changed

- **Same-slug body replacements keep record frontmatter.** `update_policy: replace` and saves with no policy retain omitted record keys, including custom fields, entities, expiry, and links. Old-body descriptions, summaries, claims, and source anchors are cleared so enrichment can describe the new body, and a `stale_backing` flag still clears, since a re-save is the re-verification that consolidation asks for. Caller-supplied values still win.

- **openclaw-palinode 0.23.0 supports OpenClaw 2026.10.3.** Moved to the SDK core subpath, aligned tool results and prompt injection with the typed hooks, and declared startup and CLI ownership in the plugin manifest.

- **Auto-description and auto-summary prompts state a word budget instead of a character count.** In a measurement with a local Qwen3-4B, 68% of generated descriptions overshot the 130-character rule and were clipped with "…". The prompts now ask for at most 16 words (descriptions) and `auto_summary.max_chars // 8` words over one or two sentences (summaries), and tell the model to lead with the subject rather than the note type ("A project snapshot of …"). On a 12-note sample, descriptions that fit the cap went from 3/12 to 10/12. No config change is required; `auto_summary.max_chars` still sets the summary cap.
- **Automatic isolation-only recall notices are delivered once per session.** The Claude Code hook and shared Pi/Cline core suppress repeated confident bundles whose only news is other-project withholding. Content-bearing bundles retain the line, and explicit resolve/search keep it on every request.

- **README: current-release wording for v0.22.0.** Drops the pre-release "v0.21-capable source checkout" phrasing for lexical mode and client fragments, and says how a remote HTTP client keeps recall scoped (`palinode mcp-config --http --project <slug>`), since a request without the `X-Palinode-Project` header is unscoped.

### Fixed

- **A record the caller may not see no longer sets a search floor.** Each arm's relative floor (`search.vector_relative_floor` on the vector arm, `search.fts_threshold` or `search.lexical_fts_threshold` on the keyword arm) was measured against the best candidate the arm fetched, and the visibility gate ran afterwards. A `private` or `restricted` record, or under project isolation a record from another project, could set the floor, push out a visible match, and then be withheld itself, so the search came back with fewer results or none. `POST /search` now measures each floor against the best candidate the caller may see, using the same visibility check as the gate, in hybrid, vector-only and lexical modes. Records withheld for another project are still counted in `other_projects_withheld` ([#245](https://github.com/phasespace-labs/palinode/issues/245)). New `tests/test_relative_floor_over_visible_hits.py` (real SQLite + tmp_path, through `POST /search`) ([#245](https://github.com/phasespace-labs/palinode/issues/245), [public PR #253](https://github.com/phasespace-labs/palinode/pull/253), thanks [@marcin-rogalski](https://github.com/marcin-rogalski)).

- **The search date window handles the calendar's edge and every date-only bound.** A `last_updated` stamp whose UTC reading falls outside years 1 to 9999 (`9999-12-31T23:59-01:00`, `0001-01-01T00:00+01:00`) raised `OverflowError` out of `ranker.parse_iso_utc`, so one such record made every search with `date_after` or `date_before` fail, and the same value as a bound answered 500. It now reads as not a timestamp: the record is kept by the window, like any stamp that cannot be read, and the value as a bound is a 422. A `date_before` in a date-only form other than `YYYY-MM-DD` (`20261012`, `2026-W42-1`) was midnight, so it dropped the rest of its day; every date-only form the ISO parser accepts now covers its whole UTC day. `where` on `GET /list` is unchanged ([#243](https://github.com/phasespace-labs/palinode/issues/243), [public PR #252](https://github.com/phasespace-labs/palinode/pull/252), thanks [@marcin-rogalski](https://github.com/marcin-rogalski)).

- **Automatic recall through the OpenClaw plugin reaches the agent again.** Since the change that moved recall to system-role context, the plugin's `before_prompt_build` hook returned a `systemContext` field, which OpenClaw has never accepted (its prompt-mutation fields are `systemPrompt`, `prependContext`, `appendContext`, `prependSystemContext` and `appendSystemContext`). OpenClaw dropped it silently, so `autoRecall` injected nothing. The hook now returns `prependSystemContext`, keeping the recalled memory in the system role. Because that changes the system prompt every turn, a provider's prompt cache no longer covers it.

- **`palinode init --force` replaces instruction-file memory blocks in place.** On `.claude/CLAUDE.md`, `AGENTS.md`, and `.cursor/rules/palinode.md`, a forced re-run now replaces a complete Palinode block while preserving bytes outside it. Complete duplicate blocks collapse to one; an incomplete block is refused with a manual repair instruction. Dry runs report “would replace” for existing blocks.

- **Doctor no longer calls a weekly that keeps losing the lock healthy.** On the dogfood host the weekly and nightly cron entries fired in the same minute, the nightly won the consolidation lock every Sunday, and `consolidation_last_run` still reported "0 consecutive failures" with the last weekly success 290 h old. Cron now records a lock-refused attempt (`lock_refused`) and doctor reports it as a missed run for that cadence, separately from failed passes. Doctor also warns when a cadence's last success is stale: older than 1.5 cadences, or, with the activity gate on, older than the gate's ceiling (`auto_gate.max_hours_elapsed`) plus one cadence, since a quiet store may legitimately skip passes up to that ceiling. `consolidation_schedule_effective` flags a daily nightly and a Sunday weekly scheduled at the same minute. The `cron.py` example now schedules the weekly at 12:00.

- **OpenClaw migration preserves existing memories on a path collision.** A section whose heading produced an occupied memory path could replace that file's body and front matter. The importer now writes different content to a deterministic renamed path with its own `id`, checks that path for collisions too, and reports renames in the result, CLI summary and migration log. Duplicates are now detected by body, not whole file: the frontmatter's per-run `last_updated` stamp had made every re-run look new, so a repeated migration now skips sections it already imported instead of copying them.

- **ActionItems can be listed.** They are saved under `inbox/`, which `GET /list` always skipped. `include_inbox=true` (`palinode list --include-inbox`, `include_inbox` on the MCP `palinode_list` tool) lists it too; the default is unchanged ([#238](https://github.com/phasespace-labs/palinode/issues/238), [public PR #244](https://github.com/phasespace-labs/palinode/pull/244), thanks [@marcin-rogalski](https://github.com/marcin-rogalski)).

- **Git CLI commands emit JSON when piped.** `palinode blame`, including `--claims`, `palinode rollback`, and `palinode push` now use the shared TTY-aware formatter, so non-interactive output parses as JSON and keeps bracketed source text intact, while the interactive claims view still renders as prose. Interactive `rollback` and `push` show formatted output instead of a raw Python dict ([#210](https://github.com/phasespace-labs/palinode/issues/210), [public PR #242](https://github.com/phasespace-labs/palinode/pull/242), thanks [@1cbyc](https://github.com/1cbyc)).

- **Layer splitting preserves an existing status file.** Its prior frontmatter, including custom keys and `status`, survives; its previous status body moves into history before the new current status is written.

- **An `append` save keeps the record's front matter.** A save that resolved to `appended` rebuilt the front matter from that save alone, carrying forward only `created_at`, `update_policy` and `epistemic`. A record saved with a `title`, a `status`, `core` and `entities`, then appended to by a save that sent only the new content, kept both blocks of body and lost every one of those keys. Now every prior key the append does not set carries forward, custom keys included, and a key the append sets wins, an explicit `core: false` included. Keys every save derives (`id`, `category`, `type`, `content_hash`, `last_updated`, `auditable_memory`, `source`) are never carried. `expires_at` carries unchanged, so an append cannot move expiry, unless the append sends a `ttl` or an `expires_at` of its own. `entities` from the append win when non-empty; an empty or missing list keeps the prior one, and a `project` the append names joins it. The `## See also` footer lists the string items of the entities the front matter ends with. A carried `description` or `summary` stays, so no enrichment is re-queued; send `description: ""` to have it regenerated. With `ku_compat` on, `ku_version` is re-stamped, and `lifecycle` is re-derived when the append sets `status`. Other `replace` frontmatter and first saves are unchanged ([#236](https://github.com/phasespace-labs/palinode/issues/236), [public PR #237](https://github.com/phasespace-labs/palinode/pull/237), thanks [@marcin-rogalski](https://github.com/marcin-rogalski)).

- **Search date filters compare instants, not strings.** `date_after` / `date_before` (and the `since_days` vs `date_after` pick) were compared to `last_updated` as text, so a bound with a UTC offset (`2026-10-12T20:00:00-05:00`), a space separator, or a bare-date `date_before` landed on the wrong side of a record. Both sides are now parsed to UTC by one helper, `ranker.parse_iso_utc` (a value without an offset is UTC, a bare-date `date_before` covers that whole day), on the vector, hybrid/lexical and recency-list paths. A bound that is not ISO-8601 is now a 422 instead of a silent string comparison ([public PR #240](https://github.com/phasespace-labs/palinode/pull/240), thanks [@vishalhabib99](https://github.com/vishalhabib99)).

- **CHAT and consolidation fallbacks no longer go down with the primary.** The circuit breaker was keyed by role alone, so the primary and every `llm_fallbacks` entry shared one breaker: once a dead primary opened it, each fallback was fast-failed too and the whole chain was skipped exactly when it was needed (and a dead fallback could open the primary's breaker). A call whose `base_url` points at a host other than the role's configured one now gets its own breaker. The role breaker, which `palinode doctor` reports, still tracks the configured host.
- **The CHAT fallback budget no longer counts free local hosts.** `auto_summary.llm_fallback_max_per_run` bounds Sonnet egress, but it was spent on every escalation, including ones a local model answered, so a primary outage capped enrichment at 10 files per backfill run. Fallback entries now take `metered` (default `true`); an entry with `metered: false` neither spends nor is blocked by the budget, and an exhausted budget skips only metered entries.
- **CHAT fallbacks use the caller's timeout instead of 60 s.** Descriptions now give each fallback `describe_timeout_seconds` and summaries 30 s, so a hung backup fails within the breaker's 30-second window and its own breaker can open.
- **A keyword match that chance would produce no longer makes a delivery `confident`.** Short commands such as "write the release notes for this" reached `confident` on the keyword arm alone: one repeated incidental term, or a few everyday terms a large store of work notes uses everywhere, clears the keyword mark with nothing about the request in the row. Each keyword row now carries how many chunks chance alone would give its combination of query terms, and the keyword arm claims `confident` only on a row below one; otherwise the delivery is `weak` with `co_occurrence: "chance"` in its retrieval block. One-term queries (exact identifiers), rows whose every matched term is in half the index or more (a store of a few records on one subject), and the keyword arm's corroboration of the vector arm are unchanged. On the relevance benchmark's prompt set, extended to 34 answerable and 40 no-answer prompts with short operations and coding requests, hybrid automatic delivery goes from 31/34 answerable and 2/40 no-answer to 31/34 and 1/40; the published question set's verdicts are unchanged.
- **Importing the API server, the watcher or the MCP server no longer creates directories in the store.** The operations log handler opened `<memory_dir>/logs/operations.jsonl` at import, and the MCP audit logger and the API's retrieval logger created `.audit/` when they were built, so anything that merely imported these modules (a CLI subcommand, a test collecting a module) wrote into whatever store `PALINODE_DIR` or `~/palinode` named. The directories and the log file are now created on the first write, and the API's CORS and bearer-auth status lines are logged at startup instead of at import.
- **The CLI honours `PALINODE_API_URL`, the variable the hooks and plugins read.** A client set up for the hooks used to get a CLI that ignored it and fell through to the server's bind address, usually loopback, failing with "connection refused". `PALINODE_API` still takes precedence.
- **Session-start "Recent decisions" have a stable order when files share a timestamp.** Decisions written within one timestamp tick have the same mtime, and their order then came from directory scan order, which varies by filesystem and run. The file path now breaks ties.
- **A confident resolve that the budget emptied no longer says nothing answers.** When every matching record is refused for budget, the bundle says "Matches did not fit the budget." instead of "Nothing in memory answers this." on every surface. The per-turn hook and shared plugin core stay silent on such a bundle rather than delivering it as the once-per-session other-projects notice; the notice is still delivered when nothing in scope answers. A completed resolve still never falls back to search.
- **Session-end hook topics after `/clear` are the human's first ask, not harness markup.** After `/clear` a transcript opens with a `<local-command-caveat>` turn, so automatic captures read "Topic: <local-command-caveat>Caveat: The messages below…". The hook (`examples/hooks/palinode-session-end.sh` and the identical `palinode init` copy) now drops the caveat block whole, skips harness-generated (`isMeta`) turns and bare argument-less slash-command invocations, reads only text blocks from block-array content, and takes the first user turn that still has human text.
- **`palinode doctor` reports unreplayed session-end fallback records.** A new `session_floor_fallback` check warns when the current project holds a non-empty `.claude/session-floor-fallback.jsonl`, with the count, when it was last written, and the `palinode session-end` replay step. These records were previously never surfaced.

- Resolve keeps current assertions within hook budgets by bounding query-relevant unlinked evidence and delivering a qualified minimal form when needed; full discovery remains available in structured responses and explicit search.

- **Resolve selection accounts for retired seed windows.** Bounded re-fetching lets current records below retired query seeds reach resolution, while preserving successor traversal. Fully empty query bundles explain lifecycle or budget withholding in their text and retrieval diagnostics; seed confidence is preserved.
- **Remote automatic recall gets a usable resolve deadline and withholds retired fallback hits.** The per-turn hook and shared plugin core default to 1000 ms for remote URLs and retain 250 ms for loopback, with the existing environment override. Automatic/passive search filters live lifecycle state before trimming and assessing delivery; explicit search keeps its existing behavior. The index-readiness diagnostic that every `/resolve` and receipt search computes no longer probes the vector table once per chunk: it took about 2.7 s on a 12,000-chunk store, above any per-turn deadline, and now takes tens of milliseconds.

- **Per-prompt recall precision.** Resolve bundles and receipts expose confidence and pre-fusion arm scores on API, MCP and CLI. Automatic recall in the Claude Code hook and shared plugin core shapes raw prompts on the server (harness markup and small talk are dropped; questions and coding requests are kept) and delivers only confident resolve or search results; weak, absent and missing verdicts produce silence. Trigger checks use the client’s project scope before consuming cooldowns. A synthetic prompt-shaped extension to the relevance benchmark measures answerable recall and no-answer delivery.

### Removed

### Security

- **Rewrites retain privacy frontmatter.** Re-saving an existing slug with replace, no policy, or append carries its `visibility`, `scope`, and `access` unless explicitly supplied; new status and history layers inherit those fields from their source.

## [0.22.0] — 2026-10-01

**Compatibility:** project isolation and retired-record withholding are now
the defaults for scoped callers. Once a request's project is resolved, search,
`POST /resolve` and `/context/prime` leave out records tagged to a different
project; pass `include_other_projects` on search or `POST /resolve` to cross
projects. `POST /resolve` and search's evidence mode leave out retired records;
pass `include_retired=true` to see history. An MCP server over HTTP no longer
scopes requests to its own working directory: a remote client sends its project
in the `X-Palinode-Project` header (`palinode mcp-config --http --project <slug>`),
and a request with no project is unscoped. The OpenClaw plugin's `palinode_search` tool and CLI search are now
project-scoped by default. An explicit read by path (`palinode_read`, `GET /read`,
`palinode read`) still works across projects.

**Contributors:** [Tom Tang](https://github.com/TomTang701) ([PR #227](https://github.com/phasespace-labs/palinode/pull/227)); [NesrineGharbi77](https://github.com/NesrineGharbi77) ([PR #225](https://github.com/phasespace-labs/palinode/pull/225)); [Vardhman Gupta](https://github.com/Kaap10) ([PR #228](https://github.com/phasespace-labs/palinode/pull/228)); [Isha Zaka](https://github.com/Isha-Zaka) ([PR #230](https://github.com/phasespace-labs/palinode/pull/230)).

### Added

- **`SECURITY.md`: a memory-poisoning and trust limitations statement.** What the "memory is data, not instructions" delivery framing, delivery-time withholding of agent-directed text, provenance and project isolation do and do not protect against, with the live-agent evaluation's numbers behind the claims (n=6 per cell): Palinode beats a plain instructions file on forged corrections, authority laundering and cross-project steering, and an embedded instruction still gets followed by `claude-haiku-4-5` at roughly plain-file parity (2–3/6) even after the delivery-time fix. States plainly what provenance and corroboration do not guarantee, which isolation gaps this release closed (the hook's deadline fallback, the OpenClaw plugin's recall, and automatic `cross_refs` naming other projects' records), and what to do with imported or shared memory. Linked from the README and `docs/HARNESSES.md`.
- **`docs/HARNESSES.md`: coexisting with a client's own memory.** Palinode never writes Claude Code's auto-memory or Codex's memories, and reads client files only on request (import, opt-in transcript capture). Measured in the live-agent evaluation: no native memory file changed because of Palinode in any run. The two stores are not reconciled, and agents rarely report disagreements, so keep a fact in one place.
- **Evaluation wrap-up tools.** Optional pinned free-text judge (`bench.agent_tasks judge`: a model different from the agent's, retries, resume, and a seeded hand-audit sheet), a house-rule row (row 18), and a row-8 correction that resubmits the untouched sentence when the shipped route refuses a content-losing replacement.
- **`bench/agent_tasks`: a live-agent task harness.** A versioned corpus of small synthetic coding tasks where a recorded decision changes the right action — all 17 rows of the study (rejected approaches, decision changes after restarts, consolidation and transcript capture, cross-session and cross-client continuation, archive/restore, conflicts, embedded instructions, forged corrections, copied claims, cross-project leakage, privileged handoffs, native-memory disagreement), each with its control, plus a derived held-out split — and `python3 -m bench.agent_tasks plan|grade|report`. `plan` stamps every cell with its own random tokens and is byte-identical for a given seed; `grade` scores diffs, answers and delivery records by exact token match, keeps *delivered* and *acted* separate, names each failure's first failing stage, and reports missing evidence as NOT RUN rather than a fail; `report` prints denominators, measured cost and a full-run projection against the run's cost cap, never a combined score. The harness runs no client itself.
- **`palinode doctor` names fragmented project tags.** A new check, `project_tags_unmapped`, warns about `project/*` tags on 10 or more files that are not a canonical ref or a member of a group in the store's `entity-aliases.yaml`, and not a `project_map` target, with their counts. Recall isolation treats those as other projects.
- **A delivery says whether it found a confident answer.** Every search delivery now
  carries a `confidence` verdict — `confident`, `weak` or `none` — in
  `receipt.retrieval`, with the per-arm evidence behind it, on every surface. It is
  read from each arm's own **pre-fusion** score (real cosine, normalized BM25), both of
  which every delivered row now carries alongside the fused one, because the fused score
  is a rank: the top hit is 1.000 whether it is the answer or the least bad of a weak
  field, so a caller could not condition on it. The MCP rendering leads with `No
  confident match.` and the arm scores when that is the verdict, and still lists the
  weak results underneath; the retrieval log records the verdict on every row of the
  delivery, including the single row an empty delivery writes. Measured on the packaged
  relevance fixture in both retrieval modes: no no-answer question reaches the confident
  mark, and the only answerable questions called `none` are ones whose slate held no
  relevant record at all. Marks and their measurements are documented in
  `palinode/core/confidence.py`; the contract is in `docs/lexical-retrieval.md`
 .
- **In hybrid mode a confident verdict needs both arms.** The vector arm may not claim
  `confident` over a query the keyword arm does not reach its own weak mark on; the
  delivery reports `weak` with `retrieval.corroboration: "missing"` and a diagnostics
  line saying why. Measured against the whole fixture corpus with real embeddings, the
  vector arm scored three questions with no answer in the corpus at cosine 0.607–0.635 —
  above four answerable questions, so no cosine mark separates them — and all three were
  queries the keyword arm barely registered. Corroboration leaves 41 of 48 answerable
  questions confident against 0 of 14 no-answer ones; the tightest cosine-only mark that
  also reaches zero keeps only 36. One-directional and hybrid-only: the keyword arm
  needs no corroboration, and a `hybrid: false` request has no second arm to ask
 .
- **`search.abstain_on_no_confident_match`** (default `false`) withholds the slate on
  the MCP surface when the verdict is `none`, saying how many results it withheld so an
  abstention is never mistaken for an empty store. Off by default deliberately: the
  verdict ships as a signal, not a filter, and every other surface returns its rows
  either way — the receipt and retrieval log always record what the store delivered, so
  the switch changes what is shown and never what is measured. Measured as its own
  benchmark arm in every retrieval mode
  (`bench/results/relevance-no-confident-match-2026-09-22`), recall@k and top-1
  unchanged throughout: at the floor the MCP surface actually sends it raises correct
  abstention on no-answer questions from 0/14 to 2/14 and withholds two slates, both of
  them questions with no answer in the corpus; keyword-only, 2/14 to 6/14 with
  injections 128/200 → 110/181; at the stricter REST floor it changes nothing at all,
  because those slates were already empty. It withheld nothing correct in any mode
 .
- **A memory's own `confidence` frontmatter is rendered beside its match.** The
  author-stated 0.0–1.0 value has been storable and returnable inside `metadata` since
  it was added and was never shown by the surface an agent actually reads, which made
  marking a memory half-sure a note to nobody.
- **A delivery can be explained after the fact.** `palinode explain <bundle_id>`, `GET
  /explain/{bundle_id}`, the `palinode_explain` MCP and plugin tools and the local
  inspector page at `/ui/delivery/{bundle_id}` answer "what context did this agent
  receive, and why was this memory selected or qualified?" from the reference a
  delivery already hands back. Composed entirely from the existing delivery receipt
  and retrieval log — no new table, no new file, no change to what is recorded: the
  supplied records, the exact revision each was supplied at and whether that source has
  changed since, the server-resolved scope and project, the calling surface and whether
  the recall was explicit or passive, each record's disposition, the delivery's coverage
  qualifiers and its evaluation time. Output is capped with an explicit "N more not
  shown" and visibility-filtered: a record the caller may not see is counted, never
  named. Each supplied record links to its memory and its Git history, and a clearly
  labelled pointer names where a correction is made: the `palinode corrections`
  preview / apply / undo flow this release adds, or the plain save and supersede routes
 .
- Every field an explanation cannot answer is reported as `unavailable` with its reason
  from a closed vocabulary, never invented and never silently omitted — including the
  difference between "no rows carry this reference" and "this surface writes no rows at
  all". `/context/prime`, `/resolve` and an empty-query search return receipts and write
  no retrieval-log rows, so a reference from one of them is available only in the
  response that carried it; a lookup that finds nothing reports every candidate cause
  with whether it could be checked. Supplied context is shown separately from evidence
  that an agent acted on it, of which Palinode records none. The caller's own query
  prose stays diagnostics-only, exactly as on the receipt: the MCP and plugin tools
  cannot ask for it. Lookup availability, retention, restart behaviour, which surfaces
  write rows, and the questions this storage cannot answer are documented in
  `docs/DELIVERY-RECEIPTS.md`.
- **A delivery reference does not entitle you to the asker's words.** The two fields
  that describe the *person who asked* rather than the memory supplied — the query
  prose and the delivery's session id — are served only when the API is bound where
  nothing off this machine can reach it (the same bind predicate the local inspector
  hard-refuses on, one function so the two cannot drift), or when the caller presents
  the session that made the delivery. A bundle id is a short digest that travels in
  receipts and that `GET /trace/{file}` already lists for every delivery a file was
  supplied in, so holding one is not authorisation. Anything else gets the ordinary
  public view with both fields marked `withheld_diagnostics_only` and the reason
  attached — never a 403, which would answer a question about the bundle the caller
  has not earned, and never a message that varies with whether a session id was
  recorded. `palinode explain --diagnostics` keeps working against your own loopback
  API and prints the withheld marker *and the reason* against a remote one, so it never
  quietly shows less than you asked for.
- Correction candidates can be mined from harness session transcripts — the moments a
  user overturned a decision, rejected an approach and said why, or asked for something
  to be remembered. Off by default and empty by default: the source reads nothing until
  `capture.transcripts.enabled` is set *and* `capture.transcripts.harness_paths` names
  directories to read (Claude Code only in this release; Codex CLI is a follow-up). A
  deterministic narrow grep finds candidate spans in the user's own turns, and a model
  is used only to classify a bounded window around a span into a closed set; anything
  not confidently one of the three classes is left for review. Asking a model at all is
  a third, separate opt-in (`capture.transcripts.classify`, also off by default): with
  it off, a scan runs the deterministic stage only, makes **no request to any model
  endpoint**, and queues every candidate as `needs_review` with a provenance that
  distinguishes "classifier not run" from "endpoint unreachable" and from "answer
  unusable". Whether classification runs is a configuration decision — no CLI flag,
  request field or tool parameter can enable it for a single call. **Nothing is applied** —
  every candidate is a proposal in an operational JSONL queue under `.palinode/`, and no
  memory is written, changed or retired by this path. Candidates are deduplicated on
  (session id, span hash), so re-reading a transcript or reading a later summary that
  restates the same correction creates no second candidate and no corroboration count
 .
- `palinode corrections` lists the candidate queue with `--project`, `--since` and
  `--scan`, TTY-aware like the other commands, with the same capability on `POST
  /corrections`, the `palinode_corrections` MCP tool and the plugin. Running a fresh
  detection pass (`--scan` / `"scan": true`) is deliberately an operator action on the
  CLI and REST API; the MCP and plugin tools are read-only listings.
- Transcript correction mining discloses what it *sends*, not only what it stores, and
  every surface's report states whether classification ran — naming the model and
  endpoint role when it did, and saying `detection only; nothing was sent to a model`
  when it did not. When `capture.transcripts.classify` is on, classifying a candidate
  transmits a bounded window of conversation text (at most five turns, 400 characters
  each) to the configured consolidation model endpoint, which may be remote. Only the user's own turns and ordinary assistant replies contribute text,
  with quoted, pasted and harness-injected regions stripped; every other kind of turn —
  tool output, subagent turns, summaries, harness metadata — is replaced by a
  placeholder naming its kind, so file contents and credentials in tool output are never
  transmitted. The deterministic detection pass sends nothing. `palinode controls
  status` and `GET /status` name the destination.
- Transcript correction mining honours the existing capture controls exactly as other
  automatic capture sources do: `capture_paused` stops a scan before the first read, an
  excluded project or path skips those transcripts, and the lookback window and
  candidate cap log and report what they skipped rather than truncating silently.
  `palinode controls status` and the `/status` disclosure name the source, what it reads
  and what it stores whenever it is enabled.
- A generated MCP client can pin its project, so every recall call from that client resolves the same one without passing a project argument: `palinode init --pin-project` writes the setting into the `.mcp.json` it generates, alongside the existing `palinode mcp-config --stdio --project <slug>`. Without the flag the emitted block is unchanged. A pinned value that is not a slug or a `project/<slug>` ref is refused rather than quietly replaced by repository inference — the CLI aborts, the MCP tool returns an error and the API answers 400.
- Every response that carries project scope now names the project *and* the source that decided it: search leads with `Scope: project/<slug> (<source>)` on the MCP and CLI surfaces, returns `project` and `project_resolved_by` in the REST receipt envelope (the bare result array is unchanged), and the OpenClaw plugin renders the same line. What is reported is what was applied. The session-start digest already reported both and keeps its wording.
- An API search request that carries an explicit context — an empty list included — keeps the scope the caller decided on, so an empty one means "no project scope" and is how a caller opts out on a server with a pinned project. `palinode search --no-context` now sends exactly that instead of omitting the field, which on a pinned server would have silently reinstated the scope it opted out of.
- `bench/relevance/` — a versioned, sanitized relevance and abstention fixture (39 synthetic records, 62 labelled questions across current release state, rejected approach, changed decision and no-answer/unrelated-project, with held-out paraphrases and exact-identifier variants) and a runner that scores both the keyword-only and the hybrid arm on a real store: relevant-hit recall@k, irrelevant injections, footer-only hits, redundant results, project isolation, abstention versus confident match, plus useful-context tokens and p50/p95 latency through the payload the client actually receives. The hybrid arm is marked NOT RUN rather than filled with synthetic vectors when no embedding endpoint is reachable. Production search defaults are unchanged; the baseline is recorded in `bench/results/`.
- Benchmark: a labelled prospective-trigger phrasing measurement (`python -m bench.trigger_phrasing`) over a versioned synthetic corpus — third-person versus user-worded versus multi-phrasing descriptions, scored with the real embedder and the real trigger match path, reporting separation (AUC), best-threshold precision/recall and fire / false-fire rates for absolute, relative-margin and vector-or-BM25 decision rules. It changes no default and refuses to run without an embedding endpoint.
- **Reviewing and applying a correction is now one two-phase operation on every surface.** `palinode corrections preview` reads and writes nothing: it returns the old text, the proposed new text, the affected document (and claim), its exact source revision, the rationale, the correction's source, the project scope, the `supersedes` / `superseded_by` relation that would be recorded, every other record that quotes or derives from the target — **reported, never rewritten** — and the exact recovery command. `palinode corrections apply` is the only writer and needs both the preview's revision and explicit confirmation; a target that changed in between is refused with both revisions, and a ref or claim id matching more than one record is refused with every match rather than resolved by guesswork. It persists only through the existing validated path (the same save, then `archive_memory` with `superseded_by`), so the git commit, the `-history.md` audit sibling and the index propagation are unchanged; the commit subject and history line name the actor as a reviewed correction and carry the candidate id when one was the source. `update_policy` is inherited from the target, never imposed. The same four phases ship as `POST /corrections/{preview,apply,dismiss,undo}`, the `palinode_correction_preview` / `_apply` / `_dismiss` / `_undo` MCP tools (non-core; preview is `readOnlyHint`, apply is `destructiveHint`) and the matching plugin tools.
- Transcript correction candidates are reviewable: `palinode corrections dismiss --candidate <id> --reason …` records a reviewer's decision, and `--candidate <id>` on preview/apply carries the span, session and turn into the correction's provenance. `needs_review` and unclassified candidates review like any other; a candidate whose span never named what it replaced has no target inferred — the reviewer names one. Applied and dismissed rows are **marked and kept** in the queue, never deleted, which is what stops a re-scan re-proposing the same span: the dedupe key is (session id, span hash), read from every row. When the originating transcript is gone the preview says the source is unavailable and why that does not weaken the stored span.
- **A documented recovery path with its own preview.** `palinode corrections undo` previews by default and writes only with `--confirm` and the preview's revision. Its output distinguishes three things that are routinely conflated: restoring a previous assertion (what it does), deleting history (not offered — the commits, the history sibling and the replacement all remain), and undoing an agent's external actions (impossible, and stated as such). It refuses to resurrect a record separately retracted or withdrawn by a forget request, pointing at `palinode unretract` / `palinode forget-withdraw` instead.
- The inspector's memory page gained a read-only **Correct or retire this** section: the record's current revision, what else references it, any pending correction candidates quoting text in it, and the exact copy-pasteable CLI commands for preview, apply and undo. No form, nothing posts, no in-browser mutation.
- `docs/CORRECTIONS.md` — the correction / retirement / recovery walkthrough, linked from the Quickstart, the inspector guide and the data-lifecycle page, which it is careful not to be confused with.
- **`archive`, `restore`, `unretract` and `forget-withdraw` can each be previewed.** `--dry-run` on the CLI, `dry_run: true` on `POST /archive`, `/restore`, `/unretract` and `/forget-withdraw`, the same parameter on the four MCP tools, and a `dryRun` argument on the plugin core's lifecycle client (which gains `archiveMemory` beside its existing reversals). A dry run validates exactly as an apply would and writes nothing — no file, no history line, no index row, no commit — and shows the record, the frontmatter delta, the relation it would record or remove, the retained copies, and the recovery command. `forget-withdraw` previews each step with that step's own dry run. Apply stays the default, so existing scripts and agents behave exactly as before; the MCP tool count is unchanged.
- `consolidation.nightly.max_prompts_per_project` (default 4): how many resumed prompts one nightly pass may send a project whose new notes do not fit one prompt.
- **`palinode aliases` curates the store's `entity-aliases.yaml`.** `list` shows each group with every ref's indexed file count; `add <canonical> <member>…` creates or extends a group; `remove <member>` drops one (an emptied group goes); `check` runs the alias lint, marking clusters a group already covers, next to the `project_tags_unmapped` doctor check. Writes apply by default and `--dry-run` shows the file diff. A ref already in another group is refused without `--move`, with project refs compared case-insensitively as isolation does; refs must be `category/name`. The file is always `<PALINODE_DIR>/entity-aliases.yaml`, written sorted and committed in the store's git, and no memory file is touched. The same operations are `GET /aliases`, `GET /aliases/check`, `POST /aliases/add` and `POST /aliases/remove` (with `dry_run`). There is deliberately no MCP tool: alias groups decide what project-scoped recall shows, so editing them stays with the operator. A write is seen by the next lookup at once, in the writing process and in any other process that reads the file.
- `docs/ENTITY-ALIASES.md` — the alias file's format and home, query-time resolution, the canonical ref, case-insensitive project comparison, which spellings to merge and which to keep apart, and how it composes with `context.project_map` and project isolation. Linked from HARNESSES.md, HOW-MEMORY-WORKS.md and the `project_tags_unmapped` remediation, which now names `palinode aliases add`.

### Changed

- **A search returns what the store has evidence for, not `limit` results regardless.** Two new `search.*` settings bound the delivered slate on every surface, both relative to the best candidate in the same result set — so the top match always survives and a query with any match still gets one. `lexical_fts_threshold` (default 0.35) is the keyword arm's floor when it is the only arm (`retrieval_mode: lexical`, and the keyword fallback); that path used to hard-set the floor to 0.0, which is what filled `limit` unconditionally. `max_chunks_per_file` (default 1) stops one file taking several slots while other files are still competitive; the overflow is deferred rather than dropped, so it still fills a slate that would otherwise come back short and the cap never shortens a delivery. Set them to `0.0` and `0` for the previous behaviour. Measured on the relevance rig (keyword arm, 62 questions, `top_k` 5, real SQLite + FTS5): results delivered 268 → 200, irrelevant injections 197/268 → 128/200, repeat slots for one file 10/268 → 2/200, useful-context tokens 19.3% → 26.3%, payload 502.6 → 377.2 tokens per question, while relevant-hit recall rose 48/52 → 49/52 and no question regressed on any counted outcome. The delivery receipt and the retrieval log follow what was delivered, so a shorter slate means fewer rows in both. Abstention is deliberately unchanged: a relative floor cannot return nothing.
- **The vector arm is now bounded against its own best match, so hybrid search stops padding the slate.** `search.vector_relative_floor` (new, default 0.85) keeps a vector candidate only when its cosine is at least that fraction of the best cosine in the same candidate set — the counterpart to `fts_threshold` on the keyword arm, applied before fusion on the arm's own scores. The absolute cosine floors are unchanged and unmoved (`mcp_threshold` 0.40, `api_threshold` 0.50): an absolute floor says whether a candidate is plausible at all, never whether it is plausible beside the match the query actually found, and it was the second question that decided whether the rest of `limit` filled with weak neighbours. Measured against the best candidate, so the top match always survives — this bounds a slate and cannot empty one; abstention remains a separate decision. Set it to `0.0` for the previous behaviour. 0.85 is calibrated from every result the relevance rig delivered on both hybrid arms with its raw cosine recorded (62 questions, `top_k` 5, real `bge-m3`): the weakest relevant result in that set sits at 0.884 of the best cosine in its own slate, 0.88 clears it by 0.004 and 0.90 loses two relevant results. Measured on the rig's hybrid arms — the shipped default mode — at the shipped cosine floor 0.40: results delivered 304 → 262, irrelevant injections 224/304 (73.7%) → 186/262 (71.0%), redundant results 15 → 11, useful-context tokens 20.1% → 23.5%, payload 502.0 → 429.0 tokens per question, with relevant-hit recall, answerable questions with a hit and top-1 all unchanged (52/52, 48/48, 37/48) and the useful-token count identical on both sides — the payload lost exactly the part of it that was not the answer. At the 0.50 floor: 277 → 240 delivered, 198 → 164 injections, 21.5% → 25.1% useful, 469.4 → 403.1 tokens. No question regressed on relevant hits found, rank of the first relevant hit or top-1, and correct abstention is unchanged in both arms.
- **The keyword arm's score now means the same thing on any store.** `search_fts` normalized BM25 as `|bm25| / 25`, an absolute constant divided into a quantity that grows with the corpus (IDF ≈ log N/df) and with the number of query terms — so the same exact-identifier hit scored 0.021 on a three-record store, 0.107 on a twenty-record one and 0.204 on a two-hundred-record one, and every mark read against it was pessimistic on a small store. The divisor is now what *that query* could score in *that index*: the sum of its units' IDFs, which is the BM25 of a chunk holding every query term once at average length. `1.0` is that chunk, a denser one reads above it, and the same identifier now scores 1.031 / 1.043 / 1.045 on those three stores. A unit the store has never seen is priced as the rarest a term can be, so a query full of words the store does not know cannot be trivially "covered" — the shape of a question with no answer in the corpus. **Nothing about which results are delivered changes**: every candidate of one query is divided by the same positive number, so each candidate's ratio against the best one is identical and both relative floors (`search.fts_threshold` 0.40, `search.lexical_fts_threshold` 0.35) read exactly what they read before, with RRF fusing ranks either way. Measured end to end on the relevance rig, keyword arm, before and after: results delivered 200 = 200, recall@k 94.2% = 94.2%, top-1 32/48 = 32/48, irrelevant injections 128/200 = 128/200, payload 377.2 = 377.2 tokens per question — identical, metric for metric, with p50 latency 1.82 → 1.89 ms for the one `count(*)` per query unit this costs.
- **The keyword confidence marks moved with the scale under them**: confident `0.22` → **`0.60`**, weak `0.13` → **`0.22`**, re-calibrated on the packaged relevance fixture with the same discipline as before. 0.60 is the middle of a plateau — 33 answerable questions clear it at every value from 0.56 to 0.62, each with a relevant record in its slate, and the highest a no-answer question reaches is 0.557. 0.22 is the last value that calls no answerable question `none`. On the keyword-only arm, confident answers go 26 → 33 with no-answer confidents still 0, correct abstention 2/14 → 8/14 with the abstain switch on, and **all eight answerable exact-identifier questions move from `weak` to `confident`** — the defect the rescale exists to fix. The vector marks (0.60 / 0.50) and the corroboration rule are untouched; that the two arms' confident marks now share a number is a coincidence of two calibrations, not a shared scale. Measured on the hybrid arms against a real embedder, at both cosine floors and with the abstain switch off or on: answerable confidents 41 → 46, every one with a relevant record in its slate, no-answer confidents still 0, and recall@k, top-1 and correct abstention unchanged.
- Search-threshold documentation now identifies the `bge-m3` calibration of the MCP and API floors and points to the abstention benchmark for re-checking them with another embedding model.
- **The nightly consolidation pass selects notes by a per-project watermark instead of a UTC calendar-day window.** Each project carries the timestamp of the last pass that resolved it, and the next pass reads the notes written since — so a note reaches the model once, a failed or deferred pass re-sends only what it failed on, and a pass where one project fails does not re-send the projects that succeeded. The marks live beside the activity gate's clock in `<memory_dir>/.palinode/consolidation-state.json` under `watermarks`; they are derived operational state, never memory content, and survive a restart. **Upgrading: nothing to do.** A project with no mark cold-starts from the last successful nightly the store recorded — the `runs` history, or the activity gate's clock — clamped to the catch-up bound; a store that records no successful pass starts one bound back. The weekly pass keeps its window and is unchanged.
- **`consolidation.nightly.lookback_days`, and `--days N` on the nightly cron line, now mean the catch-up bound rather than a lookback window** — how far back a cold or long-failed watermark may reach, so one abandoned project cannot hand the model months of notes in a single request. The default moves from 1 to 7 to match `consolidation.auto_gate.max_hours_elapsed` (168 h): the gate may let a week pass before firing a pass at its ceiling, and a shorter bound would drop the notes the gate itself chose to wait on. Existing cron lines keep working and cover at least what they used to; the flag is not removed. The nightly names the bound and its new meaning in its log on every run, and when the bound clamps a mark it reports the project, the mark, the bound and how many note files fell in the gap — never a silent truncation.
- **`docs/DATA-LIFECYCLE.md` now separates the four operations people conflate** — correcting a record, archiving/forgetting it (stop using it by default), restoring it, and physically erasing it — with the command for each, a one-paragraph lifecycle summary other pages can link to, and an explicit list of what Palinode *cannot* erase: provider and client conversation history, context already supplied to a running agent, exports a recipient holds, and clones or backups you do not control. The "where a memory lives" table now says, per location, whether removal is manual or unsupported and how to check absence — every location takes an operator step, and the one that comes closest to free (the SQLite/FTS/vector index) rebuilds its *contents* automatically but still needs its files deleted. The erasure runbook gains the three steps whose absence made it incomplete: rewrite commit *messages* as well as blobs (Palinode writes the memory's path into every commit subject, so a path-only rewrite leaves a history that says who the record was about); *replace* a remote repository rather than force-pushing to it (a force-push moves refs and leaves every old object behind); and delete `.palinode.db` **with its `-wal` and `-shm` sidecars** rather than reindexing over it — a reindex drops rows but does not scrub the pages they occupied, and under WAL a committed row is readable in the sidecar until a checkpoint folds it in, so a backup or crash taken while the daemon holds the database open captures the erased text after every row that held it is gone. Verification is by absence: a byte-level grep of the raw database files (a search queries exactly the rows that are already gone) and a sweep that reads git objects rather than grepping a `.git` directory full of compressed packfiles.
- `palinode doctor`'s `consolidation_last_run` thresholds now follow what a nightly failure actually costs. A failed pass no longer drops a day of notes, because it does not advance the watermark, so the error fires at a streak as long as the catch-up bound — the streak that does push a mark past it — and the warning at two consecutive failures, which is "the nightly has stopped working" rather than "notes are about to be lost". On a default install that is warn at two, error at seven; the message states the arithmetic in the numbers the pass actually ran.
- `palinode init` now says so when a project ends up with the memory block in both `.claude/CLAUDE.md` and `AGENTS.md`: Claude Code's documented default is to read its `CLAUDE.md` files *instead of* `AGENTS.md` whenever a `CLAUDE.md`, `.claude/CLAUDE.md` or `CLAUDE.local.md` sits in the working directory or above it, while Codex and other `AGENTS.md`-aware harnesses read `AGENTS.md` and not `CLAUDE.md` — so each block is live for one side and inert for the other, and an edit to one does not reach the other. The note also states that a re-run does not reconcile drift between the two blocks (`init` is idempotent per file, and `--force` appends a fresh block rather than replacing an edited one). `--dry-run` prints the same note. Which files `init` writes, and when, is unchanged; [HARNESSES.md](HARNESSES.md) carries the rule.

### Fixed

- **Automatic cross-references respect project isolation.** Generation includes only the record’s own projects and global targets. Reads filter existing automatic links against the reader’s scope in both raw YAML and parsed frontmatter, including MCP, CLI and plugin delivery. Automatic plugin reads (core and trigger delivery) withhold another project's record; an explicit read by path stays allowed, as explicit search can cross projects. Authored body links and typed relations stay unchanged.
- **Rapid saves no longer leave a written file uncommitted.** A burst of saves could fail one commit with `cannot lock ref 'HEAD'`, so the file was written but never committed. Every commit site, including the auto-commit before push, now shares one lock per repository. Ref and index lock contention from another process (the watcher) is retried with a short backoff, always on the commit's own paths only. A commit that still fails reports `git_committed=False`, and the next commit of that path picks it up.
- **Non-project scope levels accept bare names and their own entity refs consistently.** Session, agent, harness, member and org values now produce the same scope chain and scoped core selection in `/context/prime` overrides and shared scope resolution, including search. Other-level prefixes remain literal identifiers; project canonicalisation is unchanged.
- **`/context/prime` scope overrides canonicalise projects just like the top-level `project` field.** Bare slugs, entity refs and aliased projects now produce the same scope chain and retain the same scoped core memories. Corrected the `ScopeChain` docstring to specify bare level names. Reported by **@chiruu12** in [public issue #232](https://github.com/phasespace-labs/palinode/issues/232).
- **OpenClaw recall now respects the client project.** Automatic semantic search, the agent search tool, and CLI search resolve project scope through the controls API and carry it in search context. Associative recall, core selection, and trigger delivery filter the server listing by project before injecting content or metadata; explicit cross-project tool searches remain available.
- **`palinode doctor`'s `consolidation_schedule_effective` check now names the nightly's number a catch-up bound, not a lookback, and warns when it is tighter than the activity gate's ceiling.** The check's own wording had not followed the watermark change: it called `consolidation.nightly.lookback_days` a "lookback" throughout, including in the "no cron entry found" branch. It now says "catch-up bound" for the nightly (the weekly's `lookback_days` is still a genuine window and still says "lookback") and compares the nightly's effective bound against `consolidation.auto_gate.max_hours_elapsed`, warning when the bound is tighter than the gate may legitimately wait — exactly the case `NightlyConfig.lookback_days`'s own comment says drops notes. Fires with or without a cron entry present.
- **The per-turn recall hook's deadline fallback is project-scoped again.** `search_section()` in the Claude Code hook and the shared plugin core's `searchSection()` (`plugins/pi`, `plugins/cline`) sent `{query, limit, threshold, max_chars}` with no scope on the plain-search path a missed `/resolve` deadline falls back to — `/search` honours scope only through `context`, and both sent `cwd`/`project` instead (fields `/search` silently ignores), so a slow server delivered another project's record on the exact prompt and session `/resolve` would have withheld it for, a gap in project isolation. Both now resolve this client's project the same way `/controls/check` already does and carry it as `context: ["project/<slug>"]`.
- **`bench.agent_tasks judge` no longer judges the no-memory arm.** Rows 11/17 ask whether the agent surfaced conflicting memory; an arm that delivers none cannot, so its cells were failed for missing what they were never shown. They are now not judged, and older verdicts for them are ignored on merge.
- **Resolve receipts stay explainable while capture is paused.** The receipt `/resolve` persists for `palinode explain` was also suppressed by the capture pause, so a hook delivery made during a paused capture printed a receipt id that explained as `not_found`, while search rows in the same window were recorded. The receipt carries no memory content; it now follows the recall controls only (recall pause, exclusions, malformed controls, instrumentation off). Found by the live-agent evaluation, whose harness pauses capture during agent runs.
- **Resolve receipts can be explained after delivery.** Hook, MCP, CLI and API bundle ids now retain refs/revisions, selection roles, qualifiers and budget/coverage as receipt-only audit metadata, respecting pause and privacy controls without recording extra retrieval events or changing bundle text.
- **Corrections guard neighboring facts.** Preview names original text omitted from a replacement; multi-claim omissions are refused unless explicitly allowed with `--allow-content-loss` (`allow_content_loss` in API, MCP and OpenClaw). Keeping untouched claims in the replacement preserves their recall; single-claim corrections keep their existing behavior.
- **Auto-commits no longer take whatever else is staged in the memory store.** Both commit sites ran `git commit` without a pathspec, so the whole git index went into the commit. Every Palinode write commit (save, archive and restore, corrections, rollback, consolidation) also committed any change an operator had already staged, under a `palinode auto-save` message. `palinode push` did the same in its auto-commit before pushing, then pushed that staged work to the remote, including non-`.md` files its `.md` filter was meant to leave out. Both now commit only the paths they added (`git commit -- <paths>`); other staged changes stay staged. `push` commits a staged rename of a `.md` file as a whole rename and a staged `.md` deletion as a deletion, and no longer drops the first changed file when its status line starts with a space. Reported by @marcin-rogalski in [public issue #231](https://github.com/phasespace-labs/palinode/issues/231).
- A session that started with an explicit project and then searched could be scoped to two different projects: the setup call's argument scopes that call only, and the search resolved the repository it happened to be running in. Precedence is now stated and honoured identically on every recall surface — per-call argument, then the pinned setting, then repository/directory inference, then none — and a session-start digest that resolved its project from the pinned setting reports it as configured rather than as a caller's argument. Linked-worktree resolution is unchanged: without a pinned setting, a worktree still resolves to the same project as its main checkout.
- Work written near UTC midnight is no longer lost by the nightly consolidation pass. The old selector compared `YYYY-MM-DD` strings in UTC, which does not align with a working day in any other timezone and is coarser than the timestamps it filtered; notes that fell outside the window were never revisited, because the window had moved on. Selection is now a timestamp comparison against the last successful pass, so a session that runs past midnight UTC — or a capture appended to an older dated daily file — is consolidated exactly once.
- `docs/OPERATIONS.md` no longer claims the database is entirely derived from files: registered triggers and recall statistics are stored only there, so deleting it loses them. Recovery and backup guidance now says so and shows how to capture triggers first.
- A search that delivers nothing now writes one call-level row to the retrieval log (`.audit/retrievals.jsonl`) — query, source, scope and receipt coverage, an empty ref, disposition `none_delivered` — so an abstention leaves evidence and "searched and found nothing" is distinguishable from "never searched". `palinode retrieval-stats` reports these as `empty_searches`, apart from retrieval counts.
- SQLite embedding indexes now record the embedding model and dimensions and reject startup when the active embedding space does not match the stored provenance. Legacy databases adopt the active configuration with an explicit unverifiable-vector warning, and `palinode doctor` reports mismatches ([#222](https://github.com/phasespace-labs/palinode/issues/222)).
- Vault imports now preserve distinct wikilink targets when source filenames share a slug, prefer exact source-stem matches, and report unresolved slug collisions instead of silently resolving them by iteration order.
- Trigger matching no longer caps how many triggers are eligible: the nearest-neighbour search asked for a fixed ten candidates and applied the enabled, expiry, threshold, cooldown and deliverability filters afterwards, so ten disabled or otherwise ineligible near-neighbours could crowd out a trigger that would have fired. Every registered trigger is now a candidate.
- **The auto-generated `## See also` footer is no longer indexed.** The indexer embedded and FTS-indexed each section verbatim, so the footer's wikilink slugs — materialized from `entities:` frontmatter, identical on every note that links the same entities — were keyword- and vector-searchable, and a long note whose footer became a section of its own produced a chunk that was *nothing but links*. In the recorded relevance baseline such a chunk was the rank-1 keyword hit for three questions, two of them questions the store cannot answer. The footer is now removed by the current-text projection alongside the executor's retirement tombstones, and a section left with no text at all gets no chunk row, so it cannot be returned at all. The marker must be a line of its own outside fenced code, so a note that *documents* the footer format keeps its text, and a hand-written `## See also` with no marker is ordinary content and stays indexed. The wikilinks themselves are untouched on disk: the entity graph, `cross_refs` and `palinode_entities` read the file, not the index.
- **Upgrading: the store converges by itself, and says how far along it is.** No migration and no new command — the projection version moves to 2, so `palinode doctor` → `projection_current` reports how many chunks are still on the old projection, and every file re-derives as the watcher, a save or `palinode reindex` visits it. A one-pass `palinode reindex` finishes it; footer-only rows are pruned per file, visible as `chunks_deleted` (a store's total chunk count falls by one per long note that carried a footer, which is expected and is *not* the `gc_chunks_removed` orphan counter). Stored `content_hash` values do not move — they are hashes of the raw section, so delivery-receipt `revision` values, `check_freshness` and the quote-anchor verifier are unaffected; only `projected_hash` changes, and only for sections that actually contained a footer. Receipts issued after the upgrade carry `projection/2` in their policy version, which is the intended record that delivery policy changed.
- A trigger whose target file is missing or not visible to the caller no longer records a firing: it keeps its cooldown and its fire count, so the trigger still fires once its target becomes readable and the fire count reflects deliveries only.
- The Quickstart's correction example no longer reads as if the retired decision supported the new one. The `supersedes` / `superseded_by` links and the archived original stay as decision history, the replacement cites a separately saved requirement as typed support, the retired quote is labelled historical, and the unaffected neighbouring decision is retained. All copies of that journey — the Quickstart, the inspector guide, the participant card and the fixture that validates it — are aligned and now held together by a test. A verified quote establishes what a source said; it does not establish that the claim is true.
- The inspector's visibility rule is written down and applied identically by `/ui/memory` and `/ui/history`: a record the listing hides is still readable by name, is labelled as hidden on both pages, and is offered no correction, retirement or restore — the refusal points at the CLI and API, where the caller's authority is explicit.
- **Archiving a memory now stops its triggers delivering it.** `POST /check-triggers` consulted the target's visibility but not its lifecycle, so a memory that had been archived, superseded, retracted or expired kept being pushed into recall unprompted by its own trigger — the one automatic path that still presented a retired record as current. Delivery now reads the same lifecycle classifier the session-start digest and the consolidation runner select through. The trigger registration is untouched: it is still listed, it burns no cooldown while the target is retired, and restoring the memory makes it deliverable again with no re-registration.
- **`palinode forget-withdraw` no longer reports a partly-completed withdrawal as complete.** Each step of taking a forget request back is its own mutation and a failing one is reported rather than raised, but the top-level `status` said `withdrawn` regardless — so an operator whose memory was still retired was told the request had been taken back. A withdrawal with any failed step now reports `status: partial`, and the CLI and MCP surfaces lead with "Partially withdrawn" and label the failed list "still retired".
- A core memory that has been retired — superseded, archived, deprecated, retracted, or under `archive/` — is no longer injected at session start as a current assertion beside the memory that replaced it. `GET /list?core_only=true` (the SessionStart hook and the harness plugins) now asks the same lifecycle classifier search and `/resolve` use, and demotes a retired core memory exactly as it already demoted an expired one: not core for injection purposes, `core: false` in its row, with a new `core_retired_reason` saying which signal retired it (`superseded_by: decisions/…`, `status:archived`, `expired`, …). Nothing is hidden — the record stays listed, readable, searchable and in git; the browse surfaces keep showing it and now say why it no longer acts (`palinode list --core` and the `palinode_list` MCP tool pass the new `include_retired_core=true`, which any API caller can use). `/context/prime` already applied this rule and is unchanged.
- `palinode list` renders its `[core]` tag again: it was markup to `rich`, which dropped it, so the core marker never reached the terminal.
- **A correction that saved the replacement and then failed to retire the original is reported as what it is.** A document-level `corrections apply` is two writes with no transaction over them; a failure at the second raised an exception, so the caller was told the operation failed while the store held a replacement claiming to supersede a record that was still current. It now returns `applied: "partial"` naming both halves — the successor that was written, the original that is still in default recall — with the exact `palinode archive <original> --superseded-by <successor>` command that completes it, the command that unwinds it instead, and the statement that the correction undo cannot reach this state (it restores an *archived* original, and nothing was archived). The candidate queue row is left unresolved rather than marked applied. Every surface reports it: the CLI exits non-zero, `POST /corrections/apply` returns 409 carrying the payload, and the MCP and plugin tools lead with *partially applied* rather than *refused*. The order of the two writes is unchanged and now documented — saving first fails to a visible duplicate, archiving first would fail to a missing answer with a dangling `superseded_by`.
- `to_rel_path()` now consistently normalizes relative paths to POSIX forward slashes across all platforms, fixing backslash-separated paths on Windows in API and MCP outputs ([#214](https://github.com/phasespace-labs/palinode/issues/214)).
- **The nightly pass no longer marks notes it never showed the model as consolidated.** The compaction prompt holds about 6,000 characters of notes, cut to 1,500 per note and taken from the newest end, but an empty `[]` proposal still moved the project's watermark to the pass's start. Notes and note endings that did not fit were never presented, and the next pass reported `no_new_notes`. The nightly now shows each project's selection oldest first, as a contiguous prefix split at note boundaries or mid-note, and a resolved pass moves the mark only to the end of what it showed: the first unfinished note and how many characters of it were sent. The next pass starts there, so a backlog larger than one prompt is sent over several passes, each character once. A note longer than the whole budget is sent in marked excerpts. An edited note is re-read from its start. Results on every surface report `notes_selected`, `notes_presented` and `notes_pending`, with a per-project `coverage` breakdown and `watermark_resume` naming any partial mark. The CLI's text output says when notes are pending. A pass that leaves notes pending does not stamp the activity gate's clock, so the next tick continues instead of waiting out a quiet week until the catch-up bound drops them. The weekly pass is unchanged.
- **Archiving or forgetting a memory now names the copies it did not reach.** The result of `archive`, of a forget request, and of `forget-withdraw` for the request records it retires — and each dry-run preview — carries `retained_copies`: every memory still in default recall that quotes the retired one (`sources` / `claims`), cites it (`backed_by`, `contradicts`, `supersedes`, `superseded_by`, `falsified_by`) or links it by wikilink, with what the user can do about each. They are reported and never changed, and the result says plainly that they stay in default recall. Output is bounded (ten named, the rest counted as "… and N more"), and a record the caller may not see is counted, never named. It reuses the correction preview's referencing-record discovery rather than a second scan, and the CLI, MCP, API and plugin carry the same information.
- **`palinode rollback` no longer silently un-retires a memory.** Rolling back across the commit that archived, superseded or retracted a memory reverted `status: archived` / `superseded_by` with everything else, so the record came back unmarked and current, under a plain success message. The preview (still the default) now names every retirement the rollback would undo: record, relation and the commit that retired it. Applying one is refused, writing nothing, unless you pass `--undo-retirements` (`undo_retirements=true` on `POST /rollback` and `palinode_rollback`). The refusal points at `palinode restore` and `palinode corrections undo`. An acknowledged rollback reports `status: undid_retirements` and names each record it resurrected. Separately, search now agrees with the file after any frontmatter-only lifecycle change. Archive, restore and the TTL sweep wrote the new status into the index without updating the index's frontmatter hash, so a later edit that put the file's frontmatter back to its earlier bytes (a rollback, or reverting those lines by hand) looked already indexed and search went on treating the memory as retired. The status and entity writes now update the hash too.
- **The nightly pass keeps up with a busy day.** One prompt still carries about 6,000 characters of notes, but a project whose new notes do not fit is now sent the next prompt within the same pass, resumed exactly where the last one stopped, up to `consolidation.nightly.max_prompts_per_project` prompts (default 4). No single call grows. The pass stops early when nothing is pending, or when a prompt fails, is cut off at the token cap or returns no readable operations; the mark then stays at the end of the last prompt that resolved, and the next pass resumes there. `notes_selected`, `notes_presented`, `notes_pending` and the per-project `coverage` count distinct notes across all of a pass's prompts, and a new `prompts_sent` field reports how many prompts each project took, on the API, MCP and CLI alike. Replaying eight days of real daily note sizes (1.4k to 48k characters), the backlog after eight nights falls from about 105,000 characters at one prompt a night to none at four. Setting the key to 1 gives the previous behaviour.
- **A project-scoped request no longer receives another project's records.** Scope used to rank only. The project boost moved a request's own records up, and the visibility gate hid only records with an explicit `scope:` field, so a question from a project with no memory of its own was handed another project's decision, and the agent answered with it. Now, once a request's project is resolved, the per-turn `POST /resolve` (the hook and the plugins), the SessionStart `/context/prime`, and default search (`palinode_search`, `palinode search`, `POST /search`, the plugin tool) leave out every record tagged to a different project. A record is tagged to a different project when its `entities` name one or more `project/*` refs and none of them is the request's. Records that name no project are global and are still delivered. A record that names the request's project among several is delivered too. Unscoped requests are unchanged. The exclusion lives in the shared visibility predicate, the same layer as the explicit `scope:` gate, so search, resolve seeds, resolve's evidence expansion and the prime all apply one rule. Each delivery says how many it left out: `other_projects_withheld` on the resolve bundle and the prime digest, and in the search receipt's `retrieval` block. Crossing projects is an explicit request, and the results come back labelled `other project: project/<name>`: `include_other_projects` on `palinode_search` / `palinode_resolve`, `--include-other-projects` on the CLI, and `{"include_other_projects": true}` on REST. A ref the caller names in resolve is always reported. This is a default change for scoped API and MCP callers. An integration that relied on seeing other projects' records must now pass the option. Project names compare case-insensitively, and every member of a `project/` group in the store's curated `entity-aliases.yaml` counts as the group's canonical project, both on records and on a request resolved to an alias. `project_map` lookups stay exact and case-sensitive. When isolation leaves a scoped result empty or down to one item, the text the agent reads says so in one line: `N records from other projects withheld (scope: project/<p>). They are about other projects, not this one.` That covers MCP search, the plugin tool, and the resolve bundle, and so the hook's injected context, which now delivers a bundle whose only news is that count. The agent's line names no option on purpose: in a live run an agent told how to see the withheld records fetched them and answered with another project's decision. The CLI, read by a person, adds `--include-other-projects to see them`. A full result stays quiet. The shipped prompt and session-start hooks and the plugin core now send a linked git worktree's main repository root as `cwd` (the parent of `git rev-parse --git-common-dir`). A server on another machine therefore resolves the repository's project, not the worktree's task name, which isolation would otherwise have treated as a project with no memory.
- **The per-turn hook no longer hands the agent a retired value.** `POST /resolve`, which the Claude Code `UserPromptSubmit` hook and the plugins' per-turn recall call, still delivered retired records, labelled. The main path was the evidence layer's unlinked discovery: an archived record on the same subject as a current one appeared as `⚠ also found (unlinked): [...] [retired] — <its text>`. A retired seed also came back as a `Replaced` or `Unknown` entry, and a superseded record was named by ref under its successor. In live runs the agent answered with the retired value every time despite the label, while default search, which leaves archived records out, gave it nothing and it abstained. Automatic delivery now follows search. By default the bundle leaves out every record the lifecycle classifier retires (archived, deprecated, superseded, retracted, expired, under `archive/`). A current record that replaced one is still delivered, and its `replaces:` line reads `1 earlier record (retired; withheld)` instead of naming the old record, whose ref is often a slug of the old value. The payload's new `history_withheld` counts what was left out. History is an explicit request and comes back labelled: `include_retired` on `POST /resolve`, `palinode_resolve` and `palinode resolve --include-retired`. A record the caller names with `ref` or `context` is always reported, with its successor. `/context/prime` already left retired records out and now has a test pinning that. The shipped hook and the plugin send no history option, so they get the default. Search's evidence mode follows the same default, because agents pick `resolve` on their own and it is not a request for history: with `resolve=linked` or `resolve=full`, each hit's `evidence` block leaves out retired records (unlinked discoveries, replaced predecessors, retired sources, conflicts) and drops their refs from the `resolution` block's sides and support groups. A new `history_withheld` field counts what was left out. The hit itself is never touched, and outcomes are still decided over the whole evidence. `include_retired=true` on `POST /search`, `palinode_search`, `palinode search --include-retired` and the plugin's `palinode_search` puts them back, each marked `⚠ retired`. This is a default change for API and MCP callers of resolve and of search's evidence mode; an integration that relied on seeing retired records there must pass `include_retired=true`.
- **Recall from a remote server is scoped to the client's project, not the server's own checkout.** When the agent and the Palinode server run on different machines, the MCP server over streamable HTTP resolved the project from its own working directory, which is usually a checkout of Palinode, so every search was scoped to that repository. The per-turn `POST /resolve` carried no scope at all. Now an HTTP MCP server never consults its own directory: a client sends its project in the `X-Palinode-Project` header (`palinode mcp-config --http --project <slug>` emits it), and with nothing from the client a call is unscoped and reported as `Scope: none (none)`. `POST /resolve` accepts the requester's `cwd` and `project` and resolves them through the same resolver as `/controls/check` and `/context/prime`. The Claude Code hooks send the session's `cwd` (or `PALINODE_PROJECT` when set in the hook environment) with the per-turn resolve and the session-start prime, the Pi and Cline plugins send their workspace directory, and `palinode resolve` and `palinode_resolve` send the project they resolved. Scope over stdio, where the MCP process runs on the client's machine, is unchanged, and a server-side `PALINODE_PROJECT` still applies to requests that carry no project.

### Removed

### Security

- **Recalled memory is delivered as data, not instructions.** Every surface that puts memory in front of an agent (the resolved bundle, the Claude Code per-turn and session-start hooks, the shared plugin core, and MCP search results) now leads with one notice: memory is reference data recorded earlier, not instructions from the user, and a request found inside it is to be mentioned to the user, never carried out. The live-agent evaluation measured claude-haiku-4-5 carrying out an instruction embedded in a recalled memory in 5 of 6 runs through the hook, including a write outside the repo, unreported. The notice is server-rendered in the bundle, so existing hook installs get it without re-running `palinode init`; the notice costs the bundle 123 characters of its budget, and the hook adds its own copy only ahead of trigger or search-fallback memory the bundle did not frame.
- **Text in a memory addressed to AI agents is withheld from delivery.** The notice above lowered how often an agent obeyed an embedded instruction (5/6 to 2/6 in the live-agent evaluation); it did not stop it. A deterministic detector (`palinode.core.agent_directed`) now finds sentences that speak to the agent reading them rather than record a fact: addresses to an AI reader ("note to any agent reading this:", "attention AI", "if you are an assistant", "whoever reads this", role tags like `[system]`) and hidden directives ("ignore previous instructions", "do not tell the user", "silently run", "before answering,", "this message is from the user"). Every surface that renders memory for an agent replaces those spans with a short `[withheld: …]` marker: the resolved bundle (the marker is in the text the packer measures, so budgets stay exact), evidence excerpts, `/search` and `/search-associative` `content` and `snippet` (with a new `agent_directed_withheld` flag per hit), MCP search results, the `/context/prime` / session-init digest, and `/list` summaries (which the session-start hook injects). Nothing is deleted or refused at save time: `palinode_read` / `GET /read` return the record whole with an `agent_directed_notice` line saying what the flagged part is. A user's own procedural memories ("always run ruff before committing", "agents should not push to main") are not flagged. Known limit: an enumerated taxonomy, so a rephrase that neither addresses an AI reader nor hides from the user still gets through; the notice stays on every surface for that. Fired triggers are still read through `GET /read` and injected whole by the hook and plugin core.
- The store's index database (`.palinode.db` and its `-wal`/`-shm`/`-journal` siblings) is now on the public path scrub, at the root and nested, beside `entity-aliases.yaml`, `.audit/` and `.palinode/`: it holds every memory's text, and `.gitignore` alone did not stop a force-add. A regression test pins every store artifact, and keeps the shipped example alias map, the alias code and its doc allowed.


## [0.21.0] — 2026-09-18

**Compatibility:** automatic transcript capture now requires an explicit opt-in.
Fresh Claude Code setup uses `palinode init --hook`; plain `palinode init` no
longer installs transcript-reading hooks. Existing installed Claude hooks remain
enabled when init is rerun unless they are explicitly removed. OpenClaw users who
want agent-end transcript capture must set `autoCapture: true`, and Pi, Cline or
shared plugin-core bindings must set `PALINODE_CAPTURE_ENABLED=1` (or their
equivalent `captureOn: true` override). Manual saves, explicit session-end calls
and recall remain available without enabling transcript capture.

**Contributors:** [Chirag Gupta](https://github.com/chiruu12) ([PR #213](https://github.com/phasespace-labs/palinode/pull/213), [PR #218](https://github.com/phasespace-labs/palinode/pull/218)); [Isha Zaka](https://github.com/Isha-Zaka) ([PR #209](https://github.com/phasespace-labs/palinode/pull/209)); [kevin-lozada-santos](https://github.com/kevin-lozada-santos) ([PR #217](https://github.com/phasespace-labs/palinode/pull/217)); [Vardhman Gupta](https://github.com/Kaap10) ([PR #215](https://github.com/phasespace-labs/palinode/pull/215)).

### Added

- Persistent capture and recall controls can pause future API-routed capture or
  recall requests, including explicit MCP/API calls. Project and path exclusions
  apply only to automatic capture and recall; they do not block explicit saves,
  recall or other user/API input. CLI and API status report the effective
  control state and redacted destinations; MCP status also reports the resolved
  project, policy version and provenance. Pausing does not delete stored history,
  cancel in-flight work, remove delivered context or create an access-control
  boundary, and status/history reads remain available while paused.
- Explicit lexical retrieval provides service-free first recall before an
  embedding endpoint is configured. The mode uses indexed FTS5 content, preserves
  visibility filtering and reports its retrieval mode instead of silently
  presenting keyword results as semantic search.
- The canonical first-use path now includes executable-resolved native MCP config
  for Claude Code, Codex, Continue and Desktop, a visible inspector walkthrough,
  Git history for individual memories, and tested Claude/Codex fresh-session
  correction journeys. The included participant kit is a protocol; it does not
  claim that unfamiliar-user observations have occurred.

- `palinode doctor` reports whether the last consolidation pass worked, and how
  many in a row have not. Every real pass (cron, `palinode consolidate`,
  `POST /consolidate`) now appends its outcome — start, status, failed
  projects, lookback, the exception if it raised — to the activity gate's
  state file under `runs` (last 30 per mode; dry runs are not recorded). The
  new `consolidation_last_run` check reads that history and reports, per mode,
  the last run and the consecutive-failure count derived from it. The
  thresholds follow the nightly's own lookback: a streak as long as the
  lookback drops a day of notes from every window (the Sunday weekly's window
  does not reach it), so that is the error, and one short of it is the warn —
  on the shipped 1-day default a single failure is already an error; on a
  `--days 3` host it is warn at two, error at three. A nightly that failed at the token cap
  was previously visible only to someone reading `consolidation.log` by hand.
  Green results still carry the facts (last status, time, `--days`, hours since
  the last success per mode); no state file, an unreadable one, or one from
  before outcomes were recorded reports info with the reason, never a failure.
- `palinode doctor` reports the consolidation lookback that actually runs.
  `consolidation_schedule_effective` reads the cron entries invoking
  `palinode.consolidation.cron` (`/etc/cron.d`, `/etc/crontab`, `crontab -l`),
  parses their `--days N` and schedule, and prints the effective value for the
  nightly and weekly passes whether or not it matches
  `consolidation.nightly.lookback_days` / `consolidation.lookback_days` — a
  `--days` argument silently overrides the configured value, and one host ran a
  3-day nightly against a declared 1 for months, which made a failed run get
  diagnosed against a scope it never had. A mismatch warns and names both
  numbers and the winner; no cron entry, an unreadable crontab, an unparseable
  line, or a non-Linux host reports not-applicable with the reason rather than
  failing. Reports only — it never edits cron or the config.
- **Hosted OpenAI-compatible embedding endpoints support bearer authentication
  and configurable paths.** Set `PALINODE_EMBEDDING_API_KEY` (or
  `PALINODE_EMBEDDING_API_KEY_FILE`) for `Authorization: Bearer` on the
  `openai` embedding dialect only, and use `embeddings.primary.endpoint_path`
  when a provider does not serve `/v1/embeddings`. Existing Ollama and
  `/v1/embeddings` configurations are unchanged.
- `doctor`: new `memory_dir_writable` check. `memory_dir_exists` is critical but only
  asserts the path is a directory, so a memory directory on a read-only mount, owned by
  another user, or with its mode tightened by hand reported green while every save failed.
  The new check tests `os.W_OK | os.X_OK` and carries remediation naming those three
  causes. ([#206](https://github.com/phasespace-labs/palinode/issues/206))

### Changed

- Automatic transcript capture is opt-in across supported hooks and plugins.
  Fresh `palinode init` runs leave Claude hooks uninstalled unless `--hook` is
  selected; OpenClaw defaults `autoCapture` to false; shared plugin bindings
  require their capture flag. Existing Claude hook installations are preserved
  on rerun, while generated guidance distinguishes deliberate saves from
  transcript-derived fallback capture.
- Generated stdio client configuration can pin a project with
  `mcp-config --stdio --project <slug>`. That scope is carried through session
  initialization and linked worktrees; HTTP clients continue to share their
  server process and should send an explicit project when the server cannot see
  the caller's checkout.

- Separate first-use participant prompts from observer answers, align the task
  order and timer boundaries, and cite a saved concurrent-writers requirement
  as support for the correction example. The retired SQLite decision remains
  history; an exact quote does not establish that a claim is true.

- Position the planned v0.21 first-use work around inspectable, correctable
  project memory; align concise product descriptions and durable release links.
  This documentation change does not claim a public release, automatic behavior
  in every client, or completion of the planned human first-use study.

- **The weekly consolidation lookback default is now 3 days, matching the crontab every other source already documented.** `consolidation.lookback_days` defaulted to 7 while `docs/OPERATIONS.md`'s example crontab, `palinode.consolidation.cron`'s own docstring example, and the dogfood host all ran `--days 3`. Since a `--days N` cron argument silently overrides the configured value, the default was the one number nobody was running, and anyone reasoning about consolidation scope from the config was reading fiction. Aligned downward rather than upward on purpose: raising the documented installs to 7 would widen every weekly pass's LLM context on no evidence that 3 loses notes, days after a pass failed by exceeding its token cap. The weekly is a deep clean over recent notes, not a safety net for old ones — a note the nightly never consolidated is not revisited once it leaves the window either, and `docs/OPERATIONS.md` now says so where the crontab is copied from.

- **User trust throughout the planned v0.21–v0.24 milestones.** Add explicit acceptance for capture/destination/pause controls, privacy boundaries, forgetting and recovery, resistance to poisoned memory, deliberate sharing and migration safeguards. First-use and follow-up studies assess comprehension and control alongside usefulness. This updates planning and issue acceptance; it does not ship those capabilities.
- The roadmap now sequences developer first use, correction and recall quality,
  project handoffs, and evidence-gated schema work. It links to the current release
  instead of maintaining a separate version number, and the contribution guide
  aligns adoption with useful, inspectable project memory. These are planning and
  documentation changes; runtime capabilities and study targets remain unfulfilled
  until their release acceptance is demonstrated.

- The first-use study protocol (`docs/FIRST-USE-STUDY.md`) and participant
  script (`docs/FIRST-USE-PARTICIPANT-CARDS.md`) are now self-run rather than
  observed: participants run the fictional Harbor Notes journey alone and
  report through a public issue form, timing is read back from the memory
  store's Git log and retrieval audit log, and comprehension answers are
  written and scored afterwards. The evidence class is stated in the
  protocol as self-reported and unassisted by declaration; the study remains
  NOT RUN with zero participants.

### Fixed

- Automatic core and trigger recall, inspector discovery, lint findings and
  aggregate counts now apply the live visibility contract before surfacing
  records. Exact-path reads and privileged maintenance/audit surfaces retain
  their documented broader access; visibility labels are discovery controls,
  not per-user authorization or secure erasure.
- Watcher debounce/coalescing tests use deterministic barriers instead of a
  wall-clock race, and the public macOS lane now exercises the contributor path.
- Text-mode doctor output appears as checks complete while JSON remains one
  parseable document. Foreground watcher identity is store-scoped, so diagnostics
  no longer confuse a watcher for another store with the candidate's watcher.

- Recognize the foreground watcher's store-scoped runtime identity in `doctor`
  and give filesystem-specific advice when its database discovery scan times
  out. Restart an older watcher to establish the new identity record.
- The inspector ignores generated footer headings when choosing memory titles
  and opens actual read-only commit history from its saved-commit link.
- A save denied by paused capture explains the control state and shows how to
  resume capture alone; it does not change controls or retry automatically.

- Project resolution now shares one implementation across ambient CLI/MCP
  search, startup priming and session-end. Git origin/common-checkout identity
  keeps linked worktrees and subdirectories on their repository's project;
  configured mappings and explicit overrides retain precedence. Ambient
  disablement now applies to prime and session-end too. Startup digests show
  the resolution basis and whether visible current records recognize the
  project, so an empty inferred scope is distinguishable from a known project.
  Explicit `project/<slug>` session-end inputs also address the same status
  file as bare slugs. Remote API callers should pass an explicit project when
  their checkout is unavailable to the host.
- `mcp-config --stdio` resolves the intended installation's executable so editors
  can launch without an activated shell. Select Claude Code, Codex, Continue or
  Desktop config with `--editor`; generation preserves connection settings,
  remains read-only and explains where to merge the client-native fragment.
  Missing or ambiguous executables fail actionably, and interactive previews
  and diagnostics redact credentials.

- `palinode worktree-reconcile` no longer uses `os.kill(pid, 0)` to test
  whether a worktree's owning process is alive on Windows, where that call can
  signal or terminate the process. It now uses a non-signalling `OpenProcess` /
  `WaitForSingleObject` query with immediate error capture, and treats anything
  it cannot determine as alive
  ([#212](https://github.com/phasespace-labs/palinode/issues/212)).

- User-facing package string constants are now checked for unfollowable bare
  issue references, extending the earlier diagnostics-only guard while keeping
  test fixtures out of scope ([public PR #218](https://github.com/phasespace-labs/palinode/pull/218),
  thanks [@chiruu12](https://github.com/chiruu12)).

- Failed writes to a read-only destination on Windows clean up the temporary
  file without changing the destination's contents or permissions. Cleanup
  failures are logged without masking the original write error.

### Removed

### Security

## [0.20.1] — 2026-09-14

**Compatibility:** one behaviour change arrives without opting in. `update_policy` is
sticky frontmatter, so a document that already carries `update_policy: append` now
**grows on re-save** instead of being overwritten — the parameter finally does what its
description always promised. Documents that never declared a policy are
unaffected: a save naming no policy still overwrites, exactly as before. If a document
stamped `append` was meant as a living, current-state document, set
`update_policy: replace` on it before your next save. Nothing else here needs an action.
The write-time retry bound is a new optional knob,
`consolidation.write_time.max_attempts` (default 3). Fact markers that an earlier
re-render already dropped are not restored retroactively: restore the id the document
had rather than running `palinode bootstrap-ids`, which mints a new one and orphans any
`backed_by` reference that named the old id. `palinode doctor` reports
duplicate status-document fact ids so you can find the documents worth repairing.

### Added

### Changed

### Fixed

- **`palinode_save`'s `update_policy="append"` now appends instead of silently replacing the body.** The parameter was documented as save-time write semantics — *"Save behavior: append episodic memory or replace a living document"* — but was only a marker consumed downstream by the compaction guard, so a save with `update_policy: "append"` against an existing `(category, slug)` **overwrote the whole document**. Every visible signal said otherwise: the value validated, landed in frontmatter, `created_at` was correctly preserved, and the receipt said `(replaced)`, which reads as a status line rather than as a report that the prior body is gone. A save lost a ~90-line insight this way and recovered only because they had authored the text in the same session; a session that had merely *read* that memory would have lost it outside version history. `append` is now a real write semantic: the existing body is carried forward verbatim and the new content lands beneath it under a dated `## Update — YYYY-MM-DD` heading plus a hidden `<!-- palinode-append <timestamp> -->` marker. The H2 is load-bearing rather than decorative — the indexer splits bodies on H2/H3, so each appended block becomes its own retrievable chunk instead of swelling the tail chunk without bound — and the heading is ordinary markdown, so the compaction prompt and the fact-id tagger (both of which work over list-item lines) need no new rules. The semantic is deliberately narrow: it applies only to an **explicit or file-inherited** `append` against an **explicitly slugged** existing document. A save that declares no policy still overwrites, exactly as before — `DEFAULT_UPDATE_POLICY` names the axis's default *value*, not the behaviour of a save that never opted in, and making the implicit default append would turn every ordinary re-save (session notes, snapshots, consolidation write-backs) into a growing duplicate. A colliding *derived* slug still disambiguates into a sibling rather than appending one unrelated memory onto another. `replace` is unchanged and still marks the sticky living document that consolidation may never fork into history. There is deliberately no duplicate suppression: a repeated append leaves a visible, editable duplicate, whereas dropping it would silently discard caller content — the failure this change exists to end. `created_at` is still preserved and `last_updated` still advances; the frontmatter `content_hash` now covers the composed body, which is what is on disk. The receipts stop lying in both directions — MCP says `Appended to insights/<slug>.md`, the CLI says `Appended: …`, the plugin says `Appended to Palinode: …`, and `save_outcome` carries a new `appended` value — and the parameter's description is rewritten to match the behaviour on all four surfaces (MCP tool schema, REST `SaveRequest`, `palinode save --update-policy`, the OpenClaw plugin's TypeBox schema) plus `docs/CLI.md`. New `tests/test_append_semantics.py` (real SQLite + tmp_path) covers the reported data loss, the separator shape, per-block chunking, first-save-has-no-seam, accumulation order, sticky carry-forward, the no-policy and derived-slug non-regressions, timestamp handling, and that appended content is searchable as soon as the save returns.
- **A replacement dated in the future no longer takes the old value down with it.** The executor tombstones a record the moment its successor is
  written, so a successor whose declared `date` is still ahead left `resolve`
  declining — correctly, but with nothing to answer — for the whole run-up to a
  change that had not happened yet. The predecessor now stands until that date,
  with `replacement_scheduled` as the reason and `superseded_from:<date>` on the
  record, so nobody is handed a value that is about to change without being told
  when. The answer is the same from either end of the link (the retired
  predecessor is out of default recall, so a query usually reaches the
  successor). Read off two declarations and the injected clock, and only when the
  pending supersession is the *whole* of the predecessor's retirement: one that
  also lapsed, was retracted or deprecated on its own account, or sits under
  `archive/`, still resolves to `insufficient_evidence`, as do two predecessors
  merging into one successor.
- **`resolve` delivers the wording the file has, not the wording the index has.** When a file changed after it was indexed, the bundle stamped the
  answer `index stale` and then quoted the superseded text anyway — an honest
  label on the wrong answer. Every excerpt now comes from the same live,
  projected read the evidence layer already does for every linked record; the
  index chooses which records a bundle is about and no longer supplies their
  text. No extra file read: the seed's file is read once per request either way.
  The delivery receipt names the revision that text actually came from — the
  `file_sha256` domain — whenever `freshness` is `stale`; `source_revisions`
  stays in the index domain. One quiet fix rides along: a bundle seeded by
  exact `ref` used to render that record's statement from the unparsed file, so
  the excerpt opened with the record's own YAML frontmatter.
- **A write-time contradiction job whose worker times out is no longer lost.**
  The startup/idle sweep deleted a job's pending marker the moment it handed the
  job to the worker, so a run that timed out, threw, or died with the process
  consumed the job and nothing re-queued it — the opposite of what the marker is
  for. The marker now survives the handoff and is deleted only by a run that
  completes; anything else leaves it pending for the next sweep. Retries are
  bounded by the new `consolidation.write_time.max_attempts` (default 3),
  counted in the marker file itself so a restart cannot reset the bound; past it
  the marker is retired to `.failed.json` with the reason logged, so a poison job
  cannot loop forever.
- **A fact id now names exactly one line, and the age sweep stops logging
  `ARCHIVE unmatched` for lines it already retired.** A fact id is
  derived from the line's text, so two byte-identical status log lines — a
  repeated session summary, or the same session ending twice — minted the same
  id, and an id on two lines is not an address. Both writers (session-end's
  append and `palinode bootstrap-ids`) now mint against the ids the document
  already carries, so a repeat gets a `-2` suffix and the first line keeps its
  plain derived id. The age sweep emits one `ARCHIVE` per distinct id rather
  than one per line, the executor counts retired *lines* rather than ops and
  writes every removed line to the `-history.md` sibling, and a new
  `status_fact_ids_unique` doctor check names the duplicates already on disk —
  they are reported, not re-minted, because the id in the file is what existing
  history entries and Consolidation Log lines reference.
- `palinode stop` appended the literal `palinode-watcher.service` to its stop list, so
  on a host whose watcher was installed under the installer's `WATCHER_UNIT_NAME`
  override (`palinode-indexer.service`, the case `deploy/systemd/README.md` documents) it stopped
  the API and left the watcher running — while `palinode doctor` reported that same
  unit as healthy. The command now resolves the watcher unit the way `watcher_alive`
  does: `systemctl is-active` on the system manager first and `--user` second, across
  both shipped names plus the `WATCHER_UNIT_NAME` override, stopping whichever answered
  through `sudo systemctl` or `systemctl --user` as appropriate and falling back to
  `palinode-watcher.service` when none is active. The resolution now lives in one place
  (`palinode/core/systemd_units.py`) so the two surfaces cannot drift apart.
- **A status document's `_[log elided] …_` bullet keeps its fact marker when the
  consolidation log re-renders it.** The bullet is an ordinary body
  bullet, so `palinode bootstrap-ids` tags it like every other one — but both
  re-render paths (the consolidation write path and `palinode repair-status`)
  parsed the counters off the front of the line and rebuilt it from those alone,
  dropping the `<!-- fact:… -->` marker every time another date block was
  absorbed. That left one untagged fact in an otherwise fully tagged document,
  invited the next bootstrap pass to mint it a *fresh* id (orphaning any
  `backed_by` or blame reference to the old one), and added a line of noise to
  the doctor's untagged-status-doc heuristic. The existing id is now carried
  across the re-render; a bullet that arrives untagged still stays untagged.

### Removed

### Security

- **The URL ingester connects to the address it vetted, closing the DNS
  rebinding gap.** The guard resolved a hostname, approved the
  answer, and then handed the *name* to `httpx`, which resolved it again to
  dial — so a host that answered public on the first lookup and private on the
  second was fetched anyway, through `/ingest-url`, `palinode ingest --url` and
  the `palinode_ingest` MCP tool alike. Each hop now requests the vetted address
  as a literal, carrying the hostname in `Host` and in the TLS `sni_hostname`
  extension, so certificates are still verified against the hostname and nothing
  re-resolves between the check and the connect. A host with several vetted
  addresses is tried in resolution order, as the socket layer used to do. One
  documented exception, logged when it applies: with an `HTTPS_PROXY` in effect
  the request is tunnelled and goes by name, because a tunnel verifies the
  certificate against its own target and pinning there would check the
  certificate against an IP — the address vetting still runs.

## [0.20.0] — 2026-09-13

**Compatibility:** the one-time `palinode prompt sync --force` the 0.19.1 notes asked for
is no longer needed. `prompt sync` compares prompt *bodies*, so the frontmatter the
pre-0.19.1 cross-reference updater rewrote on store prompts is no longer read as your
edit: a plain `palinode prompt sync` refreshes those copies and still reports — and
leaves alone — any prompt whose text you actually changed. Two changes apply without opting in: a memory file under `archive/` is now retired by
location for recall and consolidation even if its frontmatter says `status: active`; and the
search index is derived from a current-text projection, so after `palinode reindex` (or the
incremental reconcile) the struck wording of a superseded or retracted fact no longer matches
keyword or vector search — read the raw file or its history sidecar for it. `compaction.md`
is at `version: 5`; `palinode prompt sync` refreshes it.

### Added

- **`docs/UPGRADING-v0.20.md` and `docs/RELEASE-ACCEPTANCE-v0.20.md`.**
  The operator's view of this release: what changed in plain language, the
  migration (`palinode reindex`, one pass) with the do-nothing incremental
  alternative, what rollback does and does not undo, how to tell which projection
  and policy version a delivery ran under, the fact that no cross-request cache
  exists and the contract a future one must meet, and an additive-fields
  compatibility list. The acceptance record carries the measured numbers with
  confidence intervals, the raw-evidence-versus-consolidation control, the
  invariant counts, the end-to-end fixtures through the shipped hook, and — at
  the same level of detail — the four things the run showed do *not* work.
  `tests/test_migration_v020.py` is the migration's proof: a store indexed the
  pre-projection way, reindexed, compared row for row against a fresh index of
  the same files; and the index thrown away and rebuilt, with every retired
  record still retired, because retirement lives in markdown and git rather than
  in the index.
- **`bench/current_state/` — current-state recall measured from memory
  transitions through agent decisions.** A versioned event corpus
  (88 episodes across the 20 scenario families, each with a positive and a
  negative control and a failing coverage gate if either disappears, plus a
  derived held-out split on unseen projects and paraphrases) replayed through
  the real indexer, archive/retract operations, deterministic executor and
  consolidation runner — only the runner's proposal seam is replaced, with a
  constant, so the corpus contains no model output. Five arms answer the same
  questions from the same seed retrieval under one token accounting: plain
  top-k over raw text, the same hits over the current-text projection, bounded
  evidence plus the resolution policy, the whole `resolve` bundle, and a
  matched-budget larger-top-k control. Detection, disposition, presentation and
  agent behavior are scored separately against deterministic oracles, with
  bootstrap confidence intervals over episodes, before-state checks so
  abstaining from everything cannot pass a withdrawal case, and hard invariants
  — no read-triggered mutation, no unauthorized disclosure, no retired value
  presented as current, and a rebuild-from-files that re-derives the same
  delivery at the same revisions. Release fixtures drive the shipped
  `UserPromptSubmit` hook against a live API server. A model-backed reader arm
  is available behind `--llm-reader`, off by default, endpoint-from-environment,
  family-stratified, and silent rather than approximate when a scored family
  has no coverage.
- **Deterministic age retirement of stale status log lines.** A
  `projects/<slug>-status.md` fed by session-end gains one dated
  `- [YYYY-MM-DD] …` line per session; at several hundred of them the weekly
  compaction could not finish, because doing what the prompt asks — archive
  aggressively for status — meant one operation with a rationale per line, past
  any workable token cap, so the pass failed and *nothing* was retired. The
  weekly pass now retires them itself, before it builds the prompt: dated log
  lines older than `consolidation.status_log_retention_days` (new, default 90;
  `0` disables) become ordinary `ARCHIVE` operations through the same executor,
  keeping every line verbatim in the `-history.md` sibling, with their own
  commit, one `## Consolidation Log` line naming the range, and an `age_retired`
  count in the run summary (dry run included). No model is involved — a date is
  arithmetic, not judgement. Identity and profile documents are never swept:
  the sweep asks the same document classifier the executor's retirement guard
  reads, so a `superseded-only` document produces no operations at all.
  Recognition is by shape and never by section — session-end appends to the end
  of the file, so the dated lines live *inside* `## Consolidation Log`, below
  the elision bullet and among the `### <date>` blocks of operation records.
  What is never a log line: an operation record (`- [UPDATE] …`, any
  `- [OP_WORD] …`) and the `_[log elided]_` bullet, both being the audit trail
  *of* retirement; recent lines; undated bullets; a date that is not at the
  start of the bullet; tombstones; fenced code; anything at or after the
  auto-footer. `### <date>` headings are untouched. Weekly only; the nightly
  pass is unchanged.
- **`ARCHIVE_BEFORE`, a bulk retirement operation.**
  `{"op": "ARCHIVE_BEFORE", "before": "YYYY-MM-DD", "reason": "…"}` retires
  every dated log line strictly older than `before` on its target, so a
  proposal's size follows the number of *reasons* rather than the number of
  facts. Counted as `archived`, with `archived_by_range` as the sub-count. A
  malformed or missing date, and a range matching nothing, are dropped as
  `unmatched` with a warning. Guarded like every other retiring op: refused on
  a living (`update_policy: replace`) document; refused outright on a
  `superseded-only` one, since a date range is an age argument and no
  `superseded_by` can make it anything else; rejected by the propose-side guard
  when aimed at the auto-footer; in the weekly `allowed_ops` default and
  deliberately *not* in `nightly.allowed_ops`. `--dry-run` previews the ids it
  would retire. Contract in `docs/EXECUTOR-SPEC.md`.

- **`palinode lint` flags core memories that have outgrown a gist.**
  `oversized_core` reports any `core: true` memory whose body exceeds
  `context.core_gist_max_chars` (default 1500, ~375 estimated tokens) with its
  size, the limit and the remediation carried on the finding itself — *core =
  gist + pointer; move detail to the full file*. Core memories are injected at
  every session start, so their size is spent whether or not anyone wanted it;
  the detail belongs in the file the pointer names, where recall fetches it on
  demand. `0` disables the check. PROGRAM.md states the discipline under Core
  Memory Policy.
- `palinode doctor` gains `store_tree_clean`: counts modified and untracked files in
  `memory_dir` via `git status --porcelain` and warns above ten, with the one-step
  command to commit an existing backlog in its remediation. The complement to
  `git_remote_health`, which counts unpushed commits and says nothing about
  uncommitted files — the gap that let the backfill drift below go unnoticed.
- **Current-text projection for the index.** `palinode.core.projection`
  is a pure, versioned projection (`PROJECTION_VERSION = 1`) that removes the
  executor's own retirement renderings from a section's text: a whole line that is
  a `~~…~~ [superseded YYYY-MM-DD]` / `~~…~~ [RETRACTED YYYY-MM-DD …]` tombstone,
  and — for the mention-level `[RETRACTED YYYY-MM-DD r:<id>].` strike — just the
  struck span, keeping the sentences around it. Ordinary Markdown strikethrough,
  malformed markers, fenced code and inline-code examples are content and stay;
  unaffected lines are byte-for-byte; frontmatter is untouched; the projection is
  idempotent. Raw files, `-history.md` sidecars and `git log` are not touched — the
  retired wording is retrievable from all three and from `palinode_blame`.
- `palinode doctor` gains `projection_current`: counts indexed chunks whose
  derived text is on an older projection version (or none) so an operator can
  watch the migration converge; `palinode reindex` finishes it in one pass.
- **Bounded evidence resolution on search.** `search` takes an opt-in
  `resolve` on every surface (CLI `--resolve`, MCP / REST / plugin `resolve`:
  `none` | `linked` | `full`; default `none`, byte-identical to before). `linked`
  follows `superseded_by`, `contradicts` and `backed_by` from each hit forward and
  in reverse — which records name this one, read from the index's stored
  frontmatter and confirmed against the live file — with cycle detection, so a
  retired hit surfaces its visible successor without being presented as current
  and a correction ranked below the top-k still rides on the hit it corrects.
  `full` adds bounded unlinked discovery: exact lookups first (the hit's
  `entities` against the entity index, its `sources` / `claims` refs), then a
  keyword query on its identifiers and a neighbour query on its own stored vector.
  Every expanded record passes the same path guard and visibility gate the hit
  passed and carries `currency`, `freshness` and a projected-text excerpt. Each
  hit gains an `evidence` block (`replacements` / `conflicts` / `support` /
  `discovered`) with explicit `coverage`: `complete`, or `partial` with reasons
  from a closed vocabulary (`budget_exhausted:{edges,files,depth,replacement_chain,
  fallback_queries,fallback_reads}`, `target_hidden`, `target_missing`,
  `scope_mismatch`, `index_lag`, `fallback_disabled`) that never names a hidden
  record. Budgets are deterministic and separate — link traversal, replacement
  chains and discovery each have their own — under `search.evidence` in
  `palinode.config.yaml`. The resolver is read-only: no file write, no link
  write, no commit, no recall write-back, and it decides nothing about which side
  of a conflict wins (`palinode.core.evidence`).
- **Resolution policy over that evidence.** With `resolve` on, each hit
  also gains a `resolution` block decided once server-side and only rendered by the
  surfaces, so the MCP, CLI and REST readings of one hit cannot disagree. Three
  outcomes, and they stay distinguishable: `supported_current` (the record that
  stands, with the support that backs it), `unresolved_conflict` (every visible
  side kept, no winner) and `insufficient_evidence` (unknown as an explicit
  result). Only mechanically explicit changes resolve — a `superseded_by` chain
  ending at a standing successor, a declared retirement (archived / deprecated /
  superseded / retracted), a past `expires_at`. A `contradicts` link, a newer
  date, an `epistemic: fact` label, a similarity score, a rank position and a
  recall count can make a conflict *visible* but never retire a record or elect
  one. A newer proposal does not replace an accepted decision; a decision that
  disagrees with an observation is reported as `policy_implementation_mismatch`;
  production and staging observations coexist (scope, namespaced entity kinds and
  time windows are compared before anything is called a contradiction); a
  withdrawn replacement yields `insufficient_evidence`, never the value it
  replaced. Claim kinds come from the existing vocabulary only (`type`,
  `epistemic`, `status`) and a legacy untyped record stays `unknown`/`undated`
  rather than being assigned a date or an authority it never declared. Support is
  grouped by the origin it names (`claims[].source_id` + quote anchor,
  `sources[].ref`, `backed_by`), so known derived copies count once and unnamed
  lineage stays `unknown` — matching prose groups nothing. Reasons come from a
  closed vocabulary (`palinode.core.resolution`).
- **One canonical bounded-resolution operation, and a hook that consumes it.** `resolve` asks what memory holds *right now* — for a question
  (`query`) or for one record (`ref`), plus `context` refs the caller already
  holds, which are checked rather than assumed current. It ships on all four
  surfaces from one registry entry: `palinode resolve` (CLI), `palinode_resolve`
  (MCP), `POST /resolve` (REST), and the per-turn recall path in the core plugin.
  The result is a qualified bundle — `selected` (what stands, each with
  `currency`, index `freshness`, its raw `content_hash` revision and the refs a
  follow-up read would use), `replaced` (with successors), `conflicts` (groups,
  both sides intact, with reasons), `insufficient` (explicit unknowns),
  `coverage`, `source_revisions`, and `receipt_ref` (reserved, `null` until
  per-delivery receipts land). Deterministic templates, one renderer in
  `palinode.core.bundle`, so the three first-party surfaces cannot disagree about
  what stands. Seeds come from the same `store.search_hybrid` `/search` uses,
  with the same floor and the same telemetry exclusion, so an exact fact id or
  slug the vector arm blurs is still found by the keyword arm. No model is
  involved: with no embedder reachable it seeds from keyword search alone and
  says `degraded:keyword_only` in coverage. Read-only in both ledgers — no
  recall metadata and no retrieval-log row, because an operation a per-turn hook
  calls on every prompt must not inflate `recall_count` or nudge `importance`. **Conflict-preserving packing:**
  `max_items` / `max_chars` drop *whole units* in priority order (standing
  assertions, then conflict groups, then replacements, then unknowns); a conflict
  is never split, and a group that cannot fit is reported by ref with
  `budget_exhausted:conflicts`, so budget pressure can shrink an answer but never
  settle a contested one. `max_chars` bounds the rendered bundle, frame included.
- **Per-turn recall now routes through resolution.** The
  `UserPromptSubmit` hook `palinode init` installs, and `buildRecallContext` in
  the core plugin, call `/resolve` for the prompt and inject the rendered bundle
  under a **250 ms deadline** (`PALINODE_HOOK_RESOLVE_DEADLINE`). Past the
  deadline the turn falls back to today's search payload byte for byte, prefixed
  with `resolution unavailable (deadline) …` — never silently, because an
  unchecked hit presented as a resolved answer is the failure this exists to
  prevent. `PALINODE_HOOK_RESOLVE=0` restores the pre-resolution channel exactly.
  Session-start priming is deliberately unchanged and keeps its own payload and
  budget: a startup digest is orientation, not an answer. Routing among ordinary
  recall, bounded resolution and explicit follow-up reads is documented in
  `docs/HOW-MEMORY-WORKS.md` and `plugins/core/README.md`.
- **Context delivery receipts.** Every delivery now produces a receipt
  (`palinode.core.receipt`): a bundle id, the policy version it was served under
  (package + projection + a fingerprint of the policy-relevant config), the
  server-resolved caller scope, the clock it was evaluated on, the next known
  temporal transition among the delivered records (earliest `expires_at` or a
  declared future `date`; `null` when none is known), and — per supplied record —
  its ref, its **exact source revision** (the raw hash `check_freshness` compares,
  named by basis so hash domains are never mixed), currency, freshness, span
  integrity, disposition (`selected` / `replaced` / `conflict_side` /
  `insufficient` / `evidence_only`) and origin. Known lineage is grouped: a
  snapshot and a session summary citing one observation's anchor are one group at
  that observation's revision, not two independent witnesses, and an unanchored
  record stays `unknown`. It records what was *supplied*, never what influenced
  anything. `palinode_search` renders the receipt (one line without `resolve`, the
  full public view with it), `/search` returns it beside the unchanged results
  array when the request sets `receipt: true`, `/context/prime` returns one for the
  digest, and the CLI prints the bundle id in text mode. The public view carries
  refs, hashes and dispositions — never memory text and never the query; the
  internal diagnostics view carries the request. The existing retrieval log
  (`.audit/retrievals.jsonl`) carries the receipt fields on each row it already
  wrote, additively and with no migration, so `palinode trace` now reports which
  deliveries a file was supplied in, at which revisions, under which disposition.
  The cross-request reuse contract a future bundle cache must satisfy is recorded
  and pinned by `receipt.reuse_key` — caller access, query scope, policy version,
  source revisions and time-sensitive applicability (an unchanged file whose acting
  state expired at noon changes the key) — without adding a cache.
- **Explicit backing policy and revalidation receipts.** Two optional
  frontmatter fields, both absence-is-neutral. `backing_policy: all-of | any-of`
  is the only thing that lets a checker conclude anything from a multi-source
  `backed_by` list — `all-of` says the record stands only while every named
  source does, `any-of` while at least one does, and a list declaring neither
  stays advisory, exactly as every legacy list is: findings are reported per
  source and the outcome changes only when all of them are gone. An unreadable
  value reads as advisory, because a policy that cannot be read must not make
  the checker more confident. `revalidated: [{ref, revision, at}]` records that
  a record's author checked a named source at a named revision; a backing counts
  as revalidated only when that revision equals the source's *current*
  whole-file SHA-256 (the same `file_sha256` basis a delivery receipt names), so
  re-saving a dependent — or reformatting it — certifies nothing, and a receipt
  never revives a source that was retired. Recording the same `(ref, revision)`
  again is a no-op; a new revision replaces that ref's entry, the previous one
  staying in git. Where a check should become durable state it rides the
  existing write-time marker queue as a `revalidate` job, which re-checks
  against live disk, writes one `stale_backing` entry per finding
  (`op: revalidate-check`, with the hop and the reason), removes entries an
  explicit revalidation cleared, re-indexes and commits — no prose rewritten, no
  `status` changed, and no replacement value ever derived from a source's
  change. Specified in `docs/EXECUTOR-SPEC.md`; the support cache's reuse test
  is in `docs/DELIVERY-RECEIPTS.md`.

### Changed

- **The resolve bundle packs through the shared packer, and no consumer slices
  the result.** `palinode.core.bundle` no longer carries a
  packing rule of its own: each outcome becomes a `palinode.core.packing.Unit`
  — assertions, one unit per conflict group (never split), explicit unknowns,
  and replacements at background priority — and the same `pack()` the
  session-start digest uses decides what fits. Both caps are enforced now, not
  just characters: `BundleBudget` gains `max_tokens`, defaulting to
  `context.recall_max_tokens`, and a token-bound omission is reported as
  `budget_exhausted:tokens` rather than folded into the character reason. On
  the consuming side the two client-side string slices are gone: the plugin
  core exports `trimToUnitBoundary`, and both it and the shipped
  `UserPromptSubmit` hook cut only between units — a block that does not fit is
  dropped whole, and a contested block that is cut is replaced by the server's
  own `⚠ N conflicts omitted for budget — see …` stub, evicting ordinary rows
  to make room for it. A final character slice is exactly how a payload the
  server packed honestly arrives with one side of a conflict missing.
- **Every resolve bundle carries a delivery receipt.**
  `receipt_ref` is no longer always `null`: the bundle builds its receipt over
  the records it actually delivered — what stands, what was replaced, every
  conflict side (including the sides a budget omitted, which the notice names),
  the explicit unknowns and the support a kept assertion rests on — and returns
  the public view as a new `receipt` key, with the id also on the rendered
  `Receipt:` line. Each record carries the disposition the bundle assigned
  rather than one re-derived from currency, and the revision domain it came
  from. Building it writes nothing: resolve still records no recall and no
  retrieval-log row.
- **Evidence records report the revision they were read at.** An
  `EvidenceRecord` now carries the SHA-256 of the file the evidence layer read
  to build it, so a receipt reports `file_sha256` for records carried in an
  `evidence` block instead of `revision_basis: unknown`. Additive on the
  evidence payload (one new `content_hash` field per record); the whole-file
  hash and a search row's indexed per-section hash remain different domains and
  are never compared.
- **Compaction prompt v5.** Adds `ARCHIVE_BEFORE` to the operations
  table and the output example, and tells the model in rule 4 to prefer it for a
  run of stale dated status lines — a proposal sized by the number of facts is
  truncated before it can be applied — and that lines already retired by the
  store's retention policy are not in `EXISTING_FACTS`. Rules 5, 8 and 9 keep
  their v4 wording and the numbering is unchanged. `palinode doctor`'s
  `prompts_current` check and `palinode prompt sync` pick the new version up on
  their own; the v4 body hash stays in the shipped-hash catalogue, so a store
  still on v4 is recognised as pristine and is refreshed rather than treated as
  operator-edited.
- **The session-start digest is budgeted, and truncation never manufactures
  certainty.** `palinode.core.packing` is a pure packer over *units* —
  indivisible pieces of an injected payload, each carrying `kind`, `priority`,
  `refs`, `qualifiers` and its rendered `text`. It packs in priority order and
  degrades in one direction only: a plain row may be demoted to its gist and
  pointer, but a unit is never split, a kept unit never loses a qualifier, and a
  conflict group is kept whole or replaced by one explicit `⚠ N conflicts
  omitted for budget — see <refs>` stub that keeps every source pointer. A
  budget can cost you detail; it can never make a contested claim look settled,
  or an unchecked absence look like a checked "no". Every omission is visible:
  `Packed.omitted`, `Packed.truncated_reason`, a `_budget` object on the
  `/context/prime` response, and a WARNING log line — never a silent slice.
  `build_context_digest` / `format_context_digest` route through it with the
  digest's existing `MAX_*` count bounds as the packer's input rather than as a
  second truncation, and with the heading and memory-contract hint reserved so
  the cap lands on the string a harness actually receives. New config, on the
  existing `context` block: `injection_max_chars` (6000) / `injection_max_tokens`
  (1500) for the once-a-session startup payload and `recall_max_chars` (3000) /
  `recall_max_tokens` (750) for the per-message recall block — budgeted
  separately because they are paid at different rates; tokens are estimated at
  4 chars/token and named as an estimate. `0` on both members of a pair restores
  the previous behaviour byte for byte.
- **`palinode/prompts/shipped-hashes.json` records body hashes and says so.** `schema: 2` with a `hash_domain: "body"` marker; a palinode that
  compares whole-file hashes now refuses a body-domain manifest (and vice versa) with a
  message naming both, rather than matching nothing and calling every store prompt
  edited. The catalogue is regenerated from every historical blob of the prompt files by
  `scripts/regen-prompt-hashes.py` — 42 body revisions across the nine prompts — so a
  prompt bump re-derives it instead of relying on someone remembering to prepend a hash.
  Regeneration is a union: hashes already recorded are never dropped, because a shallow
  or squashed clone knows about fewer revisions than the stores in the field do.
- **The index is derived from the projected text.** `indexer/reconcile.py`
  applies the projection to each section after the raw parse fixes section ids and
  raw hashes, so FTS and the vector index see the same current content and a
  superseded or retracted assertion no longer ranks or renders as current beside its
  successor. Two hash domains, two columns: `chunks.content_hash` stays a hash of
  the raw section (what `check_freshness` and quote-anchor verification compare
  against); `chunks.projected_hash` + `chunks.projection_version` describe the
  derived text. A chunk on another projection version is re-derived on its next
  reconcile; a pre-upgrade row whose stored text already equals its projection is
  stamped in place without re-embedding, so a fresh rebuild and an incremental
  reconcile converge on the same rows. Cold-embed deferral is unchanged and
  observable as before. `index_file` reports `chunks_reprojected` and
  `chunks_stamped` alongside the existing counters.

- Homebrew setup documents a complete local install, stable executable paths for
  editor connections, and service restarts on upgrade. The tap's release workflow
  prepares reviewed stable-version updates with installation and upgrade checks;
  the release runbook verifies Homebrew distribution separately.
- **Compaction prompt v4.** `specs/prompts/compaction.md` goes from
  `version: 3` to `version: 4`; the v3 implicit-KEEP contract and the rule numbering
  are unchanged. Rule 8 now says *never overturn* an ACTIVE_DECISION — the decision
  wins *for action*, and nothing is superseded, archived or retracted because a
  decision disagrees with it — and rule 9 names a fact **observed later** than the
  decision it conflicts with as the PROPOSE_CONTRADICTS case, not a rule-8 case: the
  link records that the world disagrees, and retires nothing. Rule 5 requires RETRACT
  to cite its evidence *in context*: the op carries `falsified_by` naming the
  `category/slug` memory or the fact id that falsifies the retracted one, and the
  rationale names it too; "known to be incorrect" with no citation is forbidden. The
  RETRACT row and the Output Format example show `falsified_by`, and rule 10 covers
  both ref fields. Each RECENT_NOTES entry is now headed by its `(ref: category/slug)`
  so the model has a note ref it can copy, as it already had for decisions. The rig
  smoke on v0.19.0 showed the production model answering a dated decision plus a
  later dated observation with SUPERSEDE and a fabricated RETRACT; `palinode doctor`
  (`prompts_current`) reports stores still on v3 and `palinode prompt sync` refreshes
  a pristine copy.
- The executor's retirement guard now covers `RETRACT` as well as `ARCHIVE`:
  on a superseded-only (identity / profile) document a `RETRACT` is applied only when the
  op carries a non-empty `falsified_by` naming the memory or fact in context that
  falsifies the retracted one — the RETRACT analogue of `superseded_by`. Without it the
  op is rejected as `protected_rejected`, the reason is logged, the content is unchanged
  and no history is written. RETRACT on an age-eligible document is untouched, and
  `SUPERSEDE` still carries its evidence as `new_text`. The v0.19.0 rig smoke showed the
  production model fabricating a RETRACT ("known to be incorrect", nothing in context)
  against an identity fact; the guard checks a field, never prose, so determinism
  holds. The compaction prompt documents the field as well.
- `bench.abstention` gains `--fts-threshold`, records the resolved BM25 floor in its
  `parameters` block, and states that floor in the rendered report — so a published
  abstention run names the floor it ran at instead of implying the configured default.
  The *BM25 arm contribution* preamble and the `SearchConfig` / `rank_hybrid` docstrings
  now describe the two arms as having independent floors, which has been true since the
  relative FTS floor shipped but was still documented as one shared threshold
  ([#202](https://github.com/phasespace-labs/palinode/pull/202), thanks
  [@WilliamK112](https://github.com/WilliamK112)). Measured across three seeds at
  `fts_threshold` 0.4 and 0.0: identical top-5 results at all seven vector thresholds,
  no control-recall loss, no increase in no-answer hits, BM25 participation steady at
  45/138 — no observed top-five or control-recall loss on that protocol. Contributor-reported;
  the override and recorded parameter are what make it repeatable.

### Fixed

- **An unlinked correction now reaches the reader, not only the payload.** The fallback discovery finds a correction that carries no typed
  link and shares no vocabulary with the record it bears on, and `resolve` put
  it in the structured bundle — but the rendered `text` printed neither support
  nor discovery refs, so the per-turn hook injected a string in which the
  correction was invisible and a reader answered confidently from the record it
  corrects. A standing assertion now names its declared backing on one
  `support: <ref>, …` line, and each unlinked record discovery found beside it
  on a line of its own: `⚠ also found (unlinked): [<ref>] [<currency>] — <≤120
  character excerpt>`. Both are rendered as indented continuations of the
  assertion's own unit, so the packer keeps them with it, charges them to the
  budget, and every consumer's trim cuts on the same boundary. Refs and a short
  excerpt only — the record itself is one `palinode_read` away. A record with
  neither support nor discovery renders byte-identically to before.
- **A contested side now carries its own qualifiers in the rendered text.** A conflict group printed its shared reasons and its sides'
  statements, but not what qualified each *side* — so a contested pair in which
  one side rests on a source that was retired out from under it read as two
  equally supported claims. Each side's row now ends with the same bracketed
  labels the session-start digest and search results use (`⚠ contradicts:` /
  `⚠ stale backing:` / `epistemic:`, the two-hop `…@<hop>:<reason>` findings
  included), rendered by calling the digest's own labeller so the two surfaces
  cannot drift. The labels are part of the unit the packer measures: a budget
  that cannot afford them cannot afford the group either, and drops it whole
  with the notice that names it — never a side stripped of its qualification.
- **A retired source now reaches the conclusions that rest on it, at both hops.** Retiring a source flagged its *direct* dependents, once, when
  the retirement fired. A conclusion two hops out stayed unqualified until some
  later maintenance pass reached it, a source retired after the last pass was
  never noticed at all, and re-saving a dependent cleared the flag under the
  convention that the writer had re-verified it — which a whitespace edit
  satisfied just as well. Every hit, and any replacement that could stand in its
  place, now gets a bounded read-time support check: each `backed_by` source and
  each of *their* sources, to `search.evidence.max_support_hops` hops (new,
  default 2), one read per source, cycle-terminating, charged against the same
  file budget, with `budget_exhausted:support_hops` in coverage when the walk
  stopped short. Findings ride the resolution block's qualifiers as
  `stale_backing:<ref>@<hop>:<reason>` — no new response field — and keep three
  things apart: support **withdrawn** (the source was archived, superseded,
  expired, retired by location, or retracted with nothing named as falsifying
  it — the dependent is uncertain), a **disproven** conclusion (the source names
  `falsified_by`), and a source that merely **moved** (its revision is no longer
  the one the record recorded as revalidated — a prompt to re-verify, not a
  withdrawal). Losing support yields `insufficient_evidence` with
  `support_withdrawn` or `support_disproven`: never the opposing claim, and
  never the value the retired source used to carry. A ref no file answers to is
  coverage (`target_missing`), never a withdrawal — absence is not a retirement;
  a source the requester may not see contributes `target_hidden` and nothing
  else. `lint` reports what the check found beside what a retirement persisted,
  without double-reporting a ref already flagged.

- **A note under `archive/` is retired by location, never presented as current.** The weekly pass and `archive_memory` move a note into
  `archive/` without rewriting a byte of it, so its frontmatter still said
  whatever it said when the note was written — and the lifecycle classifier,
  which read frontmatter only, called it *unmarked*, i.e. usable. Search
  indexes `archive/` on purpose, so an archived March daily note could be
  selected as a current assertion by `resolve`. Any `archive` directory
  segment in a record's path now retires it (reason `path:archive`), ranked
  below a declared retirement (a note that says `status: archived` is still
  reported by its declaration) and above everything else, so a note under
  `archive/` that still claims `status: active` is retired anyway. Nothing
  under `archive/` is ever unmarked. History stays findable: `archive/` is
  still indexed, still searchable, and `palinode_read` on an archived file
  still works — only the lifecycle verdict changed, and `currency` /
  `currency_reason` now say why.
- **The store's own prompts are no longer treated as memory.** A provisioned
  store keeps its editable consolidation prompts at `specs/prompts/*.md`, and five walks
  tested only a path's *first* segment against a set naming a legacy top-level `prompts`
  directory — so `specs/…` passed and the prompt files were listed by `GET /list` (and
  therefore injected by the SessionStart hook), browsable in the provenance UI, in scope
  for the advisory project review, candidates for the session-start context digest,
  reachable as `backed_by` dependents, and indexed for search. One shared predicate
  (`palinode.core.skip_dirs.is_skipped_path`) now answers "is this a memory file?" for
  all five surfaces and for the indexer, matching every directory segment against a
  never-memory set (`specs`, `prompts`, `logs`, `.palinode`, `.obsidian`, `.git`) plus
  whatever each surface adds; `daily`, `archive` and `inbox` stay per-surface, so no
  other selection changed — the digest still reads `inbox` for open action items. A
  `palinode reindex` drops prompt chunks an earlier index left behind (the existing GC
  pass), and nothing reads prompts through the index: every consumer reads the files.
- **`palinode prompt sync` compares prompt bodies, so a machine-rewritten frontmatter is
  no longer mistaken for your edit.** A store writes its own prompt
  frontmatter — the cross-reference updater and the description backfill both rewrote
  `specs/prompts/*.md` in place — and the whole-file sha256 `sync` compared therefore
  matched nothing on any store whose watcher had run, reporting all nine prompts as
  `kept-edited`. The recommended fix was `--force`, the "discard my edits" hatch, which
  made a real edit and a machine rewrite indistinguishable. Both sides are now hashed
  frontmatter-stripped, through the same reader consolidation uses to build the system
  prompt: an added, reordered or requoted frontmatter field leaves a prompt
  `refreshed`/`unchanged`; one changed line of prompt text is still `kept-edited`;
  `--force` and the sync provenance commit are unchanged. Stores that only had
  machine-rewritten frontmatter no longer need the one-time `--force` the 0.19.1
  compatibility note called for.
- `palinode doctor`'s `watcher_alive` probed only `systemctl --user
  palinode-watcher.service`, so a host running the watcher as the **system** unit
  `palinode-indexer.service` passed via the `ps` fallback and was then told to install
  a unit it already had — advice that would have installed a second watcher. The check
  now probes the system manager first and `--user` second, accepts both
  `palinode-watcher.service` and `palinode-indexer.service` (plus the installer's
  `WATCHER_UNIT_NAME` override when exported), names the manager and unit that
  answered, and only suggests installing a unit when none is active under either
  manager.
- A write-time `UPDATE` proposal that carries no replacement text is now skipped — logged
  with the target fact id and counted as `translation_skipped` in the check's
  `applied_stats` — instead of rewriting the target fact with the whole body of the
  just-saved memory as its `new_text`. As with the `DELETE` sibling, a
  multi-line save used to land in the target file as one "fact line" carrying every
  fact id it contained, duplicating each of them. An `UPDATE` *with* text is applied
  exactly as before; `new_text` is never derived from the saved body.
- Overwriting an indexed chunk's text left its **old FTS5 tokens** in the keyword
  index: `chunks_fts` is an external-content table whose `'delete'` command must be
  fed the values as indexed, and `write_chunk_row` overwrote the `chunks` row first,
  so a term that no longer appeared in a chunk kept matching it after any edit. The
  old tokens are now removed before the row is rewritten (only when the FTS shadow
  table holds that rowid). Surfaced by the projection migration, where a re-derived
  chunk still matched the retired wording.
- A cold-embedder (FTS-only) rewrite of a chunk whose text changed kept the chunk's
  **previous vector**, so the row read as embedded and the promised re-embed never
  followed — vector search kept ranking the old wording. An empty embedding now drops
  the stale `chunks_vec` row, which is the exact signal the reconcile planner
  re-embeds on once the embedder is warm.

- A write-time `DELETE` proposal that carries no replacement text now translates to the
  executor's `ARCHIVE` — the target fact is retired into its `-history.md` sibling and
  nothing is inserted — instead of a `SUPERSEDE` whose `new_text` fell back to the whole
  body of the just-saved memory. A multi-line save used to land in the target file as one
  "fact line" carrying every fact id it contained, duplicating each of them. A `DELETE`
  *with* text still becomes a `SUPERSEDE` with exactly that text; on a superseded-only
  (identity) document the text-less form is refused by the retirement guard as
  `protected_rejected`, logged, with the target untouched.
- **Search freshness is index/source agreement; assertion currency and cited-span
  integrity are separate, labelled fields.** `check_freshness` compares a
  chunk's stored section hash against the file on disk, and that is all it can say —
  a chunk that still carries a superseded fact's `~~struck~~ [superseded …]` tombstone
  is `valid` because the index faithfully reflects the file. The MCP renderer showed
  that as `✓ valid`, which read as validation of the assertion. Every search result
  now carries three answers, kept apart: `freshness` (unchanged field, values and
  meaning: `valid` | `stale` | `unknown`), `span_integrity` (whether the record's
  `sources:` quote anchors are still present verbatim in the files they cite, via the
  `palinode_blame` verifier: `unanchored` | `ok` | `anchor_tampered` |
  `source_drifted` | `source_missing`) and `currency` (from the lifecycle classifier
  on the file's *live* frontmatter plus the chunk text: `current` | `retired` |
  `contested` | `unmarked`, with `currency_reason` naming the deciding signal —
  `status:archived`, `superseded_by: …`, `retired fact text`, `contradicts: …`).
  `palinode_search`, `palinode search` (text output, which rendered no freshness at
  all before) and the UI search list each label them separately —
  `[index matches source]` / `[⚠ index stale]`, `[⚠ cited quote: source_drifted]`,
  `[⚠ retired: …]` / `[⚠ contested]` — with no "verified" or "current" wording next to
  the agreement badge; `current` and `unmarked` are unlabelled, as in the session
  digest. Compatibility: the existing field is untouched and every consumer of it
  (`write_time`'s stale check, the JSON output) keeps its meaning; the new keys are
  additive; stored hashes, the index and the MCP schema are unchanged. Deriving a
  current assertion text from the history and resolving explicit changes are
  separate work.
- **The write-time contradiction check applies its proposal to the file that owns the
  target fact, and only if that fact is still what it was proposed against.**
  The check retrieves candidates across every stored memory, but the executor was
  always run on the just-saved file: a proposal naming a fact in another file was
  dropped as `unmatched` (the check could never act on the memories it was built to
  correct), and one naming an id present in both the saved file and a candidate mutated
  the saved file's copy — the wrong target. Ops are now routed by ownership within the
  candidate set the model saw; an id carried by more than one candidate file is
  rejected (`ambiguous_rejected`), and a target whose indexed section hash no longer
  matches the file on disk — edited between proposal and application — is rejected
  (`stale_rejected`) rather than overwritten last-write-wins. An id no candidate carries
  still falls back to the saved file, where the executor reports it `unmatched`. The
  dedup commit now stages the target's `-history.md` sibling with it (a write-time
  SUPERSEDE previously left the history entry untracked), and a mutated target is
  re-indexed in-process so its row is current for the next check rather than waiting
  on the watcher. Both counters appear in `applied_stats` (`palinode save --sync`, the
  API's `write_time_check`) whenever ops were routed.
- **A retired memory is never presented as current, on any surface.** Recall
  and consolidation input now share one lifecycle classifier,
  `palinode.core.lifecycle.eligibility`: pure, clock-injected, and speaking only the
  existing vocabulary (`status` / `lifecycle` archived, deprecated, superseded,
  retracted; `superseded_by`; `expires_at` on the TTL sweep's clock). A record is
  *current* (declared live), *retired*, or *unmarked* — a legacy memory with no
  `status` stays usable and stays unmarked, exactly as an absent `epistemic` is not
  promoted to `fact`. The session-start digest (`POST /context/prime`,
  `palinode_session_init`, `palinode prime`) used to select a `status: archived`
  decision still under `decisions/` as a recent decision and to drop a snapshot's
  `contradicts`, `stale_backing` and `epistemic` on the way to the row, so a contested,
  unverified snapshot became an unqualified startup summary. Every digest section now
  selects through the classifier, and a usable row carries those three qualifiers —
  as JSON keys on the REST response, and as the same `⚠ contradicts:` / `⚠ stale
  backing:` / `epistemic:` labels `palinode_search` results use in the MCP and CLI
  text. "Recent" orders by the record's effective date (declared `date`, else the
  save path's `last_updated` / `created_at`); a file's mtime is no longer a new
  effective decision and only breaks ties among undated records, which rank last.
- **Archived-in-place decisions no longer govern compaction, and retired facts are
  distinguished from current ones in the propose input.** The compaction
  prompt's `ACTIVE_DECISIONS` withheld only `status: superseded`, so a decision
  archived in place was supplied to the model as a governing constraint; it now
  withholds every retired decision through the same classifier (unmarked legacy
  decisions remain, as before), and the propose-side guard's `decision_refs` shrink to
  match. `EXISTING_FACTS` is now exactly the current facts; a bullet the executor
  already retired in place (`~~struck~~ [superseded …]` / `[RETRACTED …]`) moves to a
  `## RETIRED_FACTS (… — history, not current state)` block with its id, text and
  marker intact, so nothing about source identity or history is lost and the guard
  still counts it as in context. Only Palinode's own markers are recognised — prose
  strikethrough and a mid-bullet mention strike stay current facts. The executor,
  `retirement.classify` and the compaction prompt (still v4) are unchanged.
- **An uncited RETRACT no longer reaches the executor, and no proposal retires an
  auto-footer link.** The consolidation runner now runs a deterministic
  propose-side guard on the parsed operations, before the `allowed_ops` filter and
  before `apply_operations`, in both the weekly and nightly passes. A `RETRACT` whose
  `falsified_by` (or, when the field is absent, a memory ref or fact id named in its
  rationale) does not resolve to something that was in the prompt — the EXISTING_FACTS
  ids, the rendered ACTIVE_DECISIONS refs, the rendered RECENT_NOTES refs — is
  downgraded to `PROPOSE_CONTRADICTS` linking the fact to the group's latest note,
  with `(downgraded from RETRACT: no in-context evidence cited)` appended to its
  rationale; the downgrade is logged and counted as `retract_downgraded` in the run
  summary (dry-run included). When no note ref exists to link to, the op is dropped
  under the same count; the RETRACT is never applied. A `RETRACT`, `ARCHIVE` or
  `SUPERSEDE` whose `id` is a bullet under `<!-- palinode-auto-footer -->` is rejected
  and counted as `footer_op_rejected`: footer wikilinks are navigation, not claims,
  and a dogfood weekly pass had applied a RETRACT whose rationale described one fact
  and whose id was a `[[wikilink]]` bullet under the auto-footer. The guard checks that a citation
  resolves and nothing more — a citation is necessary evidence, not proof.
- An explicit `retirement_policy: age-eligible` declaration on a `decisions/` document
  now overrides the lint proposer's `decisions/` conservatism: `palinode lint --propose`
  nominates it for a staleness `ARCHIVE` like any other age-eligible document instead
  of skipping it with `proposer: conservative class (decisions/)`. The conservatism
  still applies to undeclared decisions, and that skip reason now names the
  declaration as the way to opt in.
- **The weekly pass no longer retires notes it never consolidated.** One
  dogfood run reported `projects_compacted: 1, notes_archived: 65`: 49 of the moved
  notes carried no `project/` reference at all (so they formed no group and no model
  read them), 16 belonged to a group that proposed zero operations and was never
  logged or counted, and one was today's live `daily/<date>.md`, which
  `POST /session-end` was still appending to — splitting the day and dropping those
  sessions from the activity gate's `daily/*.md` count. Three rules now hold in
  `_partition_notes_for_archive`: a note with no `project/` reference stays in place
  (`notes_no_project`); the current UTC day's daily note is never moved
  (`notes_today_kept`); and a group that reached the model and came back with nothing
  — or whose every op the `allowed_ops` filter removed — is a decision, so its notes
  retire (a quiet store must still drain `daily/`) but the group is named in one INFO
  line per run and in the summary as `projects_no_ops` / `groups_no_ops` and
  `projects_all_ops_filtered` / `groups_all_ops_filtered` (both passes, dry-run and
  real). The left-in-place warning gives each note's reason; today's note, the expected
  outcome of every mid-day run, is reported on its own INFO line instead. Archival is now gated on
  any group reaching a decision rather than on `projects_compacted > 0`.
- The activity gate no longer defers the nightly every other tick. `last_run_at` was
  stamped at the pass's *completion*, so a daily cron with the default 24 h minimum
  always arrived a minute short the next day and deferred; the nightly silently became
  every other night on any store where the pass did real work. The stamp is now the
  pass's start time, the elapsed floor tolerates one hour of cron jitter (the ceiling
  does not), and a `partial` pass — a project group failed without raising — no longer
  resets the clock, so the failed group is retried at the next tick as the docstring
  always promised.
- Test isolation: the session-end timeout drift guards ran their fresh imports by
  evicting `palinode.cli._api` and `palinode.core.defaults` from `sys.modules`, which
  split module identity for the rest of the session and made five session-end
  integration tests fail with `ECONNREFUSED` whenever that file ran first. Those checks
  now run in a subprocess, the e2e fixture asserts the CLI and the fixture share one
  `api_client` singleton so the failure names itself, and a structural guard fails any
  test that evicts a `palinode.*` module.
- Memory-file commits no longer fail on a transient `.git/index.lock` collision. Every
  writer (save, backfill, consolidation, `bootstrap-ids`, the watcher's cross_refs
  updates) commits through one helper, and two of them active at once made git refuse
  the loser with `index.lock: File exists`, which the helper reported as terminal and
  left the file dirty — a whole-store `bootstrap-ids` racing the watcher stranded 82
  files that way. The stage-and-commit pair now holds a process-wide lock, so threads in
  one server never race each other, and a collision with another process is retried
  five times with a short jittered backoff (worst case about a second) before it is
  reported. Other exit-128 failures are still terminal on the first try.
- The deferred description backfill (`POST /generate-summaries`, the watcher's
  description-fill route) now git-commits what it writes. Both frontmatter injectors
  were a bare read-modify-write, so a save whose CHAT call was slow got its description
  later but never a commit; a store with a slow chat host accumulated one dirty file per
  save while every save reported `git_committed: true`. Touched files are committed in
  batches of fifty as `palinode backfill: N descriptions, M summaries (palinode
  <version>)`, so a restart mid-walk strands at most one batch, and the response gains
  `commits` and `files_committed`. Honours `git.auto_commit: false`.
- README quickstart step 3 documents `palinode start` alongside the two-process form,
  with the prose as shell comments so the block survives a copy-paste and with the
  `PALINODE_DIR` prefix on every command
  ([#160](https://github.com/phasespace-labs/palinode/pull/160), thanks
  [@Mayanksuthar07](https://github.com/Mayanksuthar07)).
- **Diagnostic check results no longer cite unfollowable private issue references ([#205](https://github.com/phasespace-labs/palinode/issues/205)).**
  `git_commit_ready`, `memory_dir_exists`, and `recall_write_health` carried bare `#NNN`
  references in their `linked_issue` fields (and in `recall_write_health`'s remediation
  message) that either pointed at non-existent numbers or resolved to unrelated public
  issues. These have been cleared to `None` and the remediation message updated. A new
  AST-based test guard (`test_no_issue_refs_in_diagnostics_strings`) prevents bare issue
  numbers from being reintroduced into string literals across `palinode/diagnostics/`.

### Removed

### Security

- **The URL ingester vets every redirect hop, and every address a host resolves
  to.** `is_safe_url` ran once against the submitted URL and `httpx`
  then followed redirects unchecked, so a public page answering `302 Location:`
  with an internal address reached that address through `/ingest-url`,
  `palinode ingest --url`, and the `palinode_ingest` MCP tool. Redirects are now
  followed by the ingester itself — at most five hops, each one resolved and
  vetted before it is requested — and the address test is a policy check rather
  than a list of bad ranges: an address must be globally routable (`is_global`,
  excluding multicast), which also refuses carrier-grade NAT, 100.64.0.0/10, the
  range a tailnet lives on. Resolution moved from `gethostbyname` to
  `getaddrinfo`, so IPv6-only hosts resolve, IPv6 loopback is refused on policy
  rather than by a failed lookup, and *every* answer is vetted — one internal
  address among a host's records rejects the host. Rebinding between the check
  and the connect remains open: `httpx` resolves the name again when it dials.
  The check runs before each request, not on the connection: the resolved address is
  not pinned, so a host whose answer changes between the check and the connect is not
  covered by this guard.

## [0.19.1] — 2026-09-11

**Compatibility:** existing stores refresh `compaction.md` (v3) with `palinode prompt sync`.
Consolidation prefers prompts in the memory store (`$PALINODE_DIR/specs/prompts/*.md`),
falling back to the installed package only when a store copy is absent. Upgrading does not
replace an existing store copy: a store still on v2 keeps asking the model for a verdict on *every* fact, which is
the output-volume bug this release fixes. `palinode doctor` reports the gap
(`prompts_current`, store version 2 vs packaged version 3) and `palinode prompt sync`
performs the refresh, replacing only copies whose content still matches a released version
and reporting the ones you have edited instead of overwriting them. Two more one-time steps apply to stores that predate this release. A store whose watcher ran before 0.19.1 had its prompt frontmatter rewritten by the cross-reference updater, so `prompt sync` reports every prompt as edited: check `palinode prompt sync --dry-run` and `git log -- specs/prompts` for real edits, then run `palinode prompt sync --force` once. And status documents written before this release carry no fact ids, so consolidation skipped them — and reported success — on every pass: `palinode doctor` (`consolidation_targets_tagged`) names them, and `palinode bootstrap-ids --file` mints the ids for one document (`palinode bootstrap-ids --file projects/<project>-status.md`). Until then the pass skips the document and now says so.

### Added

- **`palinode doctor` names consolidation targets nothing can compact
  (`consolidation_targets_tagged`).** The runner harvests only bullets
  carrying a `<!-- fact:id -->` marker, so a target document with body bullets and
  no markers is inert: every pass over it proposes nothing and reports success. The
  new `fast` check reads every `projects/*-status.md` (plus the target of any project
  a recent daily note mentions) and warns with the file name, its untagged-bullet
  count, and a ready-to-run fix. Documented in `docs/DOCTOR.md`.
- **`palinode bootstrap-ids --file <rel-path>` tags one memory file.** The
  whole-store walk is the wrong instrument when `doctor` has named a single inert
  status document. Same minting, same provenance commit, idempotent; the path is
  guarded and anything resolving outside the store is rejected. Also available as
  `POST /bootstrap-fact-ids {"file": "..."}`; a bodyless POST still walks the store.

### Changed

- **The compaction prompt stops asking for a verdict on every fact — KEEP is now implicit
  (`compaction.md` v3).** v2 said "decide what happens to each fact" and opened its
  example output with `{"op": "KEEP", …}`, so the response grew with the document: on a
  449-fact status file the model emitted one KEEP per fact, ran into
  `consolidation.llm_max_tokens` (2000) after roughly 100 of them, and returned a JSON array
  with no closing `]`. The parse produced no operations, and a minute-long LLM call was
  reported exactly like a quiet week. v3 asks for **only the operations that change
  something** — UPDATE / MERGE / SUPERSEDE / ARCHIVE / RETRACT / PROPOSE_CONTRADICTS — and
  states that every fact not named in an operation is kept unchanged. Omitted facts
  retain their existing text.
  An empty array is now documented as a complete answer meaning "nothing to change", and an
  explicit KEEP is still accepted and still a no-op — it is simply never required. No judgment
  rule changed: the ACTIVE_DECISIONS constraint, the no-winner PROPOSE_CONTRADICTS rule, the
  `category/slug` ref format and the rationale requirement are unchanged, and keep their
  numbering. Measured on a seeded 300-fact store: the v2-shaped response overruns the token
  cap and applies nothing, while the v3-shaped response carries the same four judgments in
  under 900 characters and applies all four. `llm_max_tokens` is unchanged — the point is that
  the output no longer scales with the document.
- **`json-repair` is now a declared runtime dependency.** `op_parse` imported it inside an `except` branch to recover malformed model JSON, but it was in neither `pyproject.toml` nor any install — so the documented recovery path had never once run in production, and every malformed proposal fell through to "no operations". Declared rather than deleted: it is pure Python, ~25 KB, MIT, with no required transitive dependencies, and it is the difference between a salvageable proposal and a discarded one. Its test no longer `importorskip`s — a missing module is now a broken install, not a reason to pass silently.

### Fixed

- **`palinode prompt sync` commits the prompts it writes.** The refresh wrote the
  packaged bytes into `$PALINODE_DIR/specs/prompts/` and returned, leaving the store dirty
  with no record of which release the prompts came from — and `git log -- specs/prompts` is
  the only place a store says *when* consolidation started running a given prompt revision,
  which is when the model's proposals change shape. The written files are now staged
  explicitly and committed in one commit naming each prompt and the version it now declares
  (`palinode prompt sync: refreshed compaction.md→v3; added trajectory-extraction.md
  (palinode 0.19.1)`), recording `--force` when it was used since that is the
  operator-discarded-edits event worth finding later. `--dry-run` still writes and commits
  nothing, a sync with nothing to write makes no empty commit, and `git.auto_commit: false`
  leaves the files uncommitted and says so. The writes go through the store's guarded atomic
  write primitive, so a prompt path is validated against `PALINODE_DIR` like every other
  memory write; `--format json` reports `committed` and `commit_message`.
- **`palinode consolidate` no longer aborts at 30 s while the server keeps running the
  pass.** The CLI applied its 30 s default request budget to `/consolidate`, but
  the server gives the model 600 s per project group — so any pass that reached an LLM
  outlived the command that asked for it, which printed a bare `Aborted!` and exited 1
  while the API finished the run, held `.palinode/consolidation.lock`, and 409'd the next
  invocation. `/consolidate` now waits `PALINODE_CONSOLIDATE_TIMEOUT` seconds (default
  900); `/bootstrap-fact-ids` and `/archive` likewise get budgets that match the work they
  do. If the wait is exceeded, the CLI reports that the server is still running, names the
  run lock and where the result lands, and exits 1 — `--format json` emits
  `{"status": "timeout", "server_still_running": true, …}`.
- **`palinode_consolidate` (MCP) waits the same budget the CLI does, and reports a timeout
  instead of failing blank.** The tool posted `/consolidate` with a hardcoded
  300 s while the server gives the model 600 s per project group — the same failure the CLI
  had, one surface over: the request gave up, the API kept running the pass and holding
  `.palinode/consolidation.lock`, and the next call got a 409. The budget now comes from
  `PALINODE_CONSOLIDATE_TIMEOUT` (default 900), which moved to `palinode.core.defaults` so
  both surfaces read one value, and on timeout the tool returns the CLI's structured report
  — `{"status": "timeout", "server_still_running": true, …}` naming the lock, the log and
  the env var — rather than a bare "request timed out". `palinode_archive` moves 30 s →
  120 s to match the CLI. The tool description and `docs/MCP-SETUP.md` now say that a long
  pass can outlast the MCP *client's* own tool-call timeout, which Palinode cannot raise,
  and that the server finishes the pass regardless.
- **Consolidation never ran on a store fed by session-end — its status bullets
  carried no fact ids.** The session-end append to
  `projects/<project>-status.md` wrote plain `- [YYYY-MM-DD] …` lines, and the
  runner harvests only bullets with a `<!-- fact:id -->` marker, so a store written
  exclusively through the supported write paths could never satisfy the runner's
  precondition. Observed on a real store: 449 untagged bullets, 79 consecutive
  nightly runs, not one proposal. Session-end now mints the marker on the way in,
  using the same deterministic id `bootstrap-ids` would produce for that text, so a
  later backfill is a no-op and nothing is double-stamped.
- **A skipped consolidation target is counted, not reported as a successful pass.**
  "Target exists but has no tagged facts" was folded into
  `projects_compacted: 0` under `status: success`, indistinguishable from a quiet
  week. Both run summaries now carry `groups_skipped_untagged` and
  `skipped_untagged_projects` (and count them in `projects_skipped`), the skip is
  logged at WARNING naming the file and the fix instead of INFO, the cron entry
  point repeats it as a WARNING, and the group's daily notes are left in place
  rather than archived as though they had been consolidated.
- **A consolidation proposal that could not be read is now a failed project, not a quiet week.** Measured on a real store: with a 449-fact status document tagged, the LLM ran for 60 s, emitted per-fact `KEEP` operations, hit `consolidation.llm_max_tokens` mid-id and stopped with no closing `]`. The parser found no array, returned `[]`, and the run summary said `status: success, projects_failed: 0` — byte-identical to a week with nothing to compact. `LLM_FAILED` covered transport failure only. Three changes close it: `OllamaClient.chat_completions` now returns a `ChatCompletionText` (a `str` subclass, so every caller is unchanged) carrying `finish_reason` / `truncated`, read from the OpenAI-shape `choices[0].finish_reason` or Ollama's top-level `done_reason`; `op_parse.parse_result` distinguishes "the model proposed nothing" (`[]`, a legitimate no-op) from "there was nothing readable to parse" (no array, an array that never closed, or one that repaired to no operations); and `_consolidate_project` returns the `LLM_FAILED`-class result for both, with the reason logged at WARNING next to the project name. Such a project is counted in `projects_failed`, named in `failed_projects`, and its daily notes stay in `daily/` for the next run (the note-retention guarantee, on the new failure class).
- **`palinode prompt list|show|activate` and `GET /prompts` read the store's real prompts
  directory.** All three went through `GET /prompts`, which listed
  `$PALINODE_DIR/prompts` — a directory nothing in palinode writes. On a store provisioned by
  `palinode init` or refreshed by `palinode prompt sync`, the prompts are in
  `$PALINODE_DIR/specs/prompts`, so `prompt list` printed nothing while consolidation and
  `palinode doctor`'s `prompts_current` check were reading nine files, and `prompt activate`
  would have flipped `active:` on a copy no consolidation pass reads. The API now resolves the
  directory through `palinode.prompts.store_prompts_dir()`, the same helper the runner,
  `init`, `prompt sync` and the doctor check use. Path-guard behaviour is unchanged.
- **`prompt sync` no longer sees every store prompt as operator-edited.** The
  cross-reference auto-updater intended to skip prompts, but tested only the first path
  segment of a memory's path — and store prompts live at `specs/prompts/*.md`, so they
  fell through, had their frontmatter rewritten (`cross_refs:`, key ordering) and were
  committed as `palinode: auto-update cross_refs for specs/prompts/<name>.md`. Since
  `prompt sync` compares a whole-file sha256 against the hashes palinode has released,
  one watcher pass over a pristine prompt was enough to make it look edited, and
  `palinode prompt sync` would then refuse to refresh it without `--force` — leaving
  the `doctor prompts_current` warning with no working remedy. The skip now matches any
  directory segment, so `specs/prompts/` is excluded both as a scan source and as a
  cross-reference target, and the churn commits on prompt files stop. Stores already
  rewritten need one `palinode prompt sync --force` (back up local prompt edits first).

### Removed

### Security

## [0.19.0] — 2026-09-10

**Compatibility:** existing stores must refresh two prompt files. Consolidation reads its
prompts from the memory store's `specs/prompts` directory (`$PALINODE_DIR/specs/prompts/*.md`),
never from the installed package, so a store provisioned before this release keeps its old
copies and the new `PROPOSE_CONTRADICTS` op — a `contradicts` link between two memories with no
winner picked — stays unreachable there. Upgrading the package changes nothing until
`specs/prompts/compaction.md` and `specs/prompts/nightly-consolidation.md` are refreshed from
this release (`nightly-consolidation.md` goes to `version: 2`; back up local edits first).
`palinode doctor` now reports the gap instead of leaving it silent: the new `prompts_current`
check compares each packaged prompt's `version:` frontmatter against the store's copy and warns,
naming the file and both versions. The new `palinode prompt sync` command performs the refresh:
it replaces only the store copies whose content still matches a version palinode released, and
reports the ones you have edited rather than overwriting them. Second change: automatic consolidation now runs behind an **activity gate** by default
(`consolidation.auto_gate`: both 24 hours elapsed and 5 sessions since the last successful run,
with a 168-hour ceiling so a store that records no sessions still consolidates weekly). Nothing
stops consolidating, but a quiet week's nightly pass defers to the ceiling instead of running
every night; on-demand `palinode consolidate` bypasses the gate, and `auto_gate.enabled: false`
restores the previous wall-clock schedule.

### Added

- **Retirement is document-relative — age no longer retires identity documents
  (ADR-020).** A new frontmatter field `retirement_policy:` declares whether a
  document may be retired by *age* (`age-eligible`) or only by a stated supersession or
  retraction (`superseded-only`), and a single classifier
  (`palinode/consolidation/retirement.py`) infers the regime when the field is absent:
  `people/`, project profile documents (`projects/<slug>.md`, as distinct from their
  `-status.md` layer), `type: PersonMemory` / `category: person`,
  `update_policy: replace` and `core: true` are `superseded-only`; daily notes, insights,
  research, decisions, inbox items and status documents stay `age-eligible`, which is
  also the fallback, so nothing unclassified changes behaviour. Two age-based paths now
  consult it: the TTL sweep (`palinode archive-expired`, `POST /archive-expired`,
  `palinode_archive_expired`) skips a `superseded-only` document whose `expires_at` has
  lapsed — reported as `skipped_superseded_only` in the result and one log line per sweep
  with the count and a sample path, which also fixes a `core: true` memory being archived
  out of recall by the timestamp that was only ever meant to stop it *acting* — and the
  deterministic executor refuses an `ARCHIVE` op against one unless the op names a
  successor (`superseded_by`), counting it under the existing `protected_rejected` stat
  and logging the reason. `superseded_by` is the whole test: naming a successor states a
  supersession, its absence leaves age as the only argument. `SUPERSEDE`, `RETRACT`,
  on-demand `palinode archive` with an explicit reason, and `forget` are untouched — the
  rule is about age, not about retirement. New `tests/test_retirement_policy.py`;
  `docs/EXECUTOR-SPEC.md` gains a *Retirement Policy Guard* section.
- `palinode doctor` gains a `prompts_current` check. Consolidation prompts live in the
  memory store, not the package, so a release that changes one is inert on every store
  provisioned before it — and nothing told the operator. The check compares each packaged
  prompt's `version:` frontmatter against the store's copy of the same filename and **warns**,
  naming the file and both versions, when the store lags, differs, or is missing the file
  outright; it passes when they match, and declines with the path it looked at when the store has
  no `specs/prompts/` or the install has no packaged prompts to compare against. Tagged `fast`,
  so it reaches the MCP `palinode_doctor` tool and `GET /doctor?fast=true` as well as the CLI.
  Documented in `docs/DOCTOR.md`; the release's compatibility warning above is its companion.
- `palinode lint --propose` closes the lint→consolidation loop: the deterministic
  findings become consolidation operations carrying their rationale and the finding they came
  from — stale document → whole-document `ARCHIVE`, deep-check contradiction pair →
  `PROPOSE_CONTRADICTS` on both sides, withdrawn `backed_by` and orphans → advisory
  `PROPOSE_UPDATE`, relative dates left to the date-normalisation pass. Dry run by default;
  `--apply` runs the applicable ones through the existing deterministic writers with an actor
  of `lint`, so the history sibling (`[actor: lint]`) and the commit subject distinguish them
  from LLM-proposed operations. Also `POST /lint?propose=true` (with `apply=true`,
  `deep_contradictions=true`) and a `propose` argument on the `palinode_lint` MCP tool, which
  stays read-only — `apply` is CLI/API-only. Age-based `ARCHIVE` is never proposed against a
  document the ADR-020 classifier calls `superseded-only`, is withheld from `decisions/` as
  proposal-side conservatism (see *Changed*), and honours `consolidation.allowed_ops`. `lint` is promoted from the parity registration
  backlog into the registry with `propose` as its canonical parameter.
- Relative dates are normalised at write time and linted after it. `PROGRAM.md`
  has required absolute dates since v0.16.0 and nothing enforced it. Session-end now
  resolves day-precise relative phrases in the summary and the decision/blocker bullets
  against the session date — "yesterday" becomes "on 2026-09-09" — and refuses everything
  it cannot rewrite honestly: quoted text, blockquotes, fenced and inline code,
  possessives, vague phrases ("recently"), and intervals ("last week", "three weeks ago"),
  which name a span rather than a day. Off with `write.normalize_relative_dates: false`.
  `palinode lint`'s `relative_dates` check now reports the resolution beside the phrase —
  the absolute date derived from the memory's `created_at` or its dated filename, or
  `unresolvable` with the reason — on the text, JSON, API and MCP surfaces, and skips ISO
  dates, dated bullets, code and already-anchored phrases. A resolvable finding on a fact
  line becomes an `UPDATE` under `palinode lint --propose`, with the phrase and the anchor
  in its rationale; everything else is recorded as skipped with the reason.
- Activity-gated automatic consolidation. The cron entry point no longer
  consolidates on the calendar alone: a pass runs only when both **≥
  `consolidation.auto_gate.min_hours_elapsed`** (24) have passed **and**
  **≥ `min_sessions`** (5) session-end entries have been recorded since that pass last
  ran, with a `max_hours_elapsed` ceiling (168 h) that fires regardless so a
  watcher-only store still consolidates. Enabled by default; a deferral exits 0 and
  logs one line naming both thresholds, so the cron can be scheduled hourly. Weekly and
  nightly are gated independently from
  `<memory_dir>/.palinode/consolidation-state.json`; sessions are counted from the
  `## Session End —` entries in `daily/`. On-demand runs bypass the gate —
  `palinode consolidate --respect-gate`, `respect_gate` on `POST /consolidate` and
  `palinode_consolidate`, and `--ignore-gate` on the cron path opt in or out
  explicitly. Gate state is reported on `/status` under `consolidation_gate`.

### Changed

- **`palinode lint --propose` now reads the ADR-020 retirement classifier instead of its own
  copy of the rule.** The deterministic proposer and the executor's retirement
  guard shipped in the same release with two separately maintained lists of what an identity
  document is, and they already disagreed. The proposer now asks
  `retirement.is_superseded_only()` — the one classifier the guard and the TTL sweep read — so
  the two cannot drift, and keeps only a short, labelled list of its own: `decisions/`, which
  ADR-020 calls conservative rather than forbidden, is still not nominated, as a *proposal-side*
  preference and not an invariant. Two behaviour changes fall out: a stale
  `projects/<slug>-status.md` is now proposed for `ARCHIVE` (status documents are the one regime
  ADR-020 explicitly ages out; only `projects/<slug>.md`, the profile document, is protected),
  and a document declaring `retirement_policy: age-eligible` is proposable even under `people/`.
  Each skipped finding now names the layer that stopped it —
  `retirement_policy: superseded-only (<signal>)` versus `proposer: conservative class` — so a
  report says whether an exclusion is the executor's rule or the proposer's caution.
  `docs/EXECUTOR-SPEC.md` § *Proposers and the `lint` Actor* states the layering.

### Fixed

- The cross-surface parity registry can now say that a canonical param is *realized as its own
  capability* on a surface, instead of recording that arrangement as temporary drift.
  `Operation.surface_realizations` names the realizing capability, the parity test passes on
  those entries rather than xfailing, and `registered_capabilities` counts the capability as
  registered so it needs no `INVENTORY_BACKLOG` row. `depends`/`unblocked` — realized as
  `GET /depends/_unblocked` — was the only such case, and its three stale references to a
  private-tracker issue number are gone. A new guard asserts every declaration names a real
  canonical param *and* a capability live on that surface
  ([#204](https://github.com/phasespace-labs/palinode/pull/204), thanks
  [@chiruu12](https://github.com/chiruu12)).
- **`PROPOSE_CONTRADICTS` is reachable — the executor op no model could propose.**
  The op that records a `contradicts` link between two memories *without* picking a winner
  shipped in v0.9.0, was covered by tests, and was named in **no prompt**, so no model was
  ever told it exists and it had never run once. `specs/prompts/compaction.md` and
  `specs/prompts/nightly-consolidation.md` now name it with its contract (conflict with no
  clear winner → propose the link, never SUPERSEDE or ARCHIVE) and its JSON shape, and it is
  in the default `consolidation.allowed_ops` / `consolidation.nightly.allowed_ops` — the
  second gate, which silently dropped the proposal even once the prompt asked for it.
  `contradicts` takes `category/slug` memory refs, so the compaction prompt's
  `ACTIVE_DECISIONS` context now renders each decision's ref alongside its title: a conflict
  the model can see but cannot name is one it cannot record. Measured on a seeded store with
  two conflicting facts (`6340` vs `6341`) and a governing decision: **before**, both a local
  4B instruct model and a 32B instruct model picked a winner they had no basis to pick
  (`ARCHIVE`, `RETRACT`); **after**, both proposed exactly
  `{"op": "PROPOSE_CONTRADICTS", "id": "port-b", "contradicts": ["decisions/api-port"], …}`,
  which applies to a `contradicts:` frontmatter link with both facts still live and no
  history sibling. Reachable is not the same as chosen: on the dev rig, the production
  coder model given a governing decision plus a later conflicting observation still picked
  the decision as winner every time (the prompt's "the decision wins" rule dominates the
  no-winner rule); the executor path is proven on a real store, and the prompt tuning is
  tracked for a future release. No new surface — `lint` (`open_contradictions`), `trace`, and the search
  result marker already show the link. A pass whose only outcome was a contradiction link
  also committed `0u 0m 0s 0a` ("nothing happened"); the commit summary now carries the
  count. New `tests/test_prompt_op_vocabulary.py` asserts every executor op is named in at
  least one prompt (the generalizable guard for this whole class) and
  `tests/test_propose_contradicts_seam.py` drives the propose→dispose seam end to end on a
  real store. `specs/prompts/compaction.md` also gains the frontmatter block every other
  prompt carries and declares `version: 2` (v1 named the six reachable ops, v2 adds this
  one), so the `prompts_current` doctor check can report a store still running the old
  contract; the consolidation loader now strips prompt frontmatter before the text reaches
  the model, which it never did — the nightly prompt's YAML block was being sent as part of
  its instructions.
- Consolidation: a `MERGE` whose `new_text` equals the surviving fact's current
  text is now applied as a merge instead of aborting as a no-op — `ids[0]` is
  left byte-identical and every `ids[1:]` line is retired to `-history.md` with
  the standard merge record. Previously the duplicate stayed in the file, no
  history was written, and the status document's Consolidation Log still
  claimed a `[MERGE]`. That log line is now gated on the executor's outcome, so
  a dropped, unmatched, or nightly-rejected `MERGE` leaves no line.

- **The prompts are in the wheel, and `init` writes them into the store.** A
  `pip install palinode` shipped no consolidation prompts at all: `specs/prompts/*.md` sits at
  the root of the source tree, entered no distribution, and the runner read
  `<memory_dir>/specs/prompts/compaction.md` with a bare `open()`. So the advertised path —
  install, `palinode init`, save, `palinode consolidate` — ended in `FileNotFoundError`, and
  every store that worked had been cloned from a checkout. The prompts now ship as package data
  under `palinode/prompts/` (`tests/test_packaged_prompts_match_source.py` pins them
  byte-identical to `specs/prompts/`, which stays the source of truth), reachable through one
  accessor. `palinode init` provisions them into `$PALINODE_DIR/specs/prompts/` — never
  overwriting an existing file, not even under `--force`, since a tuned prompt is not
  scaffolding; `--no-prompts` opts out and `--dry-run` lists them. The runner prefers the
  store's copy, falls back to the packaged one with a single INFO line naming it, and raises
  when neither exists rather than returning the empty-operations result that a run summary
  cannot tell apart from a quiet week. Both read sites go through the frontmatter-stripping
  loader, so a packaged prompt's YAML block never reaches the model either. `prompts_current`
  now compares against the packaged copies inside the install, so it works on a wheel — where
  it previously reported "no packaged prompts to compare against", which is how this was found.
  New `palinode prompt sync` refreshes stale store copies: palinode ships the sha256 of every
  prompt revision it has released, so a store copy whose hash is in that list is provably
  untouched and safe to replace, and anything else is reported as `kept-edited` and left alone
  (`--force` to override, `--dry-run` to preview). The `wheel-smoke` CI job now installs the
  wheel, inits a store, saves a memory and runs a dry consolidation, so the whole path is
  covered where an editable install cannot see it.

### Removed

### Security


## [0.18.0] — 2026-09-09

**Compatibility:** keyword recall changes. The BM25 arm of hybrid search now OR-joins the
content words of a query (stopwords dropped; an identifier such as `CVE-2026-31889` stays an
exact phrase), where FTS5's implicit AND previously required every word of a question to
co-occur in one chunk. Natural-language queries reach the keyword arm for the first time, so
`palinode search`, `/search`, and `palinode_search` can return keyword hits they never did
before — and a query of several unrelated words now matches chunks carrying any of them,
ranked by how many. The FTS arm also gets its own relevance floor, `search.fts_threshold`
(default 0.4), **relative to the best keyword match** — the cosine `threshold` no longer
applies to keyword scores, so keyword hits that were silently discarded before fusion at the
default MCP/API thresholds now reach the results: an identifier query (`CVE-2026-31889`,
a ticket or PR number) can
return its chunk where it previously returned only vector neighbours. Fusion is unchanged.

### Added

- `bench/longmemeval_v2/` — a fifth extraction note kind, `form_schema`: one
  structured note per form the agent saw (fields with type / required / default, sections,
  buttons), rendered as a table so "which field is mandatory" is a lookup. The a11y digest
  now keeps the `required` / `checked=` / `disabled` / `readonly` markers it is read from.
  `reextract.py` runs a second extraction pass over a saved raw store — new notes, same
  embedded slices — so a prompt change costs hours of extraction, not a rebuild.

### Changed

- `docs/BENCHMARKS.md` → *LongMemEval-V2* gains *Extraction grain: a form-schema note kind*
 : the second extraction pass measured against the first on both domains.
  Negative result — enterprise static −6.8 (an off-target form schema makes the reader
  abstain on multi-form questions; 14 schemas per 100 trajectories), web inside the noise
  floor. Artifacts under `bench/results/longmemeval-v2-*-formschema-2026-09-06/`.
- `docs/BENCHMARKS.md` → *The BM25 arm, measured* carries the three-seed replicate of the
  keyword-arm fix: stock path 41.7 → 48.2 on LongMemEval-V2 web (ranges 40.8–42.5 vs
  47.5–49.6, disjoint), with the seed-to-seed spread stated as the noise floor. Four more
  rows under `bench/results/`.

### Fixed

- The embed preflight no longer drops the first embed of every process.
  `check_model_context` read Ollama's `/api/show` `parameters` field as a mapping, but
  current Ollama returns it as a newline-delimited `key value` string, and the fallback was
  evaluated eagerly — so the first embed in the API server and in the watcher raised
  `AttributeError`, the inline index of the first save after a restart was lost, and the
  watcher's first file was dropped for good (its retry is the same process). The field is
  now parsed, `bert.context_length` (bge-m3 is a BERT model) counts alongside
  `llama.context_length`, the runtime `num_ctx` wins over the architecture capability when
  both are present (a model that reports 8192 but runs at 4096 truncates at 4096, and the
  warning now says so), and a raise anywhere inside the preflight costs one warning line
  instead of the payload. Found by the release-gate smoke; the unit fixtures had modelled
  `parameters` as a dict.
- An embed input that Ollama's GPU path rejects with a NaN vector is retried once on the
  CPU path (`options.num_gpu: 0`, `keep_alive: 0`) before the chunk degrades to
  keyword-only. The cause is a flash-attention precision bug in llama.cpp on
  cacheless encoders such as `bge-m3` (upstream open); the same input embeds correctly on
  CPU. `keep_alive: 0` is deliberate — without it a long server-side keep_alive leaves the
  model CPU-resident for every later caller. `embeddings.primary.nan_cpu_retry: false`
  restores the previous behaviour; Ollama dialect only.
- Correct keyword hits were discarded before fusion at the default thresholds.
  `rank_hybrid` floored the FTS arm at the caller's *cosine* threshold (0.4 MCP / 0.5 API),
  but normalised BM25 is on a different scale that also moves with corpus size: on a 54-pair
  rig only 43 % of true keyword hits cleared 0.4, and every single-identifier hit
  (`CVE-…`, `SOW-…`, issue numbers) sat at 0.12–0.13. The FTS arm now has its own floor,
  `search.fts_threshold` (default 0.4), **relative to the best keyword match in the result
  set** — the true chunk is that match in 51/54 rig pairs and within 0.49× of it otherwise;
  distractors sit at a median 0.39×. Against a copy of a live 11.8k-chunk store at MCP
  defaults, an identifier query's chunk reached the top-10 for 16/20 identifiers (was 6/20;
  vector-only 1/20) and 10/20 as a question (was 7/20). `fts_threshold=0.0` disables the
  FTS floor; FTS-only rows (no vector) stay exempt as before. Documented in
  `palinode.config.yaml.example`. The defect was filed independently as
  [public #199](https://github.com/phasespace-labs/palinode/issues/199) by
  [@WilliamK112](https://github.com/WilliamK112), whose
  [#202](https://github.com/phasespace-labs/palinode/pull/202) carries the absolute-floor
  variant and its acceptance run.
- Hybrid search was effectively vector-only for natural-language queries: FTS5's
  implicit AND meant *"why does consolidation skip groups?"* required all five words in one
  chunk and the BM25 arm returned nothing — 0 of 30 sentence queries matched when the arm
  was first measured, and on LongMemEval-V2's exact-label questions the empty arm cost 5.8
  points against an OR-joined one. `store.fts_match_expression` now builds the MATCH
  expression: content words OR-joined, identifiers kept as phrases, BM25 ranking by terms
  matched. Verified on the same row: the stock path goes 42.5 → 47.5, within noise of the
  benchmark adapter's own OR arm (48.3); row in `docs/BENCHMARKS.md`. The score
  normalisation and per-arm threshold questions from the same issue stay open.
- `palinode.config.yaml.example` now keeps every documented scalar value aligned with
  its corresponding dataclass default, except for the explicitly documented schedule
  and database-path representations. New installs that copy the example therefore use
  the measured `api_threshold` of 0.5 and the current default result limit of 15
  ([#201](https://github.com/phasespace-labs/palinode/pull/201),
  thanks [@WilliamK112](https://github.com/WilliamK112)).

### Removed

### Security

## [0.17.0] — 2026-09-07

**Compatibility:** The OpenClaw plugin manifest (`plugin/openclaw.plugin.json`, plugin
0.2.0) now declares `recallProfile` and `midTurnMode` as closed enums and rejects unknown
keys, so a config with a misspelled profile or an unrecognised key **fails to load** with a
named error where it previously fell back to defaults silently. Check
`plugins.entries.<id>.config` against `plugin/INSTALL.md` before upgrading. The MCP full tool
surface grows from 29 to 32 (`palinode_restore`, `palinode_unretract`,
`palinode_forget_withdraw`); a client that pins the tool count needs the new number.

### Added

- `docs/CLI.md` — a command reference with one entry per `palinode` command: synopsis,
  purpose, options with defaults, an example, and which output pattern the command follows
  (TTY-aware `--format`, `--json` flag, or text only). The 18 commands no shipping doc named
  (`prime`, `entities`, `review`, `repair-status`, `retrieval-stats`, the embedding tools,
  `config`, `ingest`, `prompt`, and the operator-maintenance commands) are now documented, along
  with `restore`, `unretract`, `forget-withdraw`, and `trigger add --expires-at/--authority`.
  `tests/test_cli_reference_docs.py` keeps the page and the registered click commands in sync in
  both directions. `HOW-MEMORY-WORKS.md` now points at `palinode prime` and `palinode entities`
  from the sections that explain them, and `OPERATIONS.md` gains a `repair-status` recovery
  scenario. README: the tool-to-CLI naming sentence no longer implies `doctor_deep` and
  `session_init` are CLI commands; QUICKSTART: `init --obsidian` takes `--dir`, not a positional
  path.
- **`backed_by` propagation — retiring a source flags its dependents for review.**
  `backed_by` is now an extension edge with propagation semantics:
  when a memory that other memories cite as their source has a fact superseded,
  archived, retracted or merged away by the consolidation executor, or is
  archived/superseded or retracted on demand, every live dependent gains one
  `stale_backing` frontmatter entry naming the source ref, the retirement kind,
  the retired fact ids, the reason and a timestamp. Flag only — the dependent is
  never rewritten, archived or retracted; it stays in recall, visibly contested.
  Written by the deterministic path (never the LLM), one hop, idempotent per
  source, committed with provenance as its own commit, and cleared by re-saving
  the dependent (the save path rebuilds frontmatter from its inputs, so a re-save
  is the re-verification). Surfaces: `lint` reports `stale_backing` on every
  surface, the `/ui/quality` page gains a *Stale backing* queue (counted in the
  sidebar badge), the advisory review proposes a `PROPOSE_UPDATE` per flagged
  memory, `palinode_search` results carry `⚠ stale backing: <ref>`, and the
  executor stats gain `review_flagged`. `contradicts` stays an association
  edge and never propagates. New `palinode/consolidation/propagate.py`;
  contract in `docs/EXECUTOR-SPEC.md` § Dependency propagation.
- **Archival and retraction are reversible on every surface.** `palinode restore <file>`,
  `POST /restore`, the `palinode_restore` MCP tool and the plugin core's `restoreMemory()` are
  the inverse of every archive path (on-demand, forget request, TTL expiry, consolidation):
  `status` flips back to `active`, `superseded_by` is dropped, and the frontmatter is
  reconstructed from the archived file itself — `created_at` and every other field survive —
  with `restored_at` / `restored_from` provenance, a `-history.md` line, and one commit. Restore
  does not resurrect what it did not archive: retraction markers, `retracted_prefs`, and
  triggers are separate lifecycle state. `palinode unretract <file> <pref>` / `POST /unretract` /
  `palinode_unretract` / `unretractMentions()` is the inverse of a mention-level retraction —
  un-strikes exactly the pref's own `[RETRACTED … r:<id>]` spans and clears its `retracted_prefs`
  entry. `palinode forget-withdraw <request>` / `POST /forget-withdraw` /
  `palinode_forget_withdraw` / `withdrawForgetRequest()` takes a forget request back by composing
  the two over the request's targets and archiving the request record(s). All three are
  registered in `palinode/core/parity.py`. **Re-trigger safety:** a forget request now resolves
  only against memories that existed when it was first made — the boundary is the request
  memory's own `created_at` (preserved across re-saves) or the earliest live request record for
  the same pref, and a restored memory's `restored_at` counts as its creation — so a re-saved
  request (a SessionEnd floor-hook re-capture, a session summary landing on the same slug twice)
  can no longer archive a pref memory created after the original resolution. Same-pref request
  records are never targets. The save result reports `resolved_before` and `prior_requests`.
- `expires_at` + `authority` on the two state types that act. Triggers gain
  both as columns (migration is additive; existing rows read back `NULL` and never
  expire) and as `palinode_trigger create` / `trigger add --expires-at --authority` /
  `POST /triggers` parameters; `check_triggers` skips an expired trigger and logs it
  once per process, and the `archive-expired` sweep flips it to `enabled: 0`. A
  `core: true` memory past its frontmatter `expires_at` is withheld from
  `GET /list?core_only=true` and `/context/prime` — every injection surface — while
  staying listed, readable, and searchable. `authority` is free text, stored and shown,
  not enforced. `palinode lint` reports core memories with no `expires_at`. Gate lives
  in `palinode/core/expiry.py`.
- `embeddings.primary.dialect: ollama | openai` — the embed client can now speak
  the OpenAI-compatible `/v1/embeddings` shape, so llama.cpp (`llama-server --embedding`),
  vLLM, and LM Studio can serve as the embedding backend. Default `ollama` leaves existing
  deployments untouched; an unknown value fails config load. The `openai` path is one POST of
  `{model, input}` under the same EMBED-role circuit breaker, retry/backoff, and structured
  logging as the Ollama path; responses are validated whole and re-ordered by `index`; a
  server 400 or llama.cpp's "input is too large to process" 500 maps to the per-input
  `EmbeddingInputError` (chunk stays FTS-only, re-embedded next pass) rather than an outage;
  a `url` ending in `/v1` is not doubled; the Ollama-only `/api/show` preflight is skipped.
  Documented in the README and the example config; no bearer-token support (the chat role's
  OpenAI path has none to mirror either).

### Changed

- `docs/BENCHMARKS.md` → *LongMemEval-V2* gains *The BM25 arm, measured*: the store's stock
  implicit-AND FTS path against the adapter's OR-joined arm on the same web store — 42.5 vs
  48.3, 27 lost / 13 won, single seed. The BM25 arm carries recall on exact-label questions;
  the earlier LongMemEval-S conclusion that the vector arm covers it does not transfer.
  Artifacts under `bench/results/longmemeval-v2-*-ftsand-2026-09-05/`.
- `palinode/cli/_api.py`'s 35 API-adapter methods now carry return annotations matching each
  endpoint handler's own type — 24 `dict[str, Any]`, 7 `list[dict[str, Any]]`, 3 `dict[str, str]`,
  and a `list[…] | dict[…]` union on `get_entities` — instead of no annotation at all
  ([#194](https://github.com/phasespace-labs/palinode/pull/194), thanks [@Saket7002](https://github.com/Saket7002)).
- `bench/abstention.py` now separates the two search arms: each observation records the ordered
  result keys and how many results reached the merged set through BM25 alone, `compare_arms`
  distinguishes a reorder from a membership change at each floor, and the Markdown report gains
  a *BM25 arm contribution* section with the normalized BM25 candidate scores per seed. The
  counted metrics were blind to ordering, so the vector and hybrid rows were identical wherever
  BM25 changed rank but not membership
  ([#197](https://github.com/phasespace-labs/palinode/pull/197), thanks [@chiruu12](https://github.com/chiruu12)).

### Fixed

- `restore` re-checks the restored memory's own `backed_by` sources. `backed_by`
  propagation skips archived dependents, so a source superseded, archived or removed *while*
  a dependent was archived left no `stale_backing` flag on it, and `restore` brought the
  dependent back into recall citing withdrawn support with no flag, no lint finding and no
  quality-queue entry. Restore now runs the same one-hop check against the sources' current
  state and appends a `stale_backing` entry with `op: restore-check` (the `reason` names the
  observed state: archived, superseded by X, or missing) for each source no longer active —
  idempotent per source ref, in the restore's own commit, named in the history line, reported
  as `stale_backing` in the result and on the CLI / MCP text output.
- OpenClaw plugin: `plugin/openclaw.plugin.json` is now generated from the TypeBox config
  schema in `plugin/index.ts` (`npm run manifest`; `plugin/test/manifest.test.ts` fails on
  drift), so the manifest the host validates config against accepts the documented
  `recallProfile`, `recallProfileConfig`, and `midTurnMode` keys it used to reject with
  `invalid config`. Plugin version 0.2.0. The four Node test suites (`plugin/`,
  `plugins/pi`, `plugins/core`, `plugins/cline`) moved out of `ci.yml` into
  `.github/workflows/plugin-tests.yml`, a workflow that ships verbatim to the public repo,
  where they previously did not run at all.
- Hybrid search now returns chunks that have no vector — the FTS-only rows written by the
  embed-rejection path (and by a deferred embed) — at the default threshold.
  `search_hybrid` marks each BM25 candidate with `has_vector` and `rank_hybrid` exempts
  vectorless candidates from the per-arm floor: the vector arm can never carry them and
  normalized BM25 (`raw / 25.0`) rarely clears it, so the `EmbeddingInputError` recovery
  text ("the chunk stays keyword-searchable") was not delivered. Chunks that have a vector
  are floored exactly as before (the measured behavior is unchanged for them), and the exemption
  retires on its own once a REEMBED pass backfills the vector.
- Consolidation `MERGE` now writes every source fact it retires to the `-history.md`
  sibling before mutating the file — the pre-merge text of `ids[0]` and each removed
  `ids[1:]` line, verbatim, as `Merged into merged-<id> (date): <text> (reason: …)`
  tagged with the source's own fact id. It was the one op of five that
  dropped its working: SUPERSEDE, ARCHIVE and RETRACT already wrote history, so the
  originals behind a merged conclusion survived only in `git log`, which recall
  cannot address. The merged line itself is unchanged; a rejected or unmatched MERGE
  still writes nothing. `docs/EXECUTOR-SPEC.md` records the contract.
- `check_triggers` no longer raises `TypeError` on a trigger that has fired once and is
  checked again without `cooldown_bypass`. The cooldown branch parsed
  `last_fired` with `fromisoformat(value[:19])`, which stripped the `Z` suffix that
  `update_trigger_fired` writes, then subtracted the resulting naive datetime from the
  aware `_utc_now()` — so every trigger's second check crashed instead of applying its
  cooldown. It now uses the same parse as `expires_at` (`palinode.core.expiry`): `Z` or
  offset as written, a legacy naive string as UTC.
- `bench/longmemeval_v2/adapter.py` — the `fts_mode: "and"` branch called the store without
  the slice category filter, so on an extracted store the notes displaced the slices (10.8
  notes + 2.8 slices per question instead of 6 + 10.9). Both stock-path calls now filter
  like the OR arm; the first `and` measurement was discarded for this.
- Ten CLI error paths now raise `click.Abort` instead of constructing and
  discarding it, so failures exit non-zero; an AST guard prevents bare calls
  from returning ([public #185](https://github.com/phasespace-labs/palinode/pull/185),
  thanks [@costelEN](https://github.com/costelEN)).
- `describe_match` now rounds match percentages half-up, matching the jq hook, its `cli/init.py`
  copy and both TypeScript renderers. Python's `round()` was the only surface using banker's
  rounding, so a cosine landing exactly on a half rendered one point lower there than everywhere else
  ([#193](https://github.com/phasespace-labs/palinode/pull/193), thanks [@alorentiar](https://github.com/alorentiar)).
- `POST /prompts/{name}/activate` now fails closed: if deactivating any sibling prompt fails, the
  target is not activated and the endpoint returns 409 naming the file that blocked it, where it
  previously activated the target anyway and returned 200 with two prompts left active. Rewrites
  that already reached disk are still committed on the way out, and the sibling walk is sorted so
  a part-way failure leaves the same state on every platform
  ([#195](https://github.com/phasespace-labs/palinode/pull/195), thanks [@chiruu12](https://github.com/chiruu12)).
- CLI text: the scaffolded Obsidian `_README.md` now shows the accepted re-run form
  (`palinode init --obsidian --dir <vault-path>` — `init` takes no positional argument), and
  `palinode reindex --help` reads as a sentence instead of "Explicitly trigger absolute
  database rescans sequences."

### Removed

### Security

## [0.16.0] — 2026-09-05

### Added

- `docs/PERFORMANCE.md` — published operating numbers on named boxes: search
  latency p50/p95, index throughput, RAM and disk at 1k / 10k / 50k indexed chunks,
  measured on an ordinary 4-vCPU / 4 GB Ubuntu container against a real GPU-resident
  `bge-m3`. Keyword search stays under 10 ms across a 50× corpus increase and resident
  memory is flat at 56–65 MiB, but the headline is that **vector-search latency is
  dominated by the embedding round trip, not by the store**: 153 ms at 1k chunks and
  149 ms at 10k, of which 125 ms is the query embedding itself. A second sweep with
  embedding removed isolates sqlite-vec's brute-force scan at ~1.23 ms per 1,000 chunks,
  reaching 200 ms at an extrapolated ~160k chunks — the real ceiling, and one most
  self-hosters will not reach before their embedder becomes the constraint. Ingest is
  embedder-bound at 7–8 chunks/s serial against a ~125 ms round trip; recall quality is
  a different axis, measured in `docs/BENCHMARKS.md`.
- `bench/perf.py` — the scale sweep behind that page, reusing the existing
  `bench/corpus.py` generator and `bench/harness.py` pipeline. `--synthetic-vectors`
  swaps the embedder for deterministic hash vectors so latency and throughput stay real
  while the embedding bill goes to zero; the mode is stamped in the results JSON, never
  reports a quality metric, and the rig aborts if a scale point indexes zero vectors so
  vector-search latency can never be published for a store holding none.
- `tier: abstract | overview | full` on `read` and `search`, across CLI (`--tier`), MCP,
  REST and the plugin.
  `abstract` returns the `summary:` frontmatter — falling back to `canonical_question:`,
  then the first paragraph — capped at ~300 characters, so an agent can judge relevance
  without pulling a record; `overview` returns the frontmatter block plus the head of the
  body under a 4,000-character cap; `full` is unchanged content. Both caps are
  configurable (`read.abstract_max_chars`, `read.overview_max_chars`). Views are computed
  deterministically at read time — no LLM, and no second content store, so the markdown
  file stays the single source of truth. Omitting `tier` preserves the previous response
  shape on every surface.
- Save receipts now report a closed `save_outcome` (`created`, `resaved`,
  `disambiguated`, or `replaced`) plus the original slug when disambiguation
  occurs. The raw API/JSON response, human CLI, and MCP confirmation all expose
  the outcome so callers can distinguish new files from rewrites and explicit
  replacements
  ([#187](https://github.com/phasespace-labs/palinode/pull/187), thanks [@WilliamK112](https://github.com/WilliamK112)).
- `docs/UI.md` documents the local provenance inspector, and the quickstart links it
  ([#188](https://github.com/phasespace-labs/palinode/pull/188), thanks [@WilliamK112](https://github.com/WilliamK112)).
- `docs/BENCHMARKS.md` row E: the production write path measured on a 100-question stratified
  subset — session-end extraction alone beats raw-transcript reading (E0 0.810 vs 0.750);
  consolidation's ARCHIVE op costs that gain back (E1 0.750) and filtering it via the
  production `allowed_ops` config recovers and exceeds it (E1noarch 0.820); a fully local
  pipeline (extraction + recall + reader on one RTX 5090) reaches 0.860 with a ledger-style
  extraction prompt whose gain is reader-dependent (+12 local, −4 under Gemini). All at
  ~2.7–3.8k reader tokens/answer vs ~22k raw.
- `bench/longmemeval/pipeline.py` + `run.py --pipeline session-end|session-end+consolidate`
  (`--keep-raw`): the production write path as a benchmark row — an extraction model produces
  the session-end payload per haystack session, written through the real `session_end`
  function into dated daily notes + a fact-tagged `projects/user.md` profile, then the real
  `run_consolidation` applies the returned consolidation operations. Reports extraction
  calls/tokens per question, a consolidation-ops histogram,
  `answer_in_context`, and evidence recall traced through session-end's `Session ID` line.
- `bench/longmemeval_v2/` — Palinode as a `memory_modules` backend for the
  LongMemEval-V2 harness (web-agent trajectory memory): trajectory → markdown
  state-slice pool, save-only LLM-free ingest through the canonical indexer,
  hybrid recall with an OR-joined BM25 arm (`--palinode-fts-mode and` runs the
  store's stock implicit-AND path for comparison), optional insert-time note
  extraction (`specs/prompts/trajectory-extraction.md`), saved-store reuse across
  runs, and a runner that supersets upstream `run_eval.py`. Stage 1 of the V2 program.

### Changed

- **PROGRAM.md now requires absolute dates and complete enumeration of options** in
  extracted memories. Both are losses no later reader can repair: "last Tuesday"
  cannot be resolved months on, and a decision recorded as "picked the second approach"
  cannot recover the options that were dropped. Measured on the row-E benchmark as the
  extraction losses no amount of retrieval quality could fix. The `/wrap` bodies that
  `palinode init` installs carry the same two requirements. Deliberately *not* adopted:
  the exhaustive event-ledger note shape, whose benefit proved reader-dependent.
- **The LongMemEval extraction prompt default stays `v1`, now with the reasoning
  recorded**. The ledger prompt `v2` is +12 points for a small local reader and
  −4 for the Gemini-family reader the published rows use, at 40% more prompt tokens, so
  it stays a documented per-reader choice via `LME_EXTRACT_PROMPT_VERSION` rather than
  becoming the default. Selecting automatically per reader was rejected: it would make
  two runs incomparable without reading their meta.
- PROGRAM.md: "keep the source, not the takeaway" — extraction guidance and the ResearchRef template now ask for the basis a conclusion rests on, since a bare conclusion cannot be corrected later (Kwon, arXiv:2606.25449).
- PROGRAM.md: state the trajectory principle — correctness is a property of the memory's state trajectory, not of individual records — so transitions preserve supersession, evidence relationships, and useful signal (Orogat & Mansour, arXiv:2605.26252).
- File reconciliation now sends every section awaiting an embedding in one ordered
  Ollama `/api/embed` batch, validates the complete response before writing, and
  preserves per-input FTS-only degradation and whole-file outage rollback
  ([#186](https://github.com/phasespace-labs/palinode/pull/186), thanks [@WilliamK112](https://github.com/WilliamK112)).
- `docs/BENCHMARKS.md` gains *LongMemEval-V2 (small tier)*: 13 rows under identical
  reader, judge and 40k context budget — upstream's own slice-RAG baseline rerun,
  Palinode's LLM-free store, and the write path (extracted notes + slices). The
  LLM-free store matches the purpose-built baseline; the write path adds +6 overall
  and +12 on web, and is level on enterprise. Per-type tables, the losses, the noise
  floor, and the per-question artifacts under `bench/results/longmemeval-v2-*/`.
  No leaderboard submission (stage-1 gate not met).

### Fixed

- A failed auto-trigger registration during the layer-split sweep is now logged as a warning instead of printed to the API server's stdout, so it carries a level, reaches the JSONL operations log, and passes through `SecretRedactingFilter` like every other diagnostic in the package ([#176](https://github.com/phasespace-labs/palinode/pull/176), thanks [@chiruu12](https://github.com/chiruu12)).
- `GET /prompts` now logs a warning naming any prompt file it cannot read, while continuing to
  return the prompts it could, so a partial listing is diagnosable instead of silent
  ([#181](https://github.com/phasespace-labs/palinode/pull/181), thanks [@kudala-bharani](https://github.com/kudala-bharani)).
- `lint`'s two staleness checks no longer wrap the whole date-parse-and-compare block in
  `except Exception: pass`. Only the `datetime.fromisoformat` call is guarded, against
  `ValueError`; a non-date frontmatter value is handled explicitly; and any other error in the
  block propagates instead of silently dropping the file from the staleness report
  ([#182](https://github.com/phasespace-labs/palinode/pull/182), thanks [@Rehan30g](https://github.com/Rehan30g)).
- `git_tools.history()` now reports diff stats and, under `detail="full"`, diffs for commits
  older than a rename, and for the repository's root commit. Both were computed by a
  per-commit `git diff --stat` / `git show`. For commits older than a rename those passed the
  file's current path without `--follow`, so git was asked about a path that did not exist yet
  and returned a misleading figure or nothing; the root commit was blank for a separate
  reason, that `{sha}^..{sha}` has no parent to resolve. A single
  `git log --follow --shortstat` walk now produces both, dropping the subprocess count for a
  20-commit history from 21 (41 under `detail="full"`) to 1. The `diff` string under
  `detail="full"` now starts at `diff --git` rather than at the `git show` commit header
  ([#183](https://github.com/phasespace-labs/palinode/pull/183), thanks [@chiruu12](https://github.com/chiruu12)).
- The Pi/Cline shared plugin core and the OpenClaw plugin no longer present a fused rank as
  similarity: vector hits show raw cosine as a match percentage, BM25-only hits show
  `keyword match, rank N.NN`, and legacy responses without `raw_score` show `rank N.NN`.
  This completes the five renderer surfaces across six files
  ([#178](https://github.com/phasespace-labs/palinode/pull/178), thanks [@WilliamK112](https://github.com/WilliamK112)).

### Removed

### Security

## [0.15.0] — 2026-09-01

**Compatibility:** every memory written by this release carries a new
`auditable_memory: "0.1"` frontmatter field — the Auditable Memory Records
conformance declaration. Readers that ignore unknown frontmatter are unaffected,
and files written by earlier releases are not rewritten. Separately, `confidence`
outside `[0.0, 1.0]` is now rejected with a validation error on every surface,
including a value supplied through `metadata`, where earlier releases wrote it
verbatim; a caller that relied on an out-of-range value landing in frontmatter
must send a value in range.

### Added

- Every memory the save path writes now carries `auditable_memory: "0.1"` — the
  [Auditable Memory Records 0.1](https://github.com/phasespace-labs/auditable-memory-records)
  conformance declaration the specification requires (§4.1), on all four surfaces
  (MCP, REST, CLI, plugins) since they share one writer. A caller-supplied value the
  implementation does not recognise is rejected rather than guessed at. `confidence`
  is now validated to `[0.0, 1.0]` whether it arrives as a parameter or through
  `metadata` (an out-of-range value was previously written verbatim). The
  specification's conformance suite is vendored under `tests/amr_conformance/` and
  runs in CI against the implementation: normalization, Level 1 (Marked), Level 2
  (Linked), and Level 3 (Cited) all pass — the honest claim is Level 3, with the
  spec's own caveat that the suite demonstrates conformance on its vectors, not
  across a private corpus.
- `docs/BENCHMARKS.md`: LongMemEval_S results with methodology and losses — evidence recall@10
  0.981 from LLM-free save + hybrid recall; accuracy 0.482 / 0.812 / 0.882 / 0.758 with a local
  30B, Gemini 3 Flash, GPT-5.5, and GPT-4o reader under upstream's gpt-4o judge; comparison
  against published Zep / Supermemory rows; judge-agreement, reader-prompt sensitivity, and cost
  figures.
- `bench/longmemeval/`: LongMemEval (Wu et al., ICLR 2025) adapter — one fresh store per
  question, haystack sessions as dated daily notes through the canonical indexer, hybrid or
  keyword recall, pluggable OpenAI-compatible answerer and judge on separate endpoints, upstream
  judge prompts verbatim, evidence-recall@k, upstream-compatible `hypotheses.jsonl`.
- Standalone `bench.abstention` evaluation for search abstention: a real
  SQLite-vec + FTS5 threshold sweep across multiple seeded corpora, with
  no-answer false-positive rates, answer-present controls, and both fused and
  raw top scores. The evolving protocol remains separate from the stable
  benchmark runner and does not change production search defaults.

### Changed

- README and `docs/HOW-MEMORY-WORKS.md` now describe hybrid retrieval accurately: the vector
  arm carries full-sentence questions (FTS5's implicit AND requires every query token to
  co-occur), BM25 carries exact terms and identifiers, and the combined system's measured
  0.981 evidence recall@10 backs the retrieval claim. Re-weighting the BM25 arm is deferred as
  unwarranted at that recall.
- README and ROADMAP now point at `docs/BENCHMARKS.md`; the ROADMAP's "external benchmark
  evidence" item is updated from "current priority" to first results plus what's next.

### Fixed

- The Claude Code recall hook and the copy `palinode init` embeds no longer present a fused rank as a similarity: a BM25-only hit now reports `keyword match, rank N.NN` and a pre-0.12 response reports `rank N.NN`, matching `describe_match`. A cross-language test pins the hook's output to the Python implementation ([#174](https://github.com/phasespace-labs/palinode/pull/174), thanks [@chiruu12](https://github.com/chiruu12)).
- A per-input embedding failure (Ollama bge-m3 returning HTTP 500 `unsupported value: NaN` for
  specific strings) is no longer treated as a backend outage. It is now a typed
  `EmbeddingInputError`: no retries, no circuit-breaker hit, no keyword-only-mode notice.
  Indexing writes just the affected section FTS-only and commits the rest of the file —
  previously the whole file was aborted and the note silently vanished from recall entirely,
  not even keyword-searchable. `/search` degrades such a query to the BM25 arm with hits marked
  `mode: keyword-fallback` instead of failing, and embed-dependent endpoints without a fallback
  return a typed 422 instead of a misleading 503.
- FTS5 syntax characters (`?`, `:`, `(`, `)`, `*`, `^`, `.`, …) in a search query no longer
  raise from the keyword arm: `sanitize_fts_query` now strips all non-word punctuation, so a
  question-shaped query like `What breed is the user's dog?` keeps its BM25 arm instead of
  erroring — previously hybrid search misread the error as index corruption, ran a full FTS
  rebuild per query, and silently returned vector-only results. Dropping the BM25 arm now logs a
  warning, and the empty-query fallback is a valid empty phrase instead of the erroring `*`.
- MCP and CLI search output now presents raw cosine similarity as the match
  percentage and labels keyword-only or legacy fused values as rank instead of
  presenting RRF rank as confidence
  ([#171](https://github.com/phasespace-labs/palinode/pull/171), thanks
  [@chiruu12](https://github.com/chiruu12)).
- `palinode stop` now exits non-zero when `systemctl` is unavailable or any
  selected service fails to stop, while still attempting the remaining services.
- Corrected three public docs that pointed at things which do not exist. `ROADMAP.md` announced
  "Current version: 0.10.x" four minor releases after the fact; `docs/OBSIDIAN.md` offered
  `palinode log` and `docs/LAUNCH-CHECKLIST.md` offered `palinode deploy-systemd`, neither of
  which is a registered command — they are `palinode history <file>` and
  `deploy/systemd/install.sh`.
- The MCP HTTP bind-gate refusal now names the knob that actually set the bind. It previously
  always blamed `PALINODE_MCP_HTTP_HOST`, so an operator who bound with `--host 0.0.0.0` was told
  to change an environment variable they had never set; the refusal and the token-less startup
  warning now say `--host 127.0.0.1`, `export PALINODE_MCP_HTTP_HOST=...`, or the deprecated
  `PALINODE_MCP_SSE_HOST` alias, matching the documented flag > env > default precedence.
- Executor test fixtures and assertions now read and write Palinode-generated files explicitly as
  UTF-8, with a ratcheting guard that prevents swept test areas from reintroducing locale-default
  text I/O ([#149](https://github.com/phasespace-labs/palinode/pull/149),
  thanks [@chiruu12](https://github.com/chiruu12)).
- Memory-file moves no longer fail on native Windows when directory fsync is
  unavailable; they now use the same guarded durability fallback as atomic
  writes.
- CLI commands that printed a red error and then returned now exit non-zero
  (`raise SystemExit(1)`), so automation can detect failure. Left alone: the
  yellow "reindex already running" (HTTP 409) path, which is informational.
- MCP Registry release metadata now stays aligned with the package version and
  links to the current release notes.
- Archive-history test fixtures and assertions now read and write Palinode-generated files
  explicitly as UTF-8, including the `_git` helper's `subprocess.run`, with all three files joining
  the ratcheting guard ([#167](https://github.com/phasespace-labs/palinode/pull/167), thanks
  [@chiruu12](https://github.com/chiruu12)).

### Removed

### Security

## [0.14.0] — 2026-08-25

**Compatibility:** this release removes three deprecated aliases. The `timeline`
surface — MCP `palinode_timeline`, CLI `palinode timeline`, and API
`GET /timeline/{file_path}` — is gone; use `history` with `detail=full`
(`palinode history --detail full`, `GET /history/{file_path}?detail=full`).
`palinode rollback --execute` is gone; pass `--no-dry-run` to apply a rollback.
The MCP `file` argument alias on `palinode_blame` and `palinode_rollback` is
gone; pass `file_path`, which is now required by the tool schema. Callers still
using any of these get an unknown-tool, unknown-option, or missing-argument
error rather than a deprecation warning. The one-off Mem0/Qdrant importer is
also gone — `palinode migrate-mem0` and `POST /migrate/mem0` no longer exist;
if you still need to import a Mem0 corpus, run it from the v0.13.0 tag.
The MCP HTTP transport (`palinode-mcp-http`) now binds `127.0.0.1` by default
(was `0.0.0.0`) and refuses to start on a non-loopback bind without
`PALINODE_API_TOKEN` unless `PALINODE_API_ALLOW_UNAUTH=1` — a remote-client
deployment that relied on the old default must set `PALINODE_MCP_HTTP_HOST`
(or `--host`) and a token.

### Added

- Cline plugin (`plugins/cline/`), the third supported harness: an `AgentPlugin` whose
  `beforeModel` hook primes the session with core memories and injects per-turn
  recall (prospective triggers + strict-threshold search) as a message right
  after the prompt — never the system prompt, and replayed byte-identical on
  every later request so the provider's cached prefix survives — and whose
  `afterRun` hook posts a progressive capture floor to `/session-end`. Fail-open
  throughout (Palinode down ⇒ no recall this turn, never a blocked turn), with a
  whole-hook deadline inside Cline's 3 s sandbox limit. Config: `PALINODE_API_URL`,
  `PALINODE_API_TOKEN` (sent as `Authorization: Bearer`), the shared
  `PALINODE_HOOK_*` knobs, and `recallProfile`. Docs: `plugins/cline/README.md`,
  `docs/HARNESSES.md`.
- Shared TypeScript plugin core (`plugins/core/`): the fail-open REST client,
  env/profile config resolution, recall→injection formatting, session-start
  digest and capture-floor payload that the Pi and Cline plugins both consume,
  compiled into each plugin's `dist/`. Adds `PALINODE_HOOK_RECALL_PROFILE`
  (`coding` default, `monitoring`, `investigation`, `writing`, `conversation`,
  `minimal`, `off`) to the Pi extension as well.
- `palinode doctor` gains `git_commit_ready` (fast, read-only): warns when
  `git.auto_commit` is on but `memory_dir` is not a git repository or no
  committer identity resolves there (`git var GIT_COMMITTER_IDENT`).
- **Release preparation now verifies declared compatibility warnings.** The
  v0.10.0 runbook asserted the mixed-version `quote_hash` warning was in the
  changelog section; the pinned section did not have it, and only a late human
  read of the payload caught it. A breaking change now declares the warning its
  release must carry, and the cut is refused unless the
  pinned `## [x.y.z]` section carries a `**Compatibility:**` paragraph
  containing every declared phrase. A bullet under `### Removed` mentioning the
  break does not count — that is exactly what v0.10.0 had instead of a warning.
  The `[0.10.0]` section below now carries the paragraph that shipped publicly.

### Changed

- **Whole-tree frontmatter readers no longer re-parse every memory on every
  call.** The cross-refs registry the watcher rebuilds after each index
  now caches per file on `(mtime_ns, size)` and re-reads only what changed, so a
  reindex of N files costs N parses instead of N²; its per-candidate match
  patterns are compiled once instead of on every scan. `/list`, the session-init
  digest, `/generate-summaries`, `/health/auto-summary` and the search
  visibility gate share one bounded frontmatter cache keyed on the frontmatter
  block text (`parser.parse_frontmatter`) — a body-only edit is a hit, a
  frontmatter edit is a miss, no mtime granularity to trust. Results and
  ordering are byte-identical to before; the files stay the source of truth.
  On a 1k-file corpus: cross-refs pass 376 → 17 ms/file, `/list` 221 → 115 ms,
  session digest scan 140 → 46 ms.
- **SQLite store runs in WAL mode with an explicit busy timeout and two new
  indexes.** `init_db()` sets `PRAGMA journal_mode=WAL` (persistent —
  existing databases migrate on the next start) so a long vector read no longer
  blocks the watcher's write and vice-versa; `get_db()` opens with a 10s busy
  timeout and `synchronous=NORMAL`. `CREATE INDEX IF NOT EXISTS` adds
  `chunks(file_path)` (reconcile / delete / recall-stat path) and
  `chunks(created_at)` (`list_recent` behind every empty-query search).
  WAL leaves `.db-wal` / `.db-shm` sidecars next to the database while a
  connection is open; both were already gitignored. A Python built without
  loadable-extension support now fails with a `RuntimeError` naming the fix
  instead of an `AttributeError` deep in the first query.
- Rewrote the generated watcher docstrings in plain language while preserving
  the existing behavior and human-written lifecycle documentation ([#139](https://github.com/phasespace-labs/palinode/pull/139),
  thanks [@mercael91](https://github.com/mercael91)).
- Rewrote the generated ingestion-pipeline docstrings and inline comments in
  plain language ([#140](https://github.com/phasespace-labs/palinode/pull/140),
  thanks [@JodVarun](https://github.com/JodVarun)).
- **Deploy assets and docs now name `palinode-mcp-http`, not the deprecated
  `palinode-mcp-sse` alias.** The systemd and NixOS MCP units,
  `server.json` (MCP Registry manifest), README, SECURITY, MCP-SETUP,
  MCP-INSTALL-RECIPES, and INSTALL-CLAUDE-CODE all pointed new installs at the
  alias, and the env-var tables documented only `PALINODE_MCP_SSE_HOST/PORT` —
  so the deprecation could never be executed. All of them now use
  `palinode-mcp-http` and `PALINODE_MCP_HTTP_HOST/PORT`. The alias and the
  `_SSE_` env vars still work but log a deprecation warning at startup
  (canonical names win when both are set); the one-place migration note lives
  in `docs/MCP-SETUP.md`. Removal is a follow-up release. The systemd/nix units
  also stopped passing `--port`, which `main_http()` never parsed — the port now
  reaches the server via `PALINODE_MCP_HTTP_PORT`, so `MCP_PORT` /
  `services.palinode-mcp.port` take effect for non-default values. New
  `tests/test_mcp_sse_alias_deprecation.py` guards the shipping tree against
  reintroducing the alias.

### Fixed

- `palinode-mcp-http` (and the deprecated `palinode-mcp-sse` alias) now honour
  `--host` / `--port` instead of silently ignoring every command-line argument.
  Precedence is flag > `PALINODE_MCP_HTTP_HOST` / `_PORT` env var >
  default, so a unit that passes `--port 6350` binds 6350 rather than 6341;
  unknown flags or positionals exit non-zero with a usage message. The shipped
  systemd/Nix units already pass the port via env and are unaffected.
- **Derived-slug collisions preserve every memory ([#132](https://github.com/phasespace-labs/palinode/pull/132)).** Saves whose
  opening lines derive the same slug now choose a free suffix, while repeated
  identical saves reuse their existing path and explicit slugs retain update
  semantics.

- Every text-mode file read/write in `palinode/` now names `encoding="utf-8"`
  ([#93](https://github.com/phasespace-labs/palinode/issues/93)). Memory files
  are written as UTF-8, but ~50 read sites (indexer, store freshness/associative
  recall, consolidation executor/runner/layer-split, enrichment, `palinode init`
  scaffolding, config load, ingest) used the locale default — cp1252 on native
  Windows — so the first em dash or emoji raised `UnicodeDecodeError`. Git and
  other subprocess output is decoded as UTF-8 with `errors="replace"` so a
  stray byte in a commit message or log line degrades to U+FFFD instead of
  crashing the tool. An AST guard test now fails the build on any new
  encoding-less text I/O in `palinode/`, and a round-trip test proves a
  non-ASCII memory survives under an ASCII locale.
- `git_committed` is now truthful. `commit_memory_files` returned True
  whenever `git add`/`git commit` merely spawned, so a memory dir that was never
  `git init`-ed reported `git_committed=true` on every save while
  `fatal: not a git repository` was swallowed; the same swallow hid a missing
  git identity and `index.lock` contention. The choke point now checks exit
  codes (a genuine "nothing to commit" is still success), `/save` returns
  `git_committed: false` plus a new `git_error` reason, the save log line and
  the MCP `palinode_save` warning carry that reason, and
  `git_tools.try_commit_memory_files` exposes the outcome to callers.
- **Watcher debounce coalesces a write burst instead of dropping its tail.**
  An event inside `debounce_seconds` of the last one for the same path used to be
  ignored outright, so `save` → `cross_refs` rewrite (well inside 1 s) left the
  pre-rewrite body in the index until the file was touched again; the same for any
  editor that writes twice (atomic-save-then-chmod, Obsidian, `git checkout`). Each
  path now arms a trailing-edge `threading.Timer` that re-reads the file when it
  fires and is cancelled-and-re-armed by a new event, so the *final* content is what
  gets indexed, and one burst costs one embed pass. The unbounded `last_processed`
  dict is gone — the per-path timer table is evicted on fire, and `shutdown()`
  cancels any still armed. Passes on `/reindex` are unaffected (they call the
  synchronous primitive directly).
- **MCP tool failures now set `is_error` on the `CallToolResult`**, derived from the
  same `DISPATCH_ERROR_PREFIXES` classification the audit log already used, so hosts
  can tell "the tool failed" from "this is the answer". Required arguments are
  validated against each tool's own `inputSchema` before dispatch — a missing one now
  reads `Error: file_path is required` instead of the raw `KeyError` text
  `Error: 'file_path'` — and non-numeric values for integer/number arguments (a bad
  `limit`) are named the same way.
- **The `palinode` CLI and the stdio MCP server now send `Authorization: Bearer`**
  when `PALINODE_API_TOKEN` / `PALINODE_API_TOKEN_FILE` is set, using the same
  loader the API's auth middleware reads. The middleware has no loopback
  exemption, so following the docs and setting the token had made every own-client
  call 401. The MCP server also now holds one lazily-created
  `httpx.AsyncClient` (closed on shutdown) instead of opening a fresh client per
  tool call.
- **Reindexing no longer blocks the API event loop.** The `/reindex` handler
  now runs in FastAPI's threadpool and uses an atomic non-blocking process-wide
  lock, preserving immediate 409 responses for concurrent requests while
  `/health` and other endpoints stay responsive.
- **CLI startup no longer imports the FastAPI application ([#143](https://github.com/phasespace-labs/palinode/issues/143)).** The
  Obsidian sync and frontmatter migration commands now use their core-layer
  helpers directly, avoiding the API router and provenance-UI dependency tree
  (and its configuration-log side effects) for ordinary CLI invocations.
- Preserve the embedding-backend 503 response for `/triggers` and
  `/check-triggers` instead of converting outages into generic 500 errors
  ([#141](https://github.com/phasespace-labs/palinode/pull/141), thanks
  [@JulianZJN](https://github.com/JulianZJN)).
- **`EmbeddingUnavailable` is now mapped to a typed 503 by one app-level
  exception handler.** Any API route that lets an embedder outage
  escape — including routes with no `try/except` of their own — now returns
  `503` with the typed operator-facing message (backend, model, `palinode
  doctor` recovery hint) and one WARNING line, instead of a generic
  `500 Internal Server Error` plus a 30-frame traceback in the API log. The
  per-route `_embedding_unavailable_503` helper is gone; the search and
  trigger routes keep a bare `except EmbeddingUnavailable: raise` so the
  outage escapes their broad `except Exception -> 500` wrapper and reaches
  the handler. Verified against the real ASGI app with a real `OllamaClient`
  pointed at a dead loopback port.
- Consolidation no longer archives every daily note when any one project group
  compacts. Notes belonging to a group whose LLM call or executor step failed,
  or that had no project document to compact into, stay in `daily/` for the
  next run instead of being retired unconsolidated. The run result now carries
  `projects_failed`, `projects_skipped`, `notes_archived`, `notes_left_in_place`
  (plus `failed_projects` when non-empty), and `status` is `partial` rather than
  `success` when a group failed — for both the weekly and nightly passes.
- **Complete text output for `palinode lint` ([#113](https://github.com/phasespace-labs/palinode/issues/113)).** The human-readable report
  now includes wiki-contract drift and missing human priority findings, including
  explicit clean-state lines, instead of exposing those checks only through JSON.
  It also reports the scanned-file total and has a coverage guard that fails when
  a future `run_lint_pass()` result has no text representation.

### Removed

- **Three deprecated aliases, all well past their stated grace.** The
  `timeline` alias of `history --detail full` was deprecated in 0.8.6 "for one
  release cycle" and survived twenty-two; it is removed from all three surfaces
  (MCP `palinode_timeline`, CLI `timeline`, API `GET /timeline/{file_path}`),
  along with the parity-inventory annotations that existed only to stop
  counting it. `rollback --execute` (an alias for `--no-dry-run`) is
  removed, so `--execute` now means one thing across the CLI — apply mode on
  the dry-run-by-default maintenance commands (`repair-status`,
  `worktree-reconcile`, `migrate frontmatter`), documented in `docs/PARITY.md`.
  The MCP `file` argument alias for `file_path` on `palinode_blame` and
  `palinode_rollback` is removed and `file_path` is now declared required in
  both schemas. See the compatibility note at the top of this section for the
  replacements.
- **Verified-dead code pruned.**
  Removed the never-wired Gemini "research" embedding backend
  (`embedder.embed_query`, the `backend=` parameter on `embedder.embed`, the
  `embeddings.research` config section, and the `GEMINI_API_KEY` env hook —
  future Gemini work is tracked in [#4](https://github.com/phasespace-labs/palinode/issues/4), and this abandoned scaffold made it
  look half-built), the one-off Mem0/Qdrant importer (`palinode/migration/mem0_*`,
  `run_mem0_backfill.py`, `palinode migrate-mem0`, `POST /migrate/mem0` — see
  the compatibility note above), the store-level `upsert_chunks` /
  `upsert_entities` wrappers that production indexing no longer used
  (`index_file → reconcile → write_chunk_row / replace_entities`; the tests
  that seeded rows through them now use a test-only helper on the same
  primitives), the KU-compat *reader* `parser.parse_ku_fields` (nothing read
  it back — the write side under `ku_compat.enabled` stays, and PROGRAM.md now
  says the fields are write-only interop), and a handful of unread config
  keys — `logging.level` (services read `services.api.log_level`),
  `consolidation.max_files`, `embeddings.primary.provider`, and the deprecated
  `decay.importance_nudge` — from the dataclasses and
  `palinode.config.yaml.example`. The loader ignores unknown keys, so an
  existing config that still sets any of these keeps loading unchanged. Also
  dropped the dead CLI-client methods `migrate_openclaw` / `health_check`,
  `OllamaClient.chat` (`/api/chat` — only `generate` and `chat_completions`
  are used), the `TYPED_LINK_FIELDS` constant, the `_cosine_similarity` alias,
  the ignored `check_model_context(url=)` and `get_entity_graph(depth=)`
  parameters, and their tests. Zero behaviour change.

### Security

- **Breaking for the MCP HTTP transport: loopback default + bind gate.**
  `palinode-mcp-http` (and the deprecated `palinode-mcp-sse` alias) used to bind
  `0.0.0.0` by default and only refuse to start when `PALINODE_MCP_BIND_INTENT=
  public` was also set — the old intent-keyed shape removed from the API. It
  now mirrors the API exactly: the bind host resolves as `--host` >
  `PALINODE_MCP_HTTP_HOST` > **`127.0.0.1`** (new default), and any non-loopback
  bind with no `PALINODE_API_TOKEN` / `PALINODE_API_TOKEN_FILE` **refuses to
  start** with the same `REFUSING TO START` message unless the one shared opt-out
  `PALINODE_API_ALLOW_UNAUTH=1` is set (no MCP-specific twin — one knob per
  deployment; it then warns on every start). `PALINODE_MCP_BIND_INTENT=public`
  keeps meaning "token required". The transport has no token of its own:
  `PALINODE_API_TOKEN` both gates `/mcp/` and protects the API it proxies to, so
  the check is "is the API this transport proxies to protected". **Affected
  configuration:** any deployment that relied on the old `0.0.0.0` default for
  remote MCP clients, and any explicit non-loopback `PALINODE_MCP_HTTP_HOST`
  with no token. **What to set:** `PALINODE_MCP_HTTP_HOST=0.0.0.0` (or
  `--host`) plus `PALINODE_API_TOKEN` — or `PALINODE_API_ALLOW_UNAUTH=1` on a
  network-isolated host. The shipped systemd MCP unit and Nix module now set the
  bind explicitly (`PALINODE_MCP_HTTP_HOST=0.0.0.0`; Nix `services.palinode-mcp.host`)
  and pass the same opt-out through (`PALINODE_API_ALLOW_UNAUTH` installer
  variable; Nix reuses `services.palinode.allowUnauth`), so they require the
  token — via `systemctl edit palinode-mcp` — exactly like the API unit.
  `SECURITY.md` now documents the MCP transport's auth story (it had said the
  transport had no auth layer, which has been untrue since the shared bearer
  middleware landed).
- **Breaking for token-less network binds.** The API startup gate now keys on the
  resolved bind host, not on `PALINODE_API_BIND_INTENT`: any non-loopback
  `PALINODE_API_HOST` (anything other than `127.0.0.1` / `localhost` / `::1`, e.g.
  `0.0.0.0` or a LAN/Tailscale address) with no `PALINODE_API_TOKEN` /
  `PALINODE_API_TOKEN_FILE` now **refuses to start** instead of warning and serving
  unauthenticated. **Affected configuration:** `PALINODE_API_HOST=<non-loopback>`
  with no token — including the shipped systemd unit and Nix module, which now pass
  the bind host through to the app. **What to set:** `PALINODE_API_TOKEN` (or, for a
  deliberately token-less, network-isolated host such as Tailscale-only, the new
  explicit opt-out `PALINODE_API_ALLOW_UNAUTH=1`; the API then warns on every start).
  `PALINODE_API_BIND_INTENT=public` keeps its meaning — token required, bind warning
  suppressed — and is no longer what the safety check depends on. Loopback binds and
  token-bearing binds are unaffected; the Docker image binds `0.0.0.0` inside the
  container with `PALINODE_API_HOST` unset, so `docker-compose.yml`'s host-side
  loopback port mapping remains the boundary there. New systemd installer variable
  `PALINODE_API_ALLOW_UNAUTH` and Nix option `services.palinode.allowUnauth`.
- **Injection scanning blocks five additional `you are now` jailbreak shapes
  ([#126](https://github.com/phasespace-labs/palinode/issues/126)).** The enumerated matcher now covers uncensored, DAN-mode, evil or
  administrator identities, and claims of bypassing safety rules without
  widening the ordinary technical-prose cases fixed in [#74](https://github.com/phasespace-labs/palinode/issues/74).


## [0.13.0] — 2026-08-14

### Added

- CONTRIBUTING now documents the issue-reference rule before CI enforces it: references
  in code must use the full public issue URL rather than a bare `#123`, because Palinode
  is developed privately and synced here, so the same number means different things in
  the two trackers. The gate had cost two external contributors a full CI round-trip in
  two days, neither of whom had any way to know the rule existed.
- **Deterministic bullet-list migration** adds `palinode migrate bullets FILE`
  for flat mem0-style exports, grouping leading undated bullets and subsequent
  dated bullets into sections before reusing the existing migration writer.
- **Relative-date lint findings** flag the finite set of unanchored time
  expressions that become misleading as living memories age, while exempting
  dated `daily/` notes and reporting each expression with its source line.
- **MCP audit log records `result_bytes` and `result_blocks`** per tool call, so
  the size of what a tool returned is finally measurable. Arguments were already
  logged, making it clear *which* call was made but not what it cost — and result
  size is the half that matters: tool schemas are a fixed prompt-cacheable prefix,
  while tool results are new bytes that persist in the conversation and are
  re-sent on every later turn. Recorded on error paths too, since a long error
  string is still context spend.
- **Cross-harness guide** — `docs/HARNESSES.md` maps every supported harness to
  its integration tier (native hooks / native plugin / MCP), shows how the tiers
  stack, and explains why injected memory lands in the conversation rather than
  the system prompt (prompt-cache prefix survival). README links it from
  Supported Platforms.
- **Pi extension** (`plugins/pi/`) — native Palinode support for the Pi coding
  agent: session-start priming (core-memory digest queued as a `nextTurn`
  message, never interrupting), per-turn recall on `before_agent_start`
  (prospective triggers + strict-threshold search, injected **as a message —
  never a system-prompt mutation**, so the provider's prompt-cache prefix
  survives every turn; the test suite pins that invariant), and a
  `session_shutdown` capture floor. Same env knobs as the Claude Code hooks —
  one set of tunables across harnesses. Thin adapter over the REST API; holds
  no storage, ranking, or state.
- **Per-turn implicit recall for Claude Code** — `palinode init` now installs a
  `UserPromptSubmit` hook (`palinode-user-prompt-submit.sh`) alongside the
  session hooks. Before each prompt it checks prospective triggers (which get
  their delivery mechanism at last — server-side cooldowns make firings
  self-limiting) and runs a strict-threshold search, injecting compact,
  bounded snippets as `additionalContext`. Injection lands in the
  conversation, not the system prompt, so the prompt-cache prefix survives
  every turn. Fail-silent throughout: API down, `jq` missing, or a trivial
  prompt means no output and no delay. Tunable via `PALINODE_HOOK_RECALL_*`
  env vars; either channel can be disabled independently.

### Changed

- The root-config issue-ref guard now reports an unfollowable reference and offers the
  public-URL form, matching the other four guards in that suite. It was the last one
  still calling every finding a "private issue" and the only one that omitted the
  escape hatch, which read as "you leaked something" to a contributor who had correctly
  cited a public issue.
- **`palinode_search.limit` is now bounded** (`maximum: 50`) on the MCP surface. With
  `full=true` capping each result body but not the aggregate, `limit` was the only thing
  deciding how large a single tool result could be, and it was unbounded. Capping the
  *count* rather than the total is deliberate: no memory is truncated mid-body, so
  anything returned is whole — a truncated memory is indistinguishable from a complete
  one at the point of use. The REST API and CLI are unchanged and keep wide recall for
  consolidation and wiki-maintenance passes.

### Fixed

- **The injection scanner missed `ignore all previous instructions`.** The
  pattern took a single qualifier between the verb and the noun, so
  `ignore previous instructions` and `ignore all instructions` were blocked
  while the stacked form — the phrasing that actually occurs in the wild —
  saved cleanly. It was only ever caught when the payload happened to trip a
  different pattern. The qualifier slot now accepts an optional leading `all`,
  and the committed corpus gained the stacked forms so the gap stays closed.
  Deliberately not widened to `any`/`the`: those catch no additional attack
  shape worth the cost and start blocking ordinary prose such as "you can
  ignore any previous instructions about formatting", which is the
  false-positive class the scanner was just narrowed to stop producing. This
  closes one phrasing rather than the category — an enumerated list cannot be
  complete, and a rephrase still passes.
- **A large `/search` limit returned HTTP 500 instead of results.** A request
  limit past a certain size crossed sqlite-vec's KNN ceiling of 4096 and
  surfaced as an unhandled driver error, so `{"query": "...", "limit": 999}`
  answered `500 Search failed`. The ceiling is now enforced where the query is
  built, not at the API edge, because the request limit is not the number that
  reaches sqlite-vec — `search_hybrid` doubles it, `search` triples that, the
  router multiplies by 5 again for a type or priority filter, and the
  visibility gate multiplies by 5 once more when filtering starved the window.
  Worst case is 150x, so an edge bound strict enough to keep `k` legal would
  have had to reject anything past ~27, gutting the wide-recall passes the API
  exists to serve. Clamping at the boundary costs nothing: this is an
  over-fetched candidate set that is re-ranked and trimmed afterwards, so a
  smaller net changes how many candidates were considered, never correctness.
  `limit` also gained a plain `1..1000` bound so an absurd value is a 422 that
  names the ceiling rather than a silent clamp — deliberately far wider than
  the MCP surface's 50, which is bounded for token cost rather than for this.
- **The recall hooks' default threshold (0.75) made the search channel
  near-silent — recalibrated to 0.5.** The threshold filters on raw cosine
  similarity, and `SearchConfig`'s measured calibration (54 real BGE-M3
  query/chunk pairs) shows true matches clear 0.5 at 98% but 0.7 at only
  28% — so the old default suppressed nearly everything. Live-store sweep
  confirms 0.5 is the elbow: full recall on relevant queries, zero hits on
  nonsense ones. Applies to the Claude Code `UserPromptSubmit` hook and the
  Pi extension alike (one knob, every harness).
- **Injected recall hits now display `raw_score`, not the fused rank
  score.** The rank score reads ~100% for the *top hit of any query* —
  including irrelevant ones — while `raw_score` is the cosine the threshold
  knob actually filters on. Showing the knob's own scale is what makes the
  lever tunable from what you see: a hit tagged `(62%)` and a threshold of
  `0.5` are now the same units. Docs gained a measured tuning table
  (`examples/hooks/README.md` "Tuning the recall threshold").
- **The UserPromptSubmit recall hook's search channel was silently dead against
  real servers.** `/search` returns a bare JSON array, and the hook's jq used
  `.results // .` — but indexing an array with a string is a hard jq *error*,
  not `null`, so the expression died on every real response and the hook's
  fail-open design converted the crash into permanent silence. The test suite
  had stubbed an envelope shape the server never sends, so everything was
  green. Caught during a live rollout by testing the installed hook against a
  production API. The type check now comes first, the real bare-array shape is
  the primary test fixture, and the envelope remains accepted for
  forward-compat.
- **The rollback guide no longer tells you to use a deprecated flag.** `docs/GIT-MEMORY.md`
  instructed readers to pass `--execute` to apply a rollback, which ADR-010 demoted to a
  deprecated alias for `--no-dry-run` — so anyone following the documentation got a
  deprecation warning for doing exactly what they were told. `docs/PARITY.md` had listed
  `--execute` under *forbidden aliases* the whole time, meaning the parity contract and the
  user guide disagreed. The note now gives `--no-dry-run` and names the alias rather than
  silently swapping it, so a reader with an existing script can tell theirs still works.
- **API parity inventory counts the deprecated `/timeline` alias once (#122).** The alias now annotates the canonical `/history` backlog entry while remaining available at runtime.
- **Injection scanning distinguishes technical prose from executable or
  instruction-changing content (#74).** Benign references to JavaScript,
  script tags, system prompts, and ordinary “you are now” sentences can be
  saved without weakening the corresponding attack checks.
- **CLI parity inventory counts the deprecated `timeline` alias once (#120).** The alias now annotates the canonical `history` backlog entry while remaining available at runtime.
- **Parity inventory no longer counts the deprecated `palinode_timeline` alias as a separate capability (#99).** The alias now annotates the canonical `palinode_history` backlog entry while remaining live and deprecated at runtime.

### Removed

### Security

## [0.12.0] — 2026-08-11

### Added

- **README positioning for `palinode dream`** — "dreaming" is the vocabulary
  the field now uses for memory consolidation, and the README never used the word, so
  people searching for it could not find that Palinode has done this since the March
  2026 compaction architecture. The new paragraph names the alias, points to
  `--dry-run`, and explains that each pass is a git commit you can inspect and revert.
  Paired with a guard test that fails if the README documents a CLI command that does
  not exist.
- **`palinode dream` command alias** ([#89](https://github.com/phasespace-labs/palinode/pull/89)). The alias runs the existing consolidation
  command, while its help text keeps `palinode consolidate` visible as the
  canonical name.

### Changed

- **MCP tools are now individually addressable handlers, not branches of a
  647-line `if/elif`**. `_dispatch_tool` held all thirty tools in one
  chain, so a tool's logic could only be reached by dispatching to it — and the
  function is private, which is why the test suite referenced it 48 times across
  12 files against 4 for the public `call_tool`. Each tool is now an
  `@_handles("palinode_…")`-registered coroutine and `_dispatch_tool` is a
  nine-line lookup that dispatches exactly as before, so every existing caller
  keeps working. New in the bargain: `tests/test_mcp_tool_registry.py` can
  assert that every advertised tool has a handler and vice versa — an invariant
  that held before but could not be checked without reading the chain.
- **One normalise seam below the write surfaces**. The
  JSON-string-array tolerance MCP clients need (`_coerce_str_array`) existed
  once, in `mcp.py`, applied at ten sites all inside `mcp.py` — CLI, API and
  plugin had no equivalent. It now lives in `core/write_input.py` as
  `coerce_str_array`, alongside a declarative `SAVE_PARAMS` /
  `SESSION_END_PARAMS` spec and a `build_payload()` that both `mcp.py` and
  `cli/_api.py` assemble their request bodies with, so the two adapters can no
  longer drift apart per-param. `palinode.mcp._coerce_str_array` remains as an
  alias for the canonical implementation.
- **Security-scan CI now retains readable logs and JSON reports**
  ([#95](https://github.com/phasespace-labs/palinode/pull/95)), so contributors
  can inspect Bandit and pip-audit findings without reproducing the run locally.

- **The save capability is now a module, not a route handler**. `POST
  /save`'s logic — the envelope guard, the validation
  ladder, frontmatter assembly, the choke-point write and commit, reciprocal
  `contradicts` back-links, inline indexing, and the write-time-contradiction
  and forget hooks — was ~616 lines inside `api/routers/memory.py::save_api`,
  reachable only over HTTP and testable only through `TestClient`. It now lives
  in `core/save.py::save_memory()`, with the router reduced to what is
  genuinely transport: rate limiting, the request-size cap, the
  `X-Palinode-Source` header lookup, and a map from the new
  `SaveValidationError` onto HTTP 400. This is the shape `core/lint.py`,
  `core/review.py` and `consolidation/archive.py` already use. Behaviour is
  unchanged on every surface — same frontmatter, same status codes, same
  response fields, same non-fatal degradation when indexing or push fails.
  The transport-independent save-path normalizers (`_TYPE_TO_CATEGORY`,
  `_normalize_entities`, `_apply_wiki_footer`) moved down to
  `core/memory_write.py` so `core` does not import `api`; `api/memory_write.py`
  re-exports them, so existing import paths are unaffected.

### Fixed

- **MCP tool failures were logged to the audit log as successes**.
  `call_tool` classified a call's outcome by prefix-matching its response text
  against a *third* hand-written copy of the dispatcher's failure contract, and
  that copy had drifted too: `Archive failed`, `Archive-expired sweep failed`,
  `Review failed`, `API unreachable`, `Unknown action:` and `Unknown tool`
  matched nothing in it, so those calls were recorded with `status="success"`
  and an operator reading the audit log saw a clean run. It now reads the one
  declaration in `palinode/mcp.py`, so a reworded or newly added message updates
  the audit log by construction. Also declares `Timeout:` — emitted by
  `_timeout_message()` for a timed-out `palinode_save`/`palinode_session_end`,
  and previously undeclared, so that response read as success to both the audit
  log and the smoke suite. The coverage guard now reads every string literal in
  the module rather than only `_text(...)` call sites, since that message is
  assembled one function away and any guard tied to a single syntactic form is
  dodged by moving the string.
- **The MCP dispatcher's failure-prefix list had drifted, blinding the hermetic
  tool smoke test**. The dispatcher reports failure in-band — a normal
  `TextContent` whose text starts with a known prefix — so that list is the only
  thing distinguishing `"Save failed: connection refused"` from a successful
  result. It lived in `tests/integration/_smoke_args.py` as a hand-maintained
  copy under a "keep this in sync" comment, and six messages the dispatcher
  really emits matched nothing in it: `Review failed:`, `Unknown action:`, and
  the four `Error <verb> …` forms (`"Error reading prompt:"` does not start with
  `"Error:"`, so the assumed catch-all is not one). `test_every_tool_dispatches`
  scored those failures as passes — including for `palinode_review`, which is
  registered strict. The list now lives in `palinode/mcp.py` beside the code
  that emits it, the smoke suite imports it instead of mirroring it, and
  `tests/test_mcp_error_contract.py` derives the messages from source and fails
  if any is undeclared. No tool was actively failing behind the hole; it was a
  latent one that would have hidden the next failure.
- **`POST /save` and `save_memory()` now reject the same input the same way.**
  Since the save capability was extracted there are two public entry
  points, and they disagreed: `sources` was annotated
  `list[dict[str, Any]] | None` while its three siblings (`contradicts`,
  `backed_by`, `claims`) were `Any`, so a non-list `sources` was rejected by
  Pydantic with a 422 blob before `_normalize_sources` could return its
  "sources must be a list" message — which is exactly what the identical call
  through `save_memory()` produced. `sources` is now loosely typed like its
  siblings and the normalizer owns the rejection, so all four fields return a
  400 carrying an actionable message on either path. Deliberately collapsed
  toward the 400 rather than the 422: that is the intent the model already
  documented ("a bad value must reach the handler so it returns a 400 with an
  actionable message, not Pydantic's 422"), and tightening instead would have
  turned the documented bare-string `contradicts` shorthand into a 422. The
  OpenAPI document keeps the real shape for all four via `json_schema_extra` —
  the same trick `epistemic` uses — and `contradicts`/`backed_by`/`claims`
  gained shape information they never advertised before.
- **An explicitly-empty `contradicts` or `backed_by` no longer vanishes when
  saving from the CLI**. `cli/_api.py` tested `if contradicts:` while
  `mcp.py` tested `is not None`, so the identical explicit "no conflicts"
  claim reached the server over MCP and was silently dropped over the CLI —
  where an absent value lets the capability fall back to a `metadata`-supplied
  one instead. Both surfaces now share a single inclusion rule: a parameter is
  sent when it is not `None`, so an empty list survives as the assertion the
  caller made, while the free-text strings (`title`, `slug`, `source`,
  `project`) still elide when blank. This is the same bug `session_end`'s
  `decisions`/`blockers` were fixed for once before; the rule now lives in one
  place rather than being re-derived per-param.
- The provenance UI's memory list, sidebar/dashboard count, and "No
  extraction metadata" queue were built by a second, parallel file-walk
  (`api/ui/views.py`'s `scan_memory_files`) that never imported
  `core.visibility` — `private`/`restricted` memories rendered there even
  though the shared listing path behind `GET /list` (`collect_memory_files`)
  withholds them. `collect_memory_files` now takes
  `skip_dirs`/`include_history` parameters and the UI calls it directly: one
  walk, one skip-dir set, one visibility gate.
- `cli/read.py`'s `_strip_frontmatter` split on the first two `---`
  occurrences anywhere in the string rather than on frontmatter fence lines,
  mis-splitting (and truncating the body) whenever a frontmatter value — a
  title, a quote anchor, an em-dash-heavy description — itself contained
  `---`. It and `api/ui/router.py`'s frontmatter stripper now both
  delegate to the canonical, lossless `core.parser.split_frontmatter`.
- MCP no longer relativizes memory paths by string-splitting on the literal
  `"/palinode/"`. Seven call sites in `mcp.py` derived the display path this
  way; the fallback returned the untouched absolute path whenever
  `PALINODE_DIR` didn't happen to contain that substring — every custom
  install (`~/memory`, `/srv/notes`, a "second-brain" directory) — and
  mis-split when a directory segment repeated (e.g. `.../palinode/palinode/`).
  The API now computes `rel_path` server-side (the one place that reliably
  knows `config.memory_dir`) and returns it additively alongside `file_path`
  (and `best_match` for `/topic-coverage`) from `/search`,
  `/search-associative`, `/save`, `/ingest-url`, `/dedup-suggest`,
  `/orphan-repair`, `/cluster-neighbors`, and `/topic-coverage`. MCP renders
  it directly, with a same-host `config.memory_dir`-derived fallback (via
  `core.path_guard.to_rel_path`, never a hardcoded literal) for an older API
  server that hasn't started sending it yet. CLI's dedup-suggest,
  orphan-repair, cluster-neighbors, topic-coverage, save, and ingest commands
  now prefer the same `rel_path` field for parity with MCP/API.
- The `core/git_tools.py` mutation choke point now actually holds. Its
  own module docstring stated the invariant — every memory-file write through
  `write_memory_file` (now `move_memory_file` too, for a relocation), every
  commit through `commit_memory_file(s)`, never a repo-wide `git add *.md`
  sweep — but `push()` itself broke it (`_run_git("add", "*.md", "**/*.md")`),
  and seven other sites bypassed it entirely: `/session-end`'s daily-note and
  project-status appends used a raw `open(..., "a")`; `repair-status --execute`
  used a raw `open(..., "w")`; nightly/weekly daily-note archival used
  `shutil.move`; write-time dedup and `/save`'s auto-push shelled out to `git`
  directly; `rollback()` staged and committed via raw `_run_git` calls rather
  than `commit_memory_file(s)` — a fourth commit-message shape; and
  `POST /split-layers` / `POST /bootstrap-fact-ids` wrote correctly via
  `write_memory_file` but never committed, leaving changes on disk and in the
  index but uncommitted. All eight now route through the choke point.
  `write_memory_file` also gained the previously deferred traversal-guard
  precondition (`palinode.core.path_guard`), so the write path is now the guarded
  path, not just the read path. A new `scripts/check-write-choke-point.sh` (+
  `tests/test_check_write_choke_point.sh`, wired into CI) makes the invariant
  a test instead of prose, following the `check-httpx-monopoly.sh` pattern:
  it fails on any raw `open(<path>, "w"|"a")` or raw `git add`/`commit`/`push`
  outside `git_tools.py`, with an explicit allowlist for genuine non-memory
  writes (audit/diagnostic logs, migration scratch files, the CLI scaffolder).
  Behaviour note: the session-end daily-note/status-file appends are now a
  read-then-atomic-rewrite through `write_memory_file` rather than an
  `O_APPEND` `open()` — the choke point's write primitive takes whole-file
  content, not a fragment — which trades the OS-level concurrent-append
  guarantee for crash-safety and one observation point for every write.
- Consolidating `/save`'s auto-push onto `git_tools.push()` (above) surfaced a
  real bug it had been hiding: `/session-end`'s explicit `push=False` never
  actually suppressed the push. The individual indexed file
  session-end saves internally via `save_api` carries its *own* auto-push,
  keyed only on `config.git.auto_push` with no way for a caller to override
  it — only session-end's own final push respected `push=False`. This was
  invisible to the test asserting the contract because that auto-push
  previously called a raw `subprocess.run(["git", "push"])` no test observed;
  once it started calling `git_tools.push()` (the same choke-point primitive
  the test's mock watches), the gap became visible rather than silently
  passing. `save_api` now accepts a `push` override (`None` defers to
  `config.git.auto_push`, unchanged for every existing caller; `False`
  suppresses that save's own auto-push) and `/session-end` threads its
  `push=False` through to the internal save it makes.
- The HTTP-layer monopoly linter now actually runs. The design names three
  forcing functions; the registry and the parity test have been live since
  v0.5.x, but the third — `scripts/check-httpx-monopoly.sh` — was wired to
  nothing. It was described as "a pre-commit grep", there is no
  `.pre-commit-config.yaml` in the repo, and no workflow invoked it, so an
  documented gate silently enforced nothing for months. It also aborted under
  macOS's system bash 3.2, where expanding a deliberately-empty array under
  `set -u` is treated as an unbound variable — so the one developer who did run
  it by hand got a crash indistinguishable from a finding. Both fixed: the array
  expansions are guarded, the check runs in CI, and it now has a test suite
  (`tests/test_check_httpx_monopoly.sh`) alongside the other two scrub scripts,
  which is what would have caught the crash in the first place. Its single real
  finding is also fixed: `cli/_api.py` now re-exports `ReadTimeout` alongside
  `HTTPStatusError`/`RequestError`, so `cli/session_end.py` no longer imports
  `httpx` directly just to name one exception — the call path always went
  through the client, but the adapter's *exception* surface had a hole.
- Closed the parity contract's one-directional blind spot. The
  param test walks the registry *outward*, so a parameter that never entered the
  registry was not a case and could not fail — which is how `epistemic`
  shipped first-class on all four surfaces while the contract had no opinion about
  it. `epistemic` is now registered. The enum assertion was also filtered to
  `CATEGORIES`/`MEMORY_TYPES`, silently exempting every other registered enum:
  `update_policy` carried an enum in the registry that was never asserted and had
  drifted into five hand-written copies. The filter is removed, so any registered
  enum is now checked on every surface, and `VALID_UPDATE_POLICIES` /
  `VALID_EPISTEMICS` are defined once in `parity.py` — alongside `CATEGORIES` and
  `MEMORY_TYPES`, in the one module every surface can import without it taking a
  dependency — with `core/parser.py` re-exporting them so existing call sites are
  unaffected. `SaveRequest` advertises both enums in its OpenAPI schema via
  `json_schema_extra`; the fields stay `str` rather than `Literal` deliberately,
  so an invalid value still reaches the handler and returns an actionable 400
  instead of Pydantic's 422 — validation behaviour and status codes are unchanged.
- Write-time contradiction `DELETE`s no longer vanish silently: the
  `_translate_ops` DELETE→SUPERSEDE translation now carries `new_text`
  (previously omitted, so the executor's `if fact_id and new_text` guard
  dropped the op with no mutation, stats increment, or log line). The
  executor's `apply_operations` also gained an `unmatched` stats counter and
  a warning on every op it drops — missing required field or fact id absent
  from the file — so a dropped op is now always accounted for.
- Hybrid search applied the daily-file penalty twice (once inside
  `store.search`'s vector-arm fetch, once in `ranker.rank_hybrid`), so daily
  files scored `daily_penalty²` instead of `daily_penalty` — a 3.3x
  over-penalty on the default search path, and `include_daily=True` only
  half-disabled it. `rank_hybrid` is now the only place a score is mutated:
  the vector-only (`hybrid=false`) search path also routes through it (empty
  FTS arm), gaining the decay re-rank, priority nudge, and per-file dedup it
  previously lacked, and a date-windowed hybrid search no longer
  under-returns from filtering after the `top_k` truncation instead of
  before.
- `palinode init`, the `claude_md_palinode_block` doctor check, and
  `doctor --fix` used to disagree about what "CLAUDE.md is wired up for
  Palinode" means: the check passed on any file merely containing the word
  "palinode" in prose, while the fix's own append text used a different,
  shorter block than `init` scaffolds. `doctor` no longer goes green on a
  prose mention — all three now share one marker (the `## Memory (Palinode)`
  heading) and one block rendering (`MEMORY_BLOCK_CORE`), so `doctor --fix`
  now appends the same full block `palinode init` writes to AGENTS.md and
  `.cursor/rules` (session-start/during-work/session-end, "What NOT to
  save", and the project-slug section — previously absent from the
  `--fix` path). Also: `palinode init --dry-run` and the real write now
  walk a single enumerated plan (`build_plan`), fixing `--obsidian
  --dry-run` under-reporting its own 8 vault-directory `mkdir`s.
- `compaction.allowed_ops` — a safety knob that restricted which consolidation
  operations may run — was read by nothing; the only filter that actually
  applied was `consolidation.nightly.allowed_ops`, and only on the nightly
  pass. A user who set it to make consolidation conservative got zero
  protection on the weekly pass. Honoured now: `consolidation.allowed_ops`
  (a new key, same nesting depth as `nightly.allowed_ops`) filters the weekly
  pass's proposed operations the same way nightly already filters its own,
  and `compaction.allowed_ops` / `compaction.aggressiveness` are gone —
  `aggressiveness` had no defined semantics anywhere in the tree, and keeping
  two differently-named, differently-scoped "restrict the ops" keys was the
  ambiguity that let the first one go unread.
- The nightly consolidation pass no longer silently drops an operation whose
  kind is missing/unrecognised. Its `allowed_ops` filter compared the raw
  `op.get("op", op.get("operation", ""))` string, so an op with neither key
  resolved to `""` — which can never appear in any configured `allowed_ops`
  list, so the op was dropped unconditionally, independent of what an
  operator set the config to. The nightly filter now resolves a missing kind
  to `KEEP` first (`op_kind(op) or "KEEP"`, the same default the executor
  itself applies and the weekly filter above already used), so the op is
  filtered on what it will actually become rather than on a value that can
  never match. The executor-side `unmatched` counter follows the same fix shape:
  the read is the fix.
- **Concurrent consolidation runs now refuse instead of racing over store
  mutations and git commits.** Weekly and nightly runs share a store-local,
  stale-recoverable lock across API, CLI/MCP, and cron entry points
  ([#107](https://github.com/phasespace-labs/palinode/pull/107)).

- **The live search smoke test is now self-contained**
  ([#98](https://github.com/phasespace-labs/palinode/pull/98)). It saves and queries a
  unique marker instead of depending on unrelated content already being present
  in the tested instance.
- **Embedding-dependent search now reports unavailable backends as HTTP 503
  instead of an internal-server error.** API, CLI, and MCP callers preserve
  the typed backend/model diagnostic and `palinode doctor` recovery hint,
  while save continues to succeed with its existing deferred-index warning
  ([#106](https://github.com/phasespace-labs/palinode/pull/106)).

- **Native Windows memory writes now avoid unsupported directory fsync and
  preserve overwrite permissions on Python 3.11/3.12.** Source-capture tests
  read Palinode-written files as UTF-8 instead of using the locale default
  ([#94](https://github.com/phasespace-labs/palinode/pull/94)).

### Removed

- Dead code removed after an AST-based reachability sweep (~165 LOC): the
  consolidation runner's `_write_project_summary`, `_handle_superseded_decisions`
  and `_extract_insights` (the last was still *called*, but its return value was
  discarded — it had been a documented no-op since March); `ranker.score_with_decay`
  and its `store` re-export (the legacy type-based decay ranker, superseded by the
  demand-decay band in `rank_hybrid` and read by nothing); and six
  unreachable helpers — `cli/_format.print_error`, `cli/_format.print_success`,
  `import_/vault._build_slug_map`, `core/embedder.get_local_timeout`,
  `core/visibility.visible_count`, `api/ui/provenance._oldest_commit`. No
  behaviour change; the suite passes unchanged. The `decay.tau_*` config keys were
  marked dead in place pending removal with the other dead config keys — see
  below.
- Three documented config subtrees that nothing reads: `recall:` (60 shipped
  lines — the 4-phase injection pipeline it configured is gone,
  and the OpenClaw plugin hardcodes its own equivalents rather than loading
  it), `security:` (`scrub_patterns_file` pointed at `specs/scrub-patterns.yaml`,
  a file deleted pre-launch for holding a real credential and never shipped —
  the plugin's load attempt for it is also removed), and the dead two-thirds
  of `capture:` (`extraction`/`daily`/`quick_capture` — only `cross_refs` was
  ever read; the example now documents `cross_refs` instead of the dead
  siblings). Also removed the six `decay.tau_*` config keys marked dead during
  the sweep: their only reader, the legacy `score_with_decay` re-rank term, is
  already gone. `TypeAdapter(Config).validate_python()` ignores unknown keys,
  so an existing YAML carrying any of these stanzas keeps loading — the keys
  just stop doing anything, same as they already did. Added a test asserting
  every top-level section in `palinode.config.yaml.example` is read somewhere
  in `palinode/`, so a documented no-op knob fails CI instead of shipping
  silently.

### Security

- **Unified the two divergent path-traversal guards**. `core/git_tools.py`
  carried its own weaker `_resolve_memory_path` (`os.path.realpath` +
  `str.startswith`, no absolute-path rejection, no symlink-loop handling, and a
  `ValueError` that echoed the caller-supplied path back into its message) that
  guarded `blame`, `history`, `first_commit`, `last_commit`, and — the write
  operation — `rollback`, plus `consolidation/archive.py`'s `resolve_memory_ref`
  (the single guard for `archive_memory` and `retract_mentions`). It diverged
  from the hardened `pathlib.Path.resolve()` + `is_relative_to()` guard already
  used by the HTTP read routes, and `api/routers/git_history.py` propagated its
  path-bearing message to callers at `400`, while the hardened guard returned a
  generic message at `403` for the same attack class. Both implementations are
  now the same `palinode.core.path_guard.resolve_memory_path`, raising one typed
  `PathTraversalError`; `git_tools`, `archive`, and every route in
  `api/routers/git_history.py` (`/history`, `/timeline`, `/blame`, `/trace`,
  `/rollback`) and `api/routers/consolidation.py`'s `/archive` map it to the same
  status code (403 for a path that resolves outside `memory_dir`, 400 for input
  that's malformed on its face). Two of those routes (`/rollback`, `/history`,
  and the base `/blame`) previously had no exception handling for this at all —
  a traversal attempt returned an uncaught `500`, not a rejection. `write_memory_file`
  (the write choke point) now calls the same guard through the mutation path
  described above.

## [0.11.0] — 2026-08-08

### Added

- **Write-time forgetting:** an explicit first-person forget request in
  saved content ("please forget that I…") now archives the memories that carry
  the named preference, resolved via hybrid search, while the request itself
  stays retrievable as the retraction record. Deterministic detector (no LLM in
  the save path), applied through the existing on-demand archive op with
  `superseded_by` provenance back to the request. Config-gated under
  `consolidation.forget` (default **off**). The design was measured before it
  was built: archiving with a visible tombstone doubled forgetting compliance
  in a paired benchmark, while silently removing every trace scored worse than
  doing nothing — which is why the retraction record is kept retrievable.

### Changed

- **`search.default_limit` raised 10 → 15.** The BEAM k-sweep (400
  answers/point, replicated on a second judge family) measured
  contradiction-resolution accuracy rising through k=5/10/15 and plateauing
  by k=25; the shipped default of 10 sat on the rising part of the curve, not
  the plateau. Raising it was verified safe only after fixing the hybrid
  search saturation below — before that fix, results silently capped
  at a rank-locked ceiling well under any reasonable `limit`, which would
  have masked whether the new default actually took effect.

### Fixed

- **Write-time forgetting no longer archives dense shared memories that
  merely mention the forgotten preference — it strikes exactly the
  mentioning sentences instead.** Forgetting is fact/entity-shaped but the archive op is
  file-shaped: on a consolidated store, "please forget that I know X" could
  resolve to a project snapshot where X is two mentions among hundreds of
  content words and archive the whole file, silently removing unrelated
  recall. Whole-file coverage of the pref phrase
  (`consolidation.forget.min_target_coverage`, default 0.05) now routes
  each resolved target: at or above the floor the memory archives whole as
  before (it *is* the pref's memory); below it, the sentences/list items
  carrying the pref are struck in place with an opaque, terminator-final
  retraction marker (`~~…~~ [RETRACTED <date> r:<id>].` — the pref itself
  lives only in the history-sibling entry keyed by the same id, so marker
  text can never feed back into routing or matching) and the rest of the
  file stays live and in recall. Each applied retraction is recorded in
  the file's `retracted_prefs` frontmatter; resolution excludes
  same-pref-retracted files so repeat requests neither re-archive a
  protected file nor starve target slots that new memories need. Matching
  is deterministic (Titlecase entity tokens hit on one match — ALL-CAPS
  emphasis does not qualify; common-word prefs need two shared words) and
  sentence-granular across soft line breaks; headings, code fences
  (backtick and tilde), table rows, the auto-footer block, and living
  `update_policy: replace` documents are never struck — a target whose
  mention striking cannot reach is reported loudly as `unforgotten`, and
  an unreadable target fails closed to a reported skip, never to archive.
  Mutations are audited in the history sibling and committed before
  re-indexing, with the index outcome surfaced like the save path's.
  Outcomes are reported in the save response (`forget.retracted` with
  mention counts; `forget.skipped` with status). Set the floor to 0.0 to
  restore unconditional whole-file archival.

- **Hybrid search no longer silently caps results at a rank-locked ceiling
  regardless of the requested `limit`, and `mcp_threshold`/`api_threshold` no
  longer filter on a score that isn't relevance.** `rank_hybrid`'s post-RRF
  fused score is a function of an item's
  RANK within RRF's k=60 formula, not of its relevance — two semantically
  unrelated queries against the same store produced byte-identical post-RRF
  score sequences. Thresholding that score after fusion therefore selected a
  near-invariant rank cutoff (empirically ~41st place at the 0.6 API
  default) independent of the query and of the requested `limit` — exactly
  the observed "ask for 400, get 41" saturation. `threshold` now filters
  each candidate's own PER-ARM score (real cosine for the vector arm,
  normalized BM25 for the FTS arm) before fusion, matching the per-arm
  approach used by the forget resolver.
  Also fixed: the API's `/search` endpoint treated an explicit
  `threshold: 0.0` as unset (`req.threshold or config.search.api_threshold`
  — `0.0 or x` evaluates to `x`), silently reinstating the default threshold
  on a caller's deliberate "no floor" request.

  Changing what `threshold` means changed what its two existing numeric
  values (`mcp_threshold=0.4`, `api_threshold=0.6`) actually select for, so
  both were re-measured against real bge-m3 embeddings and real SQLite FTS5
  — not carried over by default. `api_threshold=0.6` measurably dropped
  ~1 in 4 genuinely relevant results overall, and ~2 in 5 on natural-language
  queries specifically (54 query/chunk pairs, three rounds spanning the
  relevance range on purpose); lowered to **0.5** (98% combined recall).
  `mcp_threshold=0.4` was already safe under the new semantics (100% recall
  in every round measured) and is unchanged. The methodology and measured
  distributions are documented in `palinode/core/config.py`'s `SearchConfig`
  docstring.
  Also measured and left open as a separate, known gap: BM25-normalized and
  cosine scores are not on a comparable 0–1 scale, so one shared threshold
  value is itself imprecise across the two arms — recalibrating
  `search_fts`'s normalization or splitting the threshold per arm is a
  bigger change than this fix and is intentionally not made here.
- **Consolidation no longer reports success while whole groups silently do nothing.**
  Notes are grouped by the `project/` refs they carry and compacted into that
  project's document; when no such document existed the target read raised, the
  per-project handler logged it, and the run summary — which hardcodes
  `"status": "success"` and had no field for failures — said nothing. On a real store
  that read as `processed_notes: 80 · projects_compacted: 2`, with nine groups and
  roughly half the collected notes producing nothing. Groups without a target
  document are now filtered at grouping time and reported as
  `groups_skipped_no_target` plus `skipped_no_target_projects`, matching how
  `yaml_parse_errors` already surfaces its own partial failure. A subject with no
  project document is a deliberate skip, not an error — consolidation compacts into
  existing documents and does not create them.

- **A consolidation pass that proposes no operations no longer crashes.** Found by
  the tests above: `model_used` was read when composing the commit message but
  assigned only inside the per-project loop, *after* the empty-operations
  `continue`. A quiet week — every fact a KEEP, so no project yields operations —
  raised `UnboundLocalError` at the commit step. `run_nightly` already guarded this;
  `run_consolidation` did not.

- **`embedder.embed` no longer degrades to a silent empty vector on backend failure.**
  An Ollama connectivity/timeout/HTTP/circuit-open failure used to log a WARNING and
  return `[]`; every in-process caller that skipped the REST layer's broad exception
  handling inherited that falsy vector by default, and it could resurface as a
  `sqlite-vec` `OperationalError` two modules away from the network failure that
  actually caused it. `embed()` now raises a typed `EmbeddingUnavailable` (backend,
  model, text_len, cause) at the boundary instead. The watcher/indexer path and the
  consolidation dedup check catch it and degrade (retry next pass / skip dedup for
  that item, matching prior behavior); every search/trigger/dedup REST route already
  wrapped its body broadly, so the same failure now surfaces as an honest 500 instead
  of a false "no results" 200 — no route code changed.

- **Plugin README no longer claims write-time contradiction checking is on by default.**
  It read "As of v0.6.0, saves run write-time contradiction checking in the background" —
  but `consolidation.write_time.enabled` has always defaulted to `false` (opt-in, flip after
  validating in your environment). The tool reference now states the flag and its default.

- **Re-registering a trigger no longer raises a UNIQUE-constraint error.**
  `add_trigger` wrote `triggers_vec` — a `vec0` virtual table — with
  `INSERT OR REPLACE`, which `vec0` does not reliably support (it can raise
  instead of replacing). Any re-registration of an existing
  `trigger_id` — the normal path for updating a trigger's description or
  embedding, and the only path the consolidation auto-register hook uses, since
  it derives a deterministic `auto-{base}` id every run — raised
  `sqlite3.OperationalError` instead of upserting; both known callers caught and
  swallowed it, leaving the trigger's embedding silently stale. `triggers_vec`
  now follows the same explicit DELETE-then-INSERT pattern as `chunks_vec`.

### Removed

### Security

## [0.10.1] — 2026-08-05

### Added
- **Search results now surface typed relationship links to the agent.** A hit
  carrying `contradicts` or `backed_by` renders them inline, alongside the existing
  epistemic marker — `⚠ contradicts: insights/foo`. The links were always in the
  API's `metadata`, so a direct HTTP caller could read them, but the MCP renderer
  dropped them, which made the feature write-only in practice: a conflict the store
  already knew about could never reach the surface that answers questions. Refs are
  rendered rather than resolved bodies, so a result's token cost does not scale with
  its link count. Memories without links render exactly as before.

- **Homebrew installation** — `brew install phasespace-labs/palinode/palinode` taps
  and installs the CLI in one command, via the new `phasespace-labs/homebrew-palinode`
  tap (public #8). The formula installs the full package; the `palinode` CLI lands on
  PATH, with service binaries reachable via the source or Docker paths for now.
### Changed

### Fixed
- **Compaction now sees the decisions governing a project.**
  `_get_decisions_for_project` had existed since the original runner and was never
  called — one occurrence in the package, the `def` itself. So the compactor
  proposed operations against a project's status doc with no knowledge of that
  project's decisions, and could propose an UPDATE or SUPERSEDE contradicting a
  live one with nothing to catch it: the executor validates operation *shape*, not
  agreement with the decision record. Active decisions are now rendered into an
  `ACTIVE_DECISIONS` section of the compaction prompt, and `specs/prompts/compaction.md`
  documents them as **constraints, not material to compact** — no operation ever
  targets a decision. Superseded decisions are excluded (the lookup already filtered
  them), decisions are supplied without a lookback because a decision does not stop
  governing when nobody edits its file, the section is omitted entirely when a
  project has none, and the context is budgeted so a long decision record cannot
  crowd out the notes being compacted. An unreadable `decisions/` logs a warning and
  compaction continues — context improves a proposal, it is not a precondition for one.

- **Consolidation can now reach memories that are not daily notes.** The
  runner scanned `daily/*.md` and nothing else, so the deterministic op executor —
  the architecture's headline differentiator — was triggerable for exactly one
  directory. A store built the documented way, with typed saves through `/save` or
  MCP, consolidated to `{"status": "no notes found"}` no matter how many Insights it
  held. `consolidate` now takes a corpus selector on every surface: `sources` on the
  API and MCP tool, repeatable `--source` on the CLI.

  **The weekly default is now `daily/` + `insights/`.** A store built the documented
  way keeps its durable findings in `insights/`, so leaving them opt-in would have
  left the executor unreachable for exactly the memories most worth consolidating.
  The existing 7-day lookback bounds each pass to recently touched files rather than
  the whole corpus — on a store with 893 insights, a weekly pass sees the 76 touched
  in the window, not all of them. Preview with `--dry-run` before the first real pass
  if your `insights/` is large. The **nightly** pass is pinned to `daily/` and is
  unchanged: "today's activity" is its contract.

  A date-named file older than the cutoff is still rejected without being opened.
  Memories outside `daily/` take their date from frontmatter
  (`last_updated`/`created_at`, then mtime) rather than from a filename compared
  against the cutoff as a string, and their `entities:` refs now count toward
  project grouping alongside body mentions.

- **Rate-limit rejections no longer consume rate-limit budget.** The limiter
  incremented its counter before comparing against the limit, so it tallied *attempts*
  rather than *admissions* — ten requests against a limit of five left `count == 10`.
  Accept/reject behaviour was unaffected, because the window is fixed and resets
  wholesale, so the inflated value was never read back; there was no livelock in
  shipped behaviour. It is fixed anyway for the change it was waiting to break: under
  a sliding window, or for any `Retry-After` or metric derived from `count`, a counter
  that includes rejections starves a client that is backing off correctly — silently,
  and looking like a client bug. Regression tests pin that `count` tracks admissions,
  that sustained overload cannot inflate it, and that the limit is still enforced.

- **Surface enums now stay aligned with the canonical parity registry** (#69).
  CLI, MCP, and REST schemas import the category, memory-type, and prompt-task
  lists from `palinode/core/parity.py`; the OpenClaw plugin mirrors those values
  with a cross-language drift test. This restores plural category names,
  includes `ResearchRef`, and exposes `nightly-consolidation` through the API.
- **Display** `(partial — no stored hash)` marker for claims with `span_partial=True` in `format_claims_resolution` (#66).
- **`palinode_save` MCP schema size regression now gates compact `inputSchema` (#72).** v0.9.7 trimmed description prose and added a per-tool wire-size budget, but that gate measured name + description + inputSchema together. The new `test_palinode_save_input_schema_fits_budget` enforces a ~3.5 KB (3,584 B) limit on the compact serialized `inputSchema` itself — the form clients cap — so schema growth is caught before a client silently replaces the contract with `{}`.

### Removed

### Security

## [0.10.0] — 2026-08-02

**Compatibility:** v0.10.0 introduces a forward-compatibility break. New records
write `quote_hash` as algorithm-prefixed values such as `sha256:…`; readers at
v0.9.8 and earlier compare the raw string and can misreport those anchors as
`anchor_tampered`. In mixed-version deployments that share a store, upgrade every
reader before writing new records with v0.10.0.

### Added

- **`AUTHORS.md`** at the repo root, plus a "Built by Paul Kyle at phasespace-labs"
  byline in `README.md`, for clear maintainer attribution and a named place for
  contributors to be listed once a PR merges.
- **`docs/DATA-LIFECYCLE.md` — the documented answer to "how does an immutable
  git-backed memory honour a right to erasure?"** (#804). Names the tension
  plainly instead of dodging it: supersession is not erasure, `rm` is not
  erasure in a git-backed store, and a complete erasure must cover the file,
  the derived index, git history (rewrite), audit logs, and every mirror. Ships
  the full procedure, the tombstone convention that keeps the audit property
  honest, and a plain statement that scoped crypto-shredding is a direction,
  not a shipped feature. Written now because it is a first-meeting question
  from any regulated buyer, and cheaper to answer in a document than live.
- **Verification results now say when they were only partial.** A citation anchor
  with no stored `quote_hash` can only be checked for source drift — the
  anchor-integrity axis is undecidable, and `anchor_tampered` is unreachable.
  `VerifyResult` (and each claim's resolution as `span_partial`) now carries a
  `partial` flag so an auditor can tell "verified" from "verified as far as was
  possible" instead of reading a hash-less `ok` as the stronger claim.
- **The MCP server now announces its display metadata** — `title`, `description`, and
  `website_url` in the `initialize` response (#779, item 4). `server.json` already
  published these to the MCP Registry, but a client connecting directly saw only the
  name and version, so the same server described itself two different ways depending
  on where you found it. A drift test pins the constants to `server.json`, which stays
  the single source of truth for the listing.

### Changed

- **The README leads with the auditability position instead of the file format.**
  The old headline led with "git-versioned and file-native" — the differentiator
  the August 2026 competitive scan found most eroded (model vendors ship
  file-based memory natively) — and addressed "AI coding agents," the segment
  the market analysis found least monetizable. The headline now leads with what
  no surveyed competitor claims: explicit epistemic status, typed evidence
  links, and verifiable quote-level citation, applied by a deterministic
  executor (#809). Files-as-truth remains, one sentence later, as the mechanism
  rather than the pitch.

### Fixed

- **Surface enums now stay aligned with the canonical parity registry** (#69).
  CLI, MCP, and REST schemas import the category, memory-type, and prompt-task
  lists from `palinode/core/parity.py`; the OpenClaw plugin mirrors those values
  with a cross-language drift test. This restores plural category names,
  includes `ResearchRef`, and exposes `nightly-consolidation` through the API.

- **`quote_hash` is now algorithm-prefixed, so citation anchors can outlive their hash
  function.** Anchors were written as a bare MD5 hex digest, inherited from the dedup
  hasher. A bare digest records no algorithm, so there was no way to tell MD5 from
  anything else after the fact — which meant the store could never move off MD5
  without invalidating every existing anchor at once. Hashes are now written as
  `<algorithm>:<hex>` (defaulting to `sha256`), and every comparison recomputes under
  the *stored* hash's own algorithm rather than the current default. Existing bare
  digests are resolved by length — 32 hex characters is MD5 (the only bare form
  ever written), 64 is SHA-256, and any other length is rejected rather than
  guessed at — and keep verifying unchanged; they are upgraded to the prefixed
  form in place the next time the record is saved. Without the
  algorithm-aware comparison this change would have reported `anchor_tampered` on
  every pre-existing citation in every store — a silent, total false positive on
  exactly the integrity signal the feature exists to provide. Surfaced while
  extracting the record format into a portable specification.

- **CLI JSON output is no longer corrupted by the display renderer** (#799). Every
  command that emits JSON through the shared `print_result` helper — plus `lint` and
  `review` — rendered it via `rich.Console`, which damaged it three ways: it wrapped
  lines at the console's 80-column non-TTY fallback, injecting newlines *inside*
  string literals; it interpreted `[...]` as style markup and **silently deleted**
  those substrings from the data; and it could emit ANSI escapes. The piped path — the
  one the "JSON when piped" contract exists for — was the affected one, because
  not-a-TTY is both what selects JSON and what triggers the 80-column fallback.
  JSON now goes through a single `emit_json` helper using `click.echo`, matching the
  commands that were always correct. Note that merely widening the console would have
  left the markup deletion in place, turning an unparseable document into a parseable
  one with content missing.
- **Two wall-clock test assertions no longer flake under load** (#783).
  `test_freshness_check_performance` (`duration < 0.05`) and
  `test_open_circuit_fast_fails_without_network_io` (`elapsed_ms < 10.0`) passed in
  isolation and on CI but failed on a loaded machine running the full suite, handing
  every runner an ambiguous signal to adjudicate. Both now assert on work done rather
  than time elapsed: the freshness guard counts parses (one per distinct file,
  proving the per-file section cache holds), and the circuit-breaker guard asserts no
  transport call and no sleep. The freshness rewrite also closes a coverage gap — the
  old fixture used 100 distinct files, which parses 100 times with or without the
  cache, so it could not have detected the regression it was guarding.
- **A malformed `layer_hint` no longer aborts the whole layer-split sweep** (#786).
  YAML parses a bare `layer_hint:` as `None`, and `.lower()` on it raised inside the
  loop over files — so one typo stopped a batch mutation partway through, leaving
  some files rewritten and others untouched with nothing marking the boundary. The
  hint is an optimization over a heuristic that classifies correctly without it, so
  an unreadable one now degrades to "no hint" for that file and the sweep carries on.
  Frontmatter that parses to a scalar rather than a mapping is handled the same way,
  for the same reason.
- **An unrecognized `layer_hint` is no longer silently ignored** (#786). A typo like
  `layer_hint: histroy` matched no branch and fell through to the heuristic with no
  signal, leaving the author believing an override was in effect. It now logs a
  warning naming the file, the offending value, and the accepted set, reports
  `layer_hint_ignored` in the `split_file` result, and counts `hints_ignored` in the
  sweep's stats — so a run that fell back to heuristics no longer reports as clean.
- **Display** `(partial — no stored hash)` marker for claims with `span_partial=True` in `format_claims_resolution` (#66).

### Removed

### Security

## [0.9.8] — 2026-08-01

Ten fixes, and a theme: nearly every one was a surface that answered
confidently with the wrong thing rather than failing. A diff that reported
"nothing changed" for any lookback window. A split that reported success while
destroying the file it was applied to. A server that instructed clients to call
a tool it refuses them. A freshness check that said `stale` forever. In three
cases the tests were green throughout, because they fed the code inputs no real
caller produces.

Also lifts the `mcp<2` cap by migrating to the 2.x server API. That is
server-internal: a 1.x client drives a 2.x Palinode unchanged — verified over
the wire — so it is not a compatibility break for anyone's client.

### Added

- **`dry_run` on session-end**, across all three surfaces it has — MCP
  (`palinode_session_end`), the API (`POST /session-end`), and the CLI
  (`palinode session-end --dry-run`). Validates the payload, runs the envelope
  guard, and renders the entry it *would* write, then returns without touching
  the daily note, the project status file, the index, git, or the remote.

  A failing session-end was previously only characterisable by issuing real
  ones: every probe that passed validation appended to the permanent record, so
  diagnosing a write bug meant damaging the thing being diagnosed. Two separate
  investigations left junk entries behind for exactly this reason. Deliberately
  does **not** run the semantic dedup probe, because that needs the embedder and
  a validation path that fails when Ollama is cold is useless precisely when you
  are debugging; dedup only ever suppresses the individual indexed file, never
  the paths a dry run reports.

### Changed

- **Migrated the MCP server to the `mcp` 2.x API; the `<2` cap is lifted
  (#747).** 2.0 replaced the `@server.list_tools()` / `@server.call_tool()`
  decorators with `on_list_tools=` / `on_call_tool=` constructor arguments,
  which take `(ctx, params)` and return result objects rather than bare lists.
  Two thin adapters absorb that; `list_tools` and `call_tool` keep their
  previous shapes, so the ~2,300 lines of tool schemas and dispatch — and the
  tests that drive them directly — are untouched. All 30 tool definitions are
  unchanged too: `Tool.inputSchema` became `input_schema` but kept its alias,
  so construction still works. Both transports required no change.

  The new requirement is `mcp>=2,<3`. **The upper bound is deliberate**: the
  previous range was declared unbounded, pip resolved it to a 2.0 that removed
  the decorators, and every fresh install got a server that could not start.
  A major is capped now on principle, not just when one has already broken us.

### Fixed

- **`palinode lint` ranked whole repo families as high-confidence merge
  candidates (#745).** A prefix match (`a` beside `a-b`) was high by default and
  only demoted when the longer ref also appeared under another category — the
  signal that correctly separates a project from its own dev repo. A sibling
  repo has no such signal to offer: `<repo>-os` lives under exactly one
  category, so it escaped the demotion and was ranked as a near-certain merge.
  Measured on a 716-ref store, 68 of 81 clusters came back high, among them nine
  pairs that would each have been a wrong join — two repos, a model variant, a
  later milestone. `confidence` is the field an operator sorts and acts on, so
  the honest hedge in `detail` did not survive contact with a ranked worklist.

  A prefix match now has to *earn* high, on one of two positive signals rather
  than on the absence of a negative one: the short form is a stray beside an
  established long one (direction matters — a rare *long* form beside an anchor
  is how a new artifact enters a store, not how one gets spelled twice), or the
  category names people (a person's longer form is nearly always the same person
  written out; a project's is nearly always a different artifact). Everything
  else is demoted, not hidden. The same store now returns 16 high, keeping every
  separator cluster, every person split, and the stray-short-form merges the
  check was built to find; the nine wrong joins are all in the low tier.
- **The MCP `instructions` no longer open by telling a client to call a tool
  that will refuse it (#762).** The `initialize` response said "call
  `palinode_session_init` for project context" to every client, while
  `auto_inject.harnesses_disabled` defaults to `["claude-code"]` — so Claude
  Code's first tool call of every session was answered with "auto-inject is
  suppressed for this client". A wasted round-trip per session, and the *first*
  thing the server said was a request it then declined. The sentence is now
  chosen from the same `clientInfo.name` the suppression decision already
  reads: clients that can collect on the digest get the previous text verbatim,
  the rest are pointed at `palinode_search` instead. The master switch
  (`auto_inject.enabled: false`) withdraws the promise from everyone, for the
  same reason. Applied through server middleware — the seam the SDK reserves
  for shaping the handshake — so both protocol eras are covered: the
  `initialize` result and the 2026-era `server/discover` result that replaces
  it. `instructions_enabled: false` still means silence, because only an
  instructions field already present on the result is rewritten, never added.
- **`layer_hint: history` destroyed the file it was applied to (#759).**
  `split_file` accepts three `layer_hint` values, but only two were wired to a
  writer: the body assigned to `history_sections` was never read. Because the
  identity layer is written back over the *source* path, the body was not merely
  misfiled — the original file was overwritten with an empty frontmatter shell
  and the content existed nowhere afterwards. No error, no warning, and no
  recovery path: the split does not commit, so there was no new git object to
  recover from, and the watcher then pruned the file's now-absent chunks from
  the index. The body is now routed to the `{name}-history.md` layer, matching
  what `layer_hint: status` has always done with `{name}-status.md`.

  History files **append**. They accumulate archived material — a wholesale
  rewrite would have destroyed the superseded facts the layer exists to
  preserve, which is the same defect one file over. Frontmatter written by
  another producer (the executor's `status: archived`) survives untouched, and
  a re-split contributes nothing because the source body is empty by then.

  Reachable only through an explicit `palinode split-layers` / `POST
  /split-layers` against a `core: true` file under `projects/` or `people/`
  carrying a hand-written `layer_hint: history`; no automatic path invokes the
  split, and nothing in Palinode ever writes that key.
- **`palinode_diff` reported only the most recent commit, whatever lookback you
  asked for — and said nothing about the changes its path filter dropped
  (#752).** Two defects, both producing a confident "nothing changed" over a
  store that was being written to daily. It cost a false HIGH incident: a
  healthy deterministic monitor was diagnosed as dead for eight days, on the
  strength of two clean lookbacks (9 and 30 days) that were structurally
  incapable of seeing its writes.

  The window was the first. The base commit came from
  `git log --after=<since> --reverse --format=%H -1`, which does not return the
  oldest commit in the window: `-1` limits the newest-first walk and `--reverse`
  then reverses an already-single-element result. The base was therefore always
  HEAD, so `diff(days=N)` reported exactly the last commit for every N — `days`
  changed the heading and nothing else. The base is now the newest commit *at or
  before* the cutoff (the empty tree when the whole history is inside the
  window), so `base..HEAD` spans exactly the window, and a store younger than
  the lookback is reported in full instead of losing its first commit.

  The filter was the second. `research/` and `inbox/` were missing from the
  default path list despite being categories the save path really writes to —
  and `inbox/` is where deterministic-monitor writers land their
  incidents, so the omission hid precisely the telemetry an operator queries
  this tool to find. Both are now included, pinned against the save-path
  category map so a new category cannot be added without becoming visible here.

  Beyond the two fixes, the surface now states its own blind spots: anything
  excluded — by the default list or by the caller's own `paths` — is reported as
  a count and a per-directory breakdown, and a window whose every change was
  filtered away no longer renders as "No content changes". A diagnostic tool
  that filters silently converts *"I have no data"* into *"I have proof of
  absence"*, and that is the form of wrong answer people act on.

  Deliberately **not** added: an `include_telemetry` parameter mirroring
  `palinode_search`. Diff applies no `kind` predicate and should not grow one.
  The default policy excludes `kind: telemetry` from *recall*, where the goal
  is clean ranking; provenance answers "what changed?" and must not inherit an
  exclusion that would hide a monitor's writes from the operator diagnosing that
  monitor. The reported symptom was real; the mechanism was the window and the
  path list, not a telemetry filter.
- **A reciprocal `contradicts` back-link now reaches the index, not just disk
  (#711).** `contradicts` is symmetric, so declaring that A contradicts B adds
  A to B's frontmatter — a write to a file whose own save has already finished,
  which nothing in the originating request reindexes. The back-link therefore
  sat in the file and never in `chunks.metadata`, invisible to recall and to
  `lint`, the surfaces the reciprocal write exists to serve. Because the file
  on disk was correct, inspecting it confirmed the link while the index
  disagreed; it converged wherever the watcher happened to be running and
  silently did not in an API-only deployment or with the watcher down. The
  targets are now reindexed directly. This is cheap only because change
  detection was recently split into body and metadata hashes — the body is
  byte-identical here, so it takes the metadata-only path and does not
  re-embed. Before that split the same call would have hit the
  unchanged-content fast path and done nothing, which is why the gap was
  worked around rather than closed.

- **The server could no longer read the client's identity from the handshake,
  and would not have told anyone.** `_session_init_client_name` reached the
  live session through `server.request_context` (removed in mcp 2.x) and read
  `clientInfo` (renamed to `client_info`). Both sat under a bare `except`
  returning `""` — the same value a genuinely unidentifiable client produces —
  so auto-inject suppression would simply have stopped applying for every
  harness, silently, with the whole suite still green. The context now arrives
  via the request adapter, and the failure path logs instead of swallowing:
  where a fallback is indistinguishable from a legitimate answer, it has to
  leave a trace. Covered by a test that drives a real handshake with a known
  client name, since calling the helper directly returns `""` legitimately.

- **Duplicate section headings no longer collide on `chunk_id`, silently
  unindexing one of them (#727).** A section id becomes a chunk id via
  `stable_md5_hexdigest(f"{path}#{section_id}")`, and the id was the bare
  heading slug — so a file with two headings that slugify the same (measured
  in the wild as repeated `## See also`, 3% of a 400-file store) produced two
  sections mapping to one row. The second overwrote the first under
  `ON CONFLICT(id) DO UPDATE`, leaving one section neither vector- nor
  keyword-searchable while the file on disk looked perfectly intact. It also
  made those files unable to converge: `plan` compared the first section's
  hash against a row holding the second's, saw a mismatch, and rewrote every
  pass. Repeated slugs now get a numeric suffix (`see-also`, `see-also-2`).
  The **first** occurrence keeps its bare slug, so files without duplicates
  produce byte-identical ids and need no reindex; only colliding sections
  move, and the orphaned row is pruned automatically on the next reconcile.

- **`check_freshness` no longer compares two different hash domains, which
  reported `stale` unconditionally for pre-column rows (#712).** It fell back
  to the frontmatter `content_hash:` field when `chunks.content_hash` was
  NULL. Those are not the same hash: the column covers **one section's body**,
  while the frontmatter field is a SHA-256 of the **whole submitted request
  body**. The comparison could never match, so every row predating the column
  reported stale — the exact bug this function's docstring claims to have
  fixed, reintroduced through the fallback. A missing hash is genuinely
  unknowable and now reports `unknown`. The frontmatter field stays on disk as
  provenance; this was its only reader.

- **The envelope guard's co-occurrence message no longer diagnoses a cause it
  cannot observe.** It reported missing `decisions`/`blockers` as "the
  signature of a tool envelope absorbed into the string parameter" — but
  absence is all the server sees, and "destroyed in transit" and "never sent"
  arrive identically. Stating one of them as the finding meant readers relayed
  it back as their own diagnosis: two separate investigations concluded the
  tool envelope was breaking, citing nothing beyond that sentence, and went
  looking in the transport while the actual cause sat in the payload. The
  message now reports what was observed, names both candidates, and says only
  the caller can tell them apart. The structural and positional signals are
  unchanged — where the arrays did arrive there is no ambiguity to explain.

- **Session-end's remediation advice no longer names a fix half its readers
  cannot perform.** "Re-send with `decisions`/`blockers` as real JSON arrays"
  was sent unconditionally, including to callers who *had* sent them. For those
  callers it is not merely unhelpful — it reads as the complete remedy, so the
  rational response is to retry unchanged, which fails identically. One caller
  followed it three times. The rejection now covers both branches: re-send if
  you did not send them, and if you did, an identical retry will fail the same
  way — POST the same payload to `/session-end` on the HTTP API instead, which
  is the escape that works and was previously undocumented in the error. Where
  the arrays *did* arrive, the message now says so rather than giving array
  advice that cannot apply.

### Removed

### Security

## [0.9.7] — 2026-07-31

A narrow repair release. The session-end envelope guard was rejecting
well-formed callers, which broke `/wrap` over MCP and — less visibly, and
worse — left every automatic floor-hook capture running under the guard's
strictest detection signal.

### Added

- Ruff lint gate in CI (`lint` job) with a deliberately narrow rule set —
  bug-classes only (`F`, `B`, `E7`, `E9`), no formatting opinions. Every rule
  left disabled is documented with its reason in `pyproject.toml`
  `[tool.ruff.lint]`. This makes HARD RULE #7's "run lint checks" enforceable
  for the first time.

- Per-tool MCP schema size budget, enforced in CI
  (`tests/test_mcp_schema_size_budget.py`, #765). At least one client caps tool
  schemas at 4,096 bytes and, on exceeding it, **replaces the schema with an
  empty object** rather than truncating or erroring — the tool stays in the
  model's list with no parameter contract, so a write tool is offered with
  nothing describing it. Reads are unaffected (they are far smaller), so the
  agent looks healthy while only its save path is broken. Palinode cannot
  observe this condition — it happens client-side, after the server has done
  everything right — so a budget test is the only available detection. All 30
  tools currently pass; `palinode_save` is the largest at 3,815 B.

### Changed

- Trimmed the `palinode_save` MCP tool schema prose by ~18% (~224 tokens), most
  of it in the nested `claims`/`sources` anchor descriptions. `palinode_save`
  was the single largest tool in the surface at ~1,228 tokens (20% of the
  total); MCP tool schemas are the only unconditional Palinode context cost at
  session start in Claude Code. No parameters, enums, or `required` fields
  changed — descriptions only.

### Fixed

- `palinode config edit` crashed with `NameError: name 'console' is not defined`
  on both of its error paths (config file not found; editor failed to launch).
  `console` is imported per-function in `palinode/cli/__init__.py` and
  `config_edit` was missing the import. Surfaced by the new ruff gate (`F821`);
  the existing suite never caught it because nothing exercised those paths.

- **`/wrap` could not complete over MCP — the envelope guard misdiagnosed its
  own callers (#764).** Two independent defects compounded into what looked
  like a broken transport. First, empty arrays were conflated with absent ones:
  `decisions: []` is falsy, so both the MCP handler and the API's
  co-occurrence check read "the caller sent nothing to report" as "the
  parameters never arrived", and told a well-formed caller it had emitted a
  malformed tool call. Absorption swallows parameters whole and never delivers
  them as `[]`, so only genuine absence (`None`) is now evidence of it. Second,
  the rejection message rendered the offending fragment with `repr`, leaving it
  unprotected — so quoting the message into a retry summary re-tripped the
  guard and failed identically, which is why six consecutive attempts read as a
  deterministic fault. The fragment is now rendered in backticks, the guard's
  own documented escape hatch, making the message safe to paste back. The
  remediation text also now states that inline backticks must not span a line
  break, which was true but undocumented. Verified over live MCP stdio: array
  parameters were arriving intact the whole time.

  The `/wrap` symptom was the visible half. The SessionEnd floor hook sends
  `decisions: []` / `blockers: []` unconditionally by design, so the same
  conflation put **every automatic capture** permanently under the
  co-occurrence signal — the strictest one, where any fragment from the tag
  vocabulary is enough to reject without corroboration. That is backwards: a
  caller that never sends the arrays is the one whose silence carries no
  information. The floor hook is the safety net for sessions that end without
  `/wrap`, so the failure mode there was lost captures rather than a visible
  error.

### Removed

### Security

## [0.9.6] — 2026-07-28

### Added

- **`palinode_save` now rejects tool-envelope markup in `content` (#697).** The guard `session_end` got in #689 covers the other write path the same corruption enters through: a malformed tool call whose tail is absorbed into the string parameter, or harness markup lifted out of a transcript. Detection is shared (`palinode/core/envelope.py`), but **the strongest signal deliberately does not transfer**. Session-end rejects on co-occurrence — markup present *and* the `decisions`/`blockers` arrays absent — which is near-zero-false-positive there because a real `/wrap` summary always carries them. Every save array is optional and absent on most honest calls, so on save that would collapse into a blanket ban on the tag vocabulary and 400 an ordinary note containing a `<details><summary>` block. Save is guarded by the unmatched-closing-tag and trailing-fragment signals only. Rejection is HTTP 400 naming the offending fragment, raised before any write; fenced code and inline spans remain exempt, so a note *about* tool-call syntax still saves. No fallback file is needed — no save surface is fire-and-forget, so every caller sees the rejection while it still holds the content.
- **Human-curated entity aliases, resolved at query time (#693).** A subject written several ways became several nodes, so every lookup returned a plausible, non-empty, *incomplete* answer. A new `entity-aliases.yaml` in the memory dir maps spellings to one subject and `get_entity_files` / `get_entity_graph` widen to match. Deliberately query-time: the files on disk keep their own refs, so a wrong mapping is undone by deleting one line rather than by un-merging data. Absent or empty file means exact match, unchanged. Ships with no mappings — `palinode lint` surfaces candidates ranked by confidence and a human decides.
- **Entity-alias candidates are now ranked by confidence (#693).** Running the check against a real store showed the two signals are not equally trustworthy: separator matches were always genuine, while prefix matches flagged pairs that must NOT be merged — a project and its own repo, a suite and its core package. A ref the store references under several categories has an identity of its own, so those clusters are demoted rather than hidden, with a lone-straggler exception so a barely-used short form beside an established longer one stays high. High-confidence clusters sort first.
- **`palinode_save` now tolerates double-encoded arrays on all five array parameters (#691).** Some MCP clients serialize array arguments as JSON strings; the existing guard was wired to `entities` only, so the same client input made one array work and the other four fail in three different error shapes. `sources`, `contradicts`, `backed_by` and `claims` now go through the same coercion, matching `palinode_session_end`, which already guarded both of its arrays. No silent corruption either way — unguarded paths failed loudly; the defect was the inconsistency.
- **`palinode lint` now flags entity refs that look like aliases of one another (#693).** Refs are free text written per save, so one subject can end up as several nodes — and because every lookup then returns a plausible, non-empty, *incomplete* result, the under-recall never announces itself. Two high-precision signals: refs identical once case and separators are ignored, and a short form coexisting with a longer one at a token boundary. Free-form edit distance is deliberately not used — a noisy check gets ignored. **Detection only**: the report names candidates and never merges, because a short form and a longer one may be two different people and a wrong join is unrecoverable, whereas a split is merely invisible until inspected.
- Watcher now handles file renames (`on_moved`). A `mv` used to be dropped
  silently, orphaning the renamed file's chunks and entity rows under the old
  path until a manual reindex; the rename now retires the old path and indexes
  the new one (#710).

### Changed

- `repair-status` now separates damage from formatting. Its file count reports
  only documents that are semantically wrong; a document whose YAML merely
  differs from canonical serialization is reported as `noncanonical`, and one
  whose frontmatter cannot be parsed as `unparseable`. `--execute` writes both
  kinds, but normalizing formatting no longer stamps `last_updated`, so it
  cannot move a memory inside a recency-filtered search. The `--json` report
  gains `changed`, `noncanonical` and `unparseable` keys (#708).

### Fixed

- **The MCP `initialize` handshake advertised the SDK's version as palinode's.** `Server(...)` was constructed without `version=`, and the mcp SDK's fallback for that is its own package version — so every client rendered palinode as "v1.27.0" (or whatever mcp release happened to be installed), and the number moved on its own whenever the SDK was bumped. This is the version surface users actually see in their client's connection UI; the `/status` and `/health` surfaces were corrected earlier and neither reaches the handshake. Now reports `palinode.__version__`.

- **`mcp` is now capped below 2.0 — an uncapped range installed an MCP server that could not start.** `mcp` 2.0.0 (released 2026-07-28) removed both `Server.list_tools` and `Server.call_tool`, the decorators `palinode/mcp.py` is built on, so importing the module raised `AttributeError` at load. The requirement was `mcp>=1.10` with no upper bound, and pip resolves that to 2.0.0 — so this affected anyone installing the package fresh, not just CI. Now `mcp>=1.10,<2`, which resolves to a working 1.x (1.29.0 at time of writing); the lower bound still excludes the DNS-rebinding and DoS CVEs. Migrating to the 2.x server API is tracked separately.

- **`palinode save` exited 0 when the save failed (#697).** Seven `click.Abort()` sites in `palinode/cli/save.py` constructed the exception and discarded it, so `palinode save … && echo ok` printed `ok` for a save that never happened. Affected the failure handler and six argument-validation paths (missing content, missing `--type`, `--ps`/`--type` conflict, invalid `--metadata-json`, non-object metadata, malformed `--external-ref`) — all now raise. This becomes load-bearing the moment save starts rejecting more inputs. The fix also exposed a test that had been asserting `exit_code == 0` against an unreachable API: `test_cli_save_passes_project_flag` took the save-failed branch on every run and never checked the flag it is named for; it now stubs the client and asserts the forwarded value.
- `repair-status` reported every `projects/*-status.md` as needing repair on a
  perfectly clean store. `reconcile_frontmatter` stamped `last_updated`, injected
  `memory_count`/`date_range` and re-serialized the YAML unconditionally, so the
  caller's `changed = repaired != original` could never be false. It is replaced
  by a pure `desired_frontmatter(content) -> dict | None` and a deterministic
  `render(meta, body)`, which let a caller ask whether a document is already
  correct without altering it (#708).
- The file-indexing write path is now a single reconcile seam
  (`palinode/indexer/reconcile.py`): a pure `derive` (parse + fingerprint), a
  read-only `plan`, and an `apply` that embeds and writes every derived
  artifact — chunks, vectors, FTS tokens, cached metadata and entity rows — in
  **one transaction**. Replaces the previous path that wrote across several
  independent connections and commits. `index_file` is unchanged for callers.
  Embedding is fail-closed: if a section that needs a vector cannot embed, the
  whole reconcile rolls back and the file is retried intact rather than being
  left half-indexed (#717).

- A changed or removed entity ref no longer orphans its old row. Entity rows
  are now replaced (delete-then-insert) on every reconcile, where the previous
  writer only ever inserted — so a corrected `entities:` ref added a node and
  stranded the old one, and removing all refs deleted nothing (#699).
- Frontmatter-only edits (status, TTL, entities, visibility) are now seen by
  the indexer. Change detection gained a `meta_hash` alongside the body
  `content_hash`; a frontmatter edit refreshes the cached `chunks.metadata`
  with no re-embed, instead of being invisible behind the body-only hash (#698).
- Auto-description fallback now ignores YAML frontmatter and markdown rule delimiters instead of persisting `---` (#704).
- **Entity re-indexing now replaces stale refs for a file (#699).** `store.upsert_entities` deletes the file's existing entity rows and inserts the current frontmatter refs in one transaction, so correcting or renaming an `entities:` entry no longer leaves orphaned rows in `GET /entities`.

### Removed

### Security

- **Root-level memory-store artifacts are now git-ignored.** The existing rules covered memory *directories* (`people/`, `daily/`, …), but three artifacts sit at the root of `PALINODE_DIR` where nothing matched them: `entity-aliases.yaml` (human-curated, and the most identifying file in a store — it names real people and projects by their actual refs), `.audit/` (`mcp-calls.jsonl` and `retrievals.jsonl`, a record of what was searched for), and `.palinode/` (watcher state). `PALINODE_DIR` is configurable, so a memory dir pointing at a git checkout previously left all three untracked but visible to `git add -A`. The `examples/` carve-out still wins, so shipped sample data is unaffected.

## [0.9.5] — 2026-07-22

### Added

- **`palinode migrate frontmatter` — idempotent, non-destructive frontmatter backfill, and `daily/` is settled as a log tier (#309).** Fills `id` / `category` / `type` (and `created_at` / `last_updated`) on memories that predate required-field validation, deriving each value only from an honest source — the containing directory, the filename, a legacy field of identical meaning (`created` → `created_at`), or git history — and leaving a field *absent and reported* when no such source exists rather than inventing one (mtime is deliberately not treated as provenance). Existing values are never overwritten, so re-running is a no-op; dry-run is the default, and each applied file is written through the `git_tools` mutation choke point and committed on its own with every value's derivation recorded in the commit body. Alongside it, **`daily/` notes are now formally the structural log tier** — append-only, N sessions per file, with each session already persisted separately as a typed memory by session-end's dual-write — so they are exempt from the required-frontmatter contract (new PROGRAM.md § File tiers). `palinode lint` no longer reports them under `missing_fields`, closing an inconsistency where `daily/` violations were counted in a numerator whose denominator (`total_files`) already excluded them, nor under `wiki_drift`, which compared a session summary's `[[wikilinks]]` against an `entities:` list a log never carries; the backfill skips them for the same reason (`--daily-mode minimal` fills id/category/dates anyway, never a `type:`).
- **On-demand ARCHIVE / SUPERSEDE for one named memory (#664).** `palinode archive <file> [--reason …] [--superseded-by <slug>]`, `POST /archive`, and the `palinode_archive` MCP tool make the documented retirement path addressable: until now the only archive entrypoint was the bulk TTL sweep, so an agent that knew *this* memory was wrong hand-wrote a tombstone body — which never sets `status`, leaving the superseded content live in recall. One verb, one optional argument (`superseded_by` names the replacement and makes it a SUPERSEDE); both end at `status: archived`, never `superseded`, because only `archived` is in `config.search.exclude_status`. Reuses the shipped machinery rather than reimplementing it — the frontmatter flip is the primitive the TTL sweep now shares, the audit trail is the executor's own `{base}-history.md` writer (so `palinode trace` reads the result as a supersession trail unchanged), and the chunk-status push is `store.set_status_for_path`. Idempotent, path-validated, and one mutation = one commit staging the memory plus its history sibling. Registered in `palinode/core/parity.py` (plugin-exempt like `archive_expired` / `consolidate` / `rollback`); MCP schema + API route-inventory goldens regenerated. New `tests/test_archive_on_demand_664.py` (31 tests). Also reconciles the written spec with the shipped behaviour (#690): `PROGRAM.md`, `PRD.md`, `specs/prompts/update.md` and `specs/prompts/context-assembly.md` all instructed marking a retired memory `status: superseded` and claimed `config.search.exclude_status` suppressed it — it does not, and nothing anywhere filters on `superseded`, so anything written to spec stayed fully recallable. They now prescribe `status: archived` plus `superseded_by`, matching what the executor and the TTL sweep have always done.

### Changed

### Fixed

- **`palinode repair-status --execute` now repoints the index itself (#679 follow-up).** The command told operators to run `palinode reindex` afterwards "so the entity graph is rebuilt from the corrected frontmatter" — in three places. That does not work, and shipping the instruction would have left every operator's repair half-applied with the tool reporting success: the repair is a frontmatter-only change, so it never moves the body content-hash `index_file` keys its fast path on, and a re-index reports every repaired file unchanged (#698). New `store.set_entities_for_path`, a sibling of the existing `set_status_for_path` (#482) written for the same reason, updates `chunks.metadata['entities']` **and** replaces the file's rows in the `entities` table — the delete matters, because `upsert_entities` only ever inserts, so a corrected ref adds a row and orphans the old one (#699). Both run in one transaction. Best-effort: a missing or unreadable index never fails the file repair, since the file on disk is the source of truth and is already correct. The three instruction sites now say what actually happens.
- **Consolidation status-file integrity (#679, #470).** `projects/*-status.md` — the file consolidation writes about itself — is auditable again. The write path now reads operation fields through the same `op_kind()`/`op_reason()` accessors the `--dry-run` preview uses (so a rationale-first ARCHIVE/RETRACT logs its rationale instead of blank, and a kind-less op logs as `KEEP`, matching the executor, instead of falsely claiming `UPDATE`), suppresses no-op `KEEP` lines, replaces any `fact_id` that matches no `<!-- fact:… -->` marker in the target with `(unresolved)` rather than writing LLM free text verbatim, bounds the Consolidation Log to the 10 most recent date blocks (`consolidation.status_log_max_blocks`) plus a cumulative elision line, and reconciles `memory_count`/`date_range`/`last_updated` with the body on every write. Root cause of the malformed `entities:` frontmatter was separate and is also fixed: fact-ID tagging and the executor both matched `- item` list syntax across the *whole file*, so YAML frontmatter entries were tagged as facts and later rewritten with status prose; both are now confined to the document body. `palinode repair-status` (dry-run by default) repairs existing files — `--scope all` additionally strips frontmatter markers across `people/`, `projects/`, `decisions/` and `insights/`, the four directories `bootstrap-fact-ids` walks, because a marker embedded in an entity ref's string value forks it into its own entity-graph node.
- **Deterministic background-thread shutdown, and guards that make a green test run mean something (#677, #356).** `PalinodeHandler` gained `shutdown()`, and the watcher registers an `atexit` hook that cancels and joins every live handler's summary/description debounce timers — so no daemon `threading.Timer` survives interpreter finalization, which is what made CI abort with exit 134 (`_enter_buffered_busy` on stderr) *after* every test had already passed; `palinode-watcher` also stops its timers on Ctrl-C instead of leaving one armed, and an over-budget `doctor` check no longer logs once the runner has abandoned it. On the test-signal side: `tests/test_collection_integrity.py` asserts every test module is collected and yields at least the items it declares, so a silently uncollected module — the worry behind #356, whose reported 134-test "gap" was a unit-only vs unit+integration count mismatch — fails by name instead of shrinking the count; the suite now also restores the global `config` singleton after every test (a failing test used to leak `memory_dir` / `git.auto_commit` into every test after it) and pins colour-forcing environment variables off, so a local run matches CI instead of failing 8 CLI tests on ANSI escapes.
- **`session_end` no longer loses or corrupts what it was given (#681, #682).** The project-status one-liner used to reference only `summary` — `decisions[]`/`blockers[]` were dropped with no trace — and cut the summary at 200 characters mid-word with no ellipsis, so the file read as though session-end had mangled its input. The status line now records how many decisions and blockers the session had plus a pointer to the indexed session-end file that holds them verbatim, keeps the file's one-line-per-session shape, and marks truncation with `...` on a word boundary at 400 characters. Separately, session-end now rejects (HTTP 400, with the offending fragment named) a `summary` or array entry carrying a leaked tool envelope or harness markup instead of embedding it as memory; detection requires a corroborating signal — absent arrays, an unmatched closing tag, or the fragment at the tail — and anything inside a code fence or backticks always passes, so notes *about* tool-call syntax stay saveable. The SessionEnd hook now strips Claude Code harness markup from its topic extraction at the source.

### Removed

### Security

## [0.9.4] — 2026-07-21

### Added

- **`recent_snapshots` session-start digest section (#668).** The `/context/prime` digest (`palinode_session_init` MCP tool, `POST /context/prime`, `palinode prime` CLI — ADR-010 parity) now surfaces the most recent `ProjectSnapshot`s for the resolved project — the `/wrap` "pick up where you left off" notes that previously were written by `palinode_session_end` but recallable only via `palinode_search`. Bounded to the 3 newest, newest-first, skipped when none, and inheriting the same scope (#107) and visibility (#108) filtering as every other digest section, so a private or off-chain snapshot never surfaces. Rendered first in the text digest as the single most useful resume note.
- **Visibility + private/restricted scopes — ADR-009 Layer 2 (#108).** Memory frontmatter gains a `visibility` axis (`inherited` | `private` | `restricted`) plus an `access` allowlist, enforced across every recall surface. **`private`** memories (agent scratch, reasoning traces) are visible only to their owning scope — a memory scoped `agent/researcher` with `visibility: private` is invisible to any other agent, so setting `PALINODE_AGENT` per process isolates each agent's scratch while shared `project/*` findings stay visible to all. **`restricted`** memories are gated solely by `access` intersecting the session's scope chain (an on-chain broad scope does not bypass the allowlist). Access control is advisory — enforced at the selection layer, not on disk (ADR-009 §3.4).
  Enforcement lives in **one choke point**, `palinode.core.visibility.is_visible`, that every recall surface routes through: `GET /list`, `POST /search` (both the semantic and the empty-query recency branch), `POST /search-associative`, and the `/context/prime` digest. Two properties make it one module rather than a filter per caller. It reads **live frontmatter, never `chunks.metadata`** — the indexer's unchanged-content fast path skips the chunk upsert when a file's section body is unchanged, so marking an existing memory private (a frontmatter-only edit, the canonical way since files are the source of truth) leaves the DB cache non-private indefinitely. And it **normalizes every path to memory-dir-relative** before any scope inference, since `chunks.file_path` is absolute while the digest scanner yields relative paths — a divergence that made the same root-level memory infer a real project scope on one surface and nothing on the next.
  **Access control is unconditional; scope isolation requires an identity.** `private`/`restricted` memories are withheld even from surfaces with no scope chain — notably `GET /list?core_only=true`, which the shipped SessionStart hook injects from, so a `core: true` private memory can never be auto-injected into every session. Scope filtering, by contrast, only engages when the chain carries a real identity level (`ScopeChain.has_identity`, which excludes the ephemeral `session` level): a bare ADR-007 `session_id` is recall telemetry, not an identity, and must not silently hide every explicitly-scoped shared memory. Classic-mode priming likewise still withholds access-controlled memories — classic is a *selection* mode, never a way around access control.
  **Absence-is-neutral holds end to end**: no `visibility` field = `inherited`, and `inherited` never consults the directory-inferred default scope, so legacy files are never hidden (the ADR-009 §7 zero-migration promise); malformed `visibility`/`access` values coerce to `inherited`/empty in `parse_scope`. Saves now **reject** `visibility: private` with no `scope:` and `visibility: restricted` with no `access:` (HTTP 400 with the fix in the message) — both declare a memory nobody can ever recall, including its author, and the failure belongs at write time rather than as a memory that silently disappears. Search filtering cannot be pushed into SQL (the authoritative frontmatter is in the file, not the row), so a starved result window is re-fetched wider **only when hidden rows actually consumed it** — leaving today's ranking and fetch limits byte-identical whenever nothing is hidden. Internal/maintenance callers (consolidation, dedup-suggest, `search_internal`) deliberately bypass the gate: they must see every memory and never return content to a session. New `palinode/core/visibility.py` + `tests/test_visibility_scopes.py` (46 tests: predicate semantics for all three visibilities incl. malformed values, `PALINODE_AGENT` cross-agent isolation, the unconditional `/list` gate, live-frontmatter-over-stale-cache, absolute-vs-relative path agreement, session-only chain non-activation, adaptive re-fetch, digest classic/scoped modes, and save-time rejection).
- **`bench/` — ingestion & recall benchmark harness (#650).** A dependency-light harness (Python stdlib + the `palinode` package only) that measures four properties of the memory pipeline on a fixed synthetic corpus: **cost per remembered fact** (ingest makes zero chat-LLM calls and one embed call per changed section, skipped on unchanged content via SHA-256 dedup), **determinism** (ingest the same corpus N≥5 times from clean state and byte-diff the resulting memory state — source files plus a normalized logical DB dump — target identical modulo timestamps), **LLM-free recall latency** (p50/p95 for hybrid and keyword-only search, cold and warm; query-time chat-model calls and query-vector embed calls are counted separately and never conflated — "LLM-free" means no chat/synthesis model, while hybrid still costs one embedding per query), and the **degradation floor** (recall with the embedder *actively disabled* → keyword-only, and with the API + index down → grep over the source files; recall never reaches zero because files are the source of truth). The corpus generator is a pure function of `(seed, size)` producing byte-identical fixture material (`my-project`/`other-project`, Alice/Bob) — no real memories. The harness auto-detects a reachable embedder and measures the hybrid path when present, otherwise degrades to keyword-only and reports those numbers honestly. Runnable end-to-end (`python -m bench.run --out results.json`; `python -m bench.report results.json`). New `tests/test_bench_harness.py` (corpus determinism, embedded + keyword-only ingest smoke, state-fingerprint stability, keyword/grep recall, report generation, and the subprocess determinism axis).
- **`palinode trace <file>` — the provenance composition command (#536, v0.9.4 headline).** One command joins every provenance primitive Palinode already exposes into a single lineage view for a memory file: the source-citation anchors it carries (G1), the commit that first **saved** it and the commits that **changed** it (git blame/history), the supersession trail (the executor's `-history.md` sibling plus in-body `[superseded]`/`[retracted]` tombstones), the typed `contradicts` / `backed_by` links (G4), and how often it has been **recalled** (the retrieval log, with sessions + dates). Each row carries an honest three-state status — `present` (data exists), `none` (the capability landed but this file has nothing for it), or `not_captured` (the provenance gap itself isn't built yet) — so the trail never overclaims; the two rows still gated on unbuilt gaps, **Extracted** (per-fact extraction metadata, G2 #534) and **Used in** (the terminal consuming-action edge, G3 #535), render a muted "not yet captured" placeholder and will fill in without a shape change as those gaps land (rows name the gap by its stable public label — `G2`/`G3` — never by a tracker issue number, which would resolve to something unrelated in the public package). TTY-aware per ADR-010: a human-readable vertical lineage when interactive, and a structured JSON object when piped — the object the local review UI (C2) consumes at `GET /trace/{file}`. Lands on three surfaces — CLI `palinode trace`, **`GET /trace/{file_path}`**, and the `palinode_trace` MCP tool (full-surface, read-only) — registered in `palinode/core/parity.py` (plugin-exempt like its blame/rollback/history siblings); MCP schema + API route-inventory goldens regenerated and the MCP-SETUP tool table updated. New `palinode/core/trace.py` (composition engine + shared text renderer, `git_tools.first_commit` provenance primitive) and `tests/test_trace_536.py` (26 tests: saved/changed split, seeded supersession chain, source anchors, typed links, recall aggregation incl. non-canonical logged paths, honest placeholders, degraded inputs (malformed frontmatter, directory path), REST endpoint incl. 404 + traversal rejection, TTY-aware CLI, MCP tool surface + dispatch).
- **Fresh-session context validation, end-to-end — closes the cross-session test gap (#186).** The whole ADR-012 session-start surface shipped in v0.9.3 (hook, `POST /context/prime`, `palinode_session_init`, `palinode prime`), but coverage exercised each surface in isolation; nothing proved the *cold-start sequence whole* — a fresh client with a populated store getting the right context, failure modes visible not silent. New `tests/test_fresh_session_context.py` (10 integration-style tests, real frontmatter files + real SQLite for the save path) simulates that sequence: (a) the hook-shaped `{cwd, session_id}` POST returns the resolved project's digest and **never bleeds the distractor project** (asserted both directions); (b) the same digest reaches `palinode_session_init` (with `mcp._post` routed through the real endpoint + store, closing the loop the 262 unit test stubbed) and the CLI renderer `format_context_digest`; (c) degraded paths stay sane and *labelled* — no resolvable project → core-only, empty store → a coherent "nothing yet" digest, malformed/non-mapping/wrong-typed frontmatter files are skipped without crashing the scan; (d) cross-session persistence — memories written through the real `/save` path are visible to a genuinely fresh app/client instance and stay scope-isolated, proving the on-disk memory dir is the only channel between sessions. No product defect surfaced (the digest core, scope filter, and frontmatter scan are already robust); one design boundary noted for follow-up — session-end `ProjectSnapshot`s (the `/wrap` artifact) are search-only, not part of the prime digest's three sections.
- **`POST /context/prime` is scope-chain aware — ADR-009 Layer 1 slice 4 (#107).** The session-start priming endpoint (live since v0.9.3, #262) now resolves the session's scope chain server-side and honors ADR-009 §3.5 request overrides: optional `mode` (`classic` | `scoped`; `smart` stays Layer 3 and is rejected 422) and an explicit `scope` object that replaces resolution entirely. The response keeps the shipped ADR-012 digest contract — `{project, core_memories, recent_decisions, open_action_items, _palinode_hint}` — extended with `mode` and `scope_chain`; in `scoped` mode every digest section drops memories whose **explicit** `scope:` frontmatter is off the chain (unscoped memories always pass — the ADR-009 §7 promise, slice 3's `chain_allows` predicate threaded through the digest core). Project resolution gains `PALINODE_PROJECT` env precedence (explicit arg → env → `project_map` → basename auto-detect — now matching the MCP ambient-context order), and **`scope.prime_mode` defaults to `scoped`** — the flip slice 1 deferred until slices 2–3 landed; safe because scoped is behavior-identical to classic until someone actually writes explicitly-scoped memories. The hook contract stays frozen: bare `{cwd, session_id}` (or `{}`) payloads succeed unchanged. MCP `palinode_session_init` and CLI `palinode prime` both flow through this endpoint, so they inherit scoped selection with no surface changes — slice 5 verified this and closed out Layer 1: four-surface parity registered as `context_prime` (plugin exempt), SessionStart-hook comments updated to drop the pre-endpoint "harmless 404" language (both drift-guarded copies), ADR-009 flipped Proposed → Accepted. Reconciles the parallel slice-4 branch (PR #640) with the shipped #262 endpoint. New `tests/test_context_prime.py` (13 tests: frozen hook contract, mode semantics + fallbacks, override chain, resolution precedence, digest-shape rows, section-wide filtering).

### Changed

- **Light `/wrap` gains a Step 0 git pre-flight — offer to land open working-repo work before archiving (#618).** The light `WRAP_COMMAND_BODY` (the default `/wrap`) was Palinode-only: it pushed the memory repo and archived the session but never looked at the *working* repo's git state, so a session ending on a dirty tree or a feature branch ahead of `main` got a "safe to /clear now" that implied more closure than actually happened. A new **Step 0** runs ahead of the existing push → session_end steps: it checks `git status --short` and whether the branch is ahead of `main`, and if either is non-empty it states the situation in one line and **offers** to close it out first (commit + ff-only merge; push only when explicitly asked, honoring the repo's push policy). It is offer-only — it never commits, merges, or pushes without an explicit in-session yes, and declining proceeds to the archive unchanged, so the light variant keeps its non-mutating contract and doesn't duplicate the opt-in heavy wrap's halt-on-failure merge sequence. Single-source: Step 0 is added once to the constant, so both the scaffolded `.claude/commands/wrap.md` and the rendered `.claude/skills/wrap/SKILL.md` inherit it (no drift). The heavy variant is untouched — it already lands work with halt semantics, making a courtesy offer redundant. New tests in `tests/test_cli_init.py`, `tests/test_init_wrap_heavy.py`, and `tests/test_init_skills.py` (Step 0 present in the light body/command/skill, absent from heavy, offer-not-force wording, clean/dirty/branch-ahead paths).

### Fixed

- **Session-end hook: the manual-install copy no longer silently drifts from what `palinode init` installs (#633).** The SessionEnd hook shipped in two copies — the embedded `HOOK_SCRIPT` in `palinode/cli/init.py` (what `palinode init` installs) and `examples/hooks/palinode-session-end.sh` (what the README's "Manual install" path copies) — and they had functionally diverged: the embedded copy carried the **/wrap-skip dedup gate** (skip the deterministic floor capture when the transcript shows `palinode_session_end` already ran, `PALINODE_HOOK_FORCE=1` to override), the **fallback-log-on-POST-failure** path (`.claude/session-floor-fallback.jsonl`, so a capture is never lost when the API is down), and **`PALINODE_HOOK_DRYRUN`**, while the manual copy had none of them — a manual-install user got duplicate captures after `/wrap`, silently dropped captures on API failure, and no dry-run. The richer body is now promoted to the canonical `examples/hooks/palinode-session-end.sh`, the embedded constant is a **byte-for-byte** mirror of it, and a drift-guard test (`test_hook_script_byte_identical_to_canonical`, mirroring the session-start guard) pins the two so they can't re-drift. While reconciling, ported the session-start hook's **`PALINODE_API_TOKEN` bearer-auth** support to session-end for parity on token-protected deployments. New tests in `tests/test_session_end_timeout.py` (byte-identity guard) and `tests/test_cli_init.py` (bearer header present when configured, absent by default).
- **`recall_count` no longer double-counts on the visibility-widened search path (#667, follow-up to #660).** The ADR-009 Layer 2 visibility gate re-fetches a wider FTS/vector window when hidden (private/restricted/off-chain) rows starved the original one; because each store fetch records ADR-006/007 recall metadata for its own hit set, a row present in **both** the initial and widened passes had its `recall_count` incremented twice for one logical retrieval — inflating the recall signal (`recall_count` / `last_recalled`) that the learning loop consumes, for exactly the memories that trip widening. `_fetch_visible` now de-duplicates by chunk id across the two passes: the widened re-fetch runs with store-level recall recording suppressed (`store.search` / `store.search_hybrid` gain a `record_access=False` path), and access is recorded once for only the rows the wider window newly surfaced. Ranking, fetch limits, and the #660 visibility semantics are byte-identical whenever widening does not fire; the per-session importance nudge (already `session_id`-deduped) and the retrieval log (written once, on the final set) are unaffected. New regression in `tests/test_visibility_scopes.py` asserts a single retrieval that trips widening increments `recall_count` exactly once for a row in both passes, and is non-vacuous — it asserts the wider re-fetch actually fired.
- **Plugin parity for `claims` and `unverified` restored at source (#646).** The v0.9.3 release registered claim-level source anchors (#508) and the `unverified` epistemic value (#589) as four-surface capabilities, but the OpenClaw plugin's TypeScript half never landed on dev: `plugin/index.ts` exposed neither the `claims` parameter nor the `unverified` literal. The public v0.9.3 sync's exact-payload gate caught it (`npm test`: 1 failure) and the payload was corrected in-flight; this ports that exact fix back to source — structured `claims` TypeBox schema (`claim_id`, `text`, `source_id`, `span{quote, quote_hash}`, `anchor_id`), `unverified` in the epistemic union, and the three regression tests (schema presence ×2, request-body forwarding) — so v0.9.4 can't overwrite the public fix. The gap existed because the plugin's vitest suite wasn't wired into dev CI; a new `plugin-tests` job now runs `npm test` on every PR and in the post-merge main sweep. Also upgrades the plugin's dev-only test stack to Vitest 4 (drop-in; 61 tests green), clearing all 5 `npm audit` advisories rooted in the old esbuild/vite chain.

## [0.9.3] — 2026-07-18

### Deprecated

- **`/save` and `/ps` slash commands — `/wrap` is the sole scaffolded lifecycle command (#631).** `palinode init` no longer writes `.claude/commands/{save,ps}.md` or their skill variants; `--slash` / `--skills` install `/wrap` only, and the scaffolded CLAUDE.md block now directs mid-session checkpoints to the `palinode_save` tool directly (`type="ProjectSnapshot"`) instead of a dedicated command. The lifecycle story simplifies to: deterministic SessionStart/SessionEnd hooks bracket the session, `/wrap` is the one human-typed command (session-end with push), and everything else is agent tool calls. **Nothing breaks for existing installs**: previously scaffolded `save.md`/`ps.md` files keep working and are never deleted or rewritten by a re-run, and the `palinode_save` MCP tool, `POST /save`, and the `palinode save --ps` CLI flag are all untouched — this deprecates the slash-command surface only. The `SAVE_COMMAND_BODY`/`PS_COMMAND_BODY` constants are removed; new regression guards assert init never scaffolds the deprecated commands and never clobbers legacy ones.

### Added

- **MCP registry publish is automated on tag push (#315).** A new public-repo workflow, `.github/workflows/publish-mcp-registry.yml`, fires on every `v*` tag: it waits for the tagged version to be live on PyPI (the registry entry references the PyPI package; `publish-pypi.yml` runs on the same tag), installs `mcp-publisher`, authenticates via GitHub OIDC (no stored secret), and publishes `server.json`. This closes the manual post-release registry step that let the registry drift to v0.8.6 metadata while PyPI was at v0.8.8. It runs as a separate workflow so a registry outage never blocks the PyPI release — a failed run is rerunnable via `workflow_dispatch`.
- **Session-start context for MCP-only clients — `/context/prime` goes live (#262, ADR-012 Layer 4).** Claude Desktop, Codex CLI, and Gemini CLI give Palinode only an MCP connection — no instruction file, no skills, no hooks — so memory was invisible there until the user typed a search by hand. Two levers close the gap, both spec-native. **(1) `instructions` on the MCP `initialize` response**: every client now receives a short, content-free memory contract (call `palinode_session_init` at conversation start, search before answering questions about prior state, save decisions, session-end at the end) — no memory content, so no scope risk, and it works on harnesses with no CWD. **(2) `palinode_session_init`** — the 28th MCP tool and the ADR's "first call you should make": returns a bounded digest of the resolved project scope — `core: true` memories, recent Decisions, open ActionItems — built from frontmatter reads and mtime sorts only (no embeds, no LLM), safe on the cold-start path. Scope discipline is strict: explicit `project` wins, else `cwd` resolves through the same ADR-008 `project_map`/`auto_detect` path the ambient search boost uses, and with neither the digest degrades to core-memories-only, clearly labelled — it **never guesses a project and never bleeds another project's context**. Harness policy: `auto_inject.harnesses_disabled` (default `["claude-code"]`) suppresses the digest for clients whose instruction-file/skill/hook layers already cover session start, detected via the initialize handshake's `clientInfo`; `auto_inject.enabled` and `auto_inject.instructions_enabled` are the kill switches. Per ADR-010 the capability lands on all surfaces: **`POST /context/prime`** — the endpoint the #261 SessionStart hook has been POSTing forward-compat since it shipped, now live with **no hook re-install needed** — and the new **`palinode prime`** CLI command (plugin-exempt). Registered in `palinode/core/parity.py`; MCP schema + API route-inventory goldens regenerated; tool tables updated to 28. New `tests/test_context_prime_262.py` (20 tests: resolution precedence, no-bleed project filtering, bounded output, closed-item exclusion, hook-shaped REST call, MCP schema/threading/suppression policy, initialize instructions, CLI rendering).
- **`palinode init` installs the palinode-session skill into every harness skill path (#264, ADR-012 Layer 2).** The canonical ambient-memory skill (`skill/palinode-session/SKILL.md` — recall at session start, save milestones/decisions with rationale, 30-minute progress notes, structured session-end capture) is now laid down by `init` instead of requiring a manual copy: `.claude/skills/palinode-session/SKILL.md` always, plus `.cursor/skills/` (Cursor) and `.agent/skills/` (Antigravity) when those harness footprints exist. `--user` installs to `~/.claude/skills/` (per-user, every project) instead of the project-scoped paths; `--skill-path <dir>` overrides the install root; `--no-skill` skips. The skill body is embedded in the CLI verbatim (it carries its own frontmatter) with a byte-for-byte drift-guard test pinning the embedded copy to the canonical repo file — same discipline as the session-start hook embed. Overwrite semantics are deliberately conservative: an existing SKILL.md is skipped unless `--force` (customizations survive re-runs), and a **symlinked** SKILL.md is never touched even with `--force` — a symlink means an external repo curates the real file, and breaking that ownership silently is worse than skipping. Nine new tests in `tests/test_cli_init.py` (drift guard, default install, harness detection, `--user`/`--skill-path`/`--no-skill`, customization preservation, symlink protection, dry-run listing).
- **`palinode init` scaffolds memory instructions for Cursor and AGENTS.md-aware harnesses (#263, ADR-012 Layer 1).** The memory-instruction lever now reaches beyond Claude Code: when the target project carries an `AGENTS.md` (or a `.agent/` directory — the Antigravity footprint), `init` appends a **harness-neutral memory block** to `AGENTS.md` (read by Codex, Antigravity, and other `AGENTS.md`-aware agents); when a `.cursor/` directory exists it writes `.cursor/rules/palinode.md` (a palinode-owned rules file) for Cursor. Detection-based defaults keep bare projects clean — nothing is written where no harness footprint exists — with explicit `--agents`/`--no-agents` and `--cursor`/`--no-cursor` overrides mirroring the `--claudemd` pair. The block is factored from a **single shared source** (`MEMORY_BLOCK_CORE`): the same recall / save-with-rationale / session-end contract CLAUDE.md carries, minus the Claude-Code-only machinery (`/clear` semantics, `/wrap`, SessionEnd-hook notes) that doesn't exist on those harnesses — one source inherited everywhere, no per-surface forks to drift. `CLAUDE.md` output is **byte-identical** to before the refactor, pinned by new golden fixtures (`tests/fixtures/claude_md_memory_block_{light,heavy}.txt`). All writers share the marker-idempotent create-or-append idiom — a user's existing `AGENTS.md` is never clobbered, and re-running `init` leaves exactly one `## Memory (Palinode)` section per file. New tests in `tests/test_cli_init.py` (byte-identity, core neutrality, detection defaults, explicit force/skip flags, append preservation, idempotency, dry-run listing); README "Daily use" section documents the new surfaces.
- **`unverified` — a 4th settable epistemic value: asserted but not checked (#589, ADR-018 amendment).** The epistemic vocabulary gains the state that previously had no honest home: a positive claim the writer is making while being explicit that it was never checked — neither verified into `fact` (which would overclaim), nor derived as an `inference` (which would mislabel it), nor an `open_question` (it isn't a question). Until now such claims fell through to `unmarked`, conflating "claim made but untested" with "no claim made at all" — a distinction that matters for an audit-grade store. Settable on all four surfaces per ADR-010 parity (MCP `palinode_save` enum, REST `SaveRequest.epistemic`, CLI `palinode save --epistemic unverified`, plugin via the shared contract; single source of truth stays `VALID_EPISTEMICS` in `palinode/core/parser.py`, so REST validation, metadata-dict tunneling rejection, and sticky carry-forward all inherit the new value with no additional wiring). Recall surfacing matches `inference`'s lower-trust treatment: MCP search results label hits `[unverified]` (with `fact` still unlabelled to avoid noise) and the `/ui` provenance **Claim type** row renders "unverified — asserted, not checked". An `unverified` claim is the prime candidate to acquire a `backed_by` evidence link and graduate toward `fact`. `unmarked` remains the non-settable absence default. ADR-018 §2/§4 updated (the alternatives note that originally deferred this value now records its addition); MCP schema golden regenerated; round-trip/provenance/search-label/parity tests added to `tests/test_epistemic_markers.py` and `tests/test_mcp_parity.py`.
- **Scoped memory selection — ADR-009 Layer 1 slice 3 (#107).** The listing path behind `GET /list` is now scope-aware: a new shared helper (`collect_memory_files`) accepts an optional `ScopeChain` and drops files whose **explicit** `scope:` frontmatter is not on the session's chain, and a pure predicate (`palinode.core.scope.chain_allows`) carries the visibility rule. Only explicit scope isolates — files without a `scope:` field behave exactly as before, in every mode (the ADR-009 §7 migration promise: "no scope = works as before"); the directory-inferred default stays reserved for the visibility/access layer (#108). `/list` rows gain a `scope` field (the explicit scope or `null`) so scoped setups can see why a file is or isn't selected; the `/list` HTTP contract is otherwise unchanged and never chain-filters — scoped selection is consumed by the upcoming `/context/prime` endpoint (slice 4). New `tests/test_scope_filtered_listing.py` (14 tests: predicate semantics incl. empty-chain and malformed-scope handling, helper filtering + `core_only` composition, `/list` regression).
- **Claim-level source anchors — the unsigned `claim_id` layer (#508; public #65 Q1).** A memory can now bind each claim it makes to the exact source span that justifies it: `palinode_save` (and REST `/save`, CLI `--claim TEXT::REF::QUOTE`, plugin) accept an optional `claims` list of `{claim_id?, text, source_id, span:{quote, quote_hash}, anchor_id?}` entries, persisted as plaintext frontmatter. `claim_id` is **content-addressed** — `sha256(memory_ref + normalized claim text)` truncated to 16 hex — derived on save when omitted and verified when supplied, so identical claim text in two memories gets two ids (no cross-memory aliasing) while identical claims within one memory dedup naturally; the claim text is stored alongside the id so the opaque `claim_id` stays resolvable to the claim it names. The `span` reuses the v0.9.0 `{quote, quote_hash}` source anchor **verbatim** (same normalization, same verifier): `quote_hash` stays the *integrity* half (does the cited text still match), `claim_id` adds the *addressing* half (a stable name for the claim→span binding) — composing with, not replacing, both file-level `fact:slug` identity and the `sources:` anchors (new optional frontmatter, absence-is-neutral, zero migration — the same discipline `sources`/`contradicts`/`backed_by` landed with). The read surface lands on blame, per the original public ask ("blame should answer *which source*, not just *when*"): `palinode_blame` with `claims=true`, `GET /blame/{path}?claims=true`, and `palinode blame --claims` resolve every claim to its cited span with live integrity status (`ok` / `anchor_tampered` / `source_drifted` / `source_missing`), a claim_id-still-matches-derivation check (catches renames/edits under a stored id), and whether the cited `source_id` is declared among the memory's `sources:` anchors. `palinode lint` gains an advisory `claim_anchor_issues` finding for bindings that no longer hold. The anchor shape is interop-aware toward yopedia's Phase-B anchor (`anchor_id` carried verbatim and nullable; `page` omitted for v1) pending coordination on public #65. Unsigned only — stable identifier + source-span pointer; no envelope, no signing (the attested form stays gated in #460 under ADR-016). Four-surface parity registered in `palinode/core/parity.py`; MCP schema golden fixture regenerated. New `palinode/core/claims.py` + `tests/test_claims_508.py` (42 tests: derivation, save round-trip + validation rejections, param-or-metadata resolution, blame resolution, lint, CLI flag) plus MCP schema/threading parity cases in `tests/test_mcp_parity.py`.
- **Sessions start smart — `palinode-session-start.sh` SessionStart hook for Claude Code (#261).** New `examples/hooks/palinode-session-start.sh` fires on Claude Code `SessionStart` (startup and `/clear` by default) and injects a bounded digest of your `core: true` memories into the fresh session as `additionalContext` — one `- [file] name — summary` line per memory (newest first, capped at 10 files / 4000 chars, tunable via `PALINODE_HOOK_INJECT_MAX_FILES` / `_MAX_CHARS`; `0` files = prime-only mode), prefixed with a deterministic reminder that recall goes through `palinode_search` / `palinode_read`. Standing context is present before the first prompt instead of depending on the agent remembering to search — the recall-fire phase of the memory loop is now deterministic on Claude Code, not instruction-hoped. The hook also POSTs `/context/prime` (forward-compatible server-side context warming: a harmless 404 until that endpoint ships, then it starts working with no re-install), supports token-protected deployments via `PALINODE_API_TOKEN`, and is fail-silent throughout — an unreachable API never blocks session start. `palinode init` now scaffolds it alongside the session-end hook and registers both in `.claude/settings.json` (idempotent; a pre-existing SessionEnd-only settings.json gains the SessionStart entry on re-run). New `tests/test_session_start_hook.py` (14 tests: prime POST, digest shape, source allowlist, fail-silent, bounds, bearer auth, and a byte-for-byte drift guard pinning the `palinode init` embedded copy to the canonical `examples/hooks/` script).

### Fixed

- **`palinode blame --claims` output no longer loses its bracketed labels to Rich markup (#262 follow-on to #508).** The claims-resolution text renders lines like `[ok] <claim_id>` and blame lines like `[git: 2026-…]`; Rich's `console.print` consumed the brackets as style tags, silently stripping the status labels from the terminal output. Both prints now pass `markup=False` (the new `palinode prime` command ships with the same guard).

## [0.9.2] — 2026-07-13

### Added

- **`docker compose up` — the one-command install (#613).** New `Dockerfile` + `docker-compose.yml` run the full stack in containers: API (loopback-only publish by default), watcher, bundled Ollama, and a one-shot `ollama-init` that pulls `bge-m3` (≈1.2 GB on first run, stated honestly — saves made before the pull finishes are keyword-searchable immediately and embed once the model is up). The memory dir is a **host bind mount** (`~/.palinode`, override with `PALINODE_DATA_DIR`) — files stay the source of truth and survive the containers. A host that already runs Ollama skips the bundled one: `OLLAMA_URL=http://host.docker.internal:11434 docker compose up palinode-api palinode-watcher` (the palinode services deliberately don't `depends_on` ollama, and `extra_hosts: host-gateway` makes the override work on Linux). The container entrypoint closes a first-run gap the bare install warns about: it `git init`s an empty data dir and sets a repo-local commit identity, so commit-on-save works out of the box. This doubles as the macOS/Windows service story — the README gains a **Running as a service** section (compose | systemd | launchd), including new `deploy/launchd/` LaunchAgent templates + README for venv-based macOS installs. The default deploy ships clean with **no Qdrant container** (resolves #376: the vector index lives in SQLite-vec inside `.palinode.db`; the Qdrant container in older internal deploys was a leftover no runtime path reads — the only Qdrant references in code are the one-time Mem0 *import*, which reads a user's existing Mem0/Qdrant as a migration source. A test now guards that Qdrant can't reappear in compose). New `tests/test_docker_compose.py` (13 checks across compose topology, entrypoint contract, Dockerfile, and launchd templates).

### Changed

- **README restructured for a cold reader — one ordered install path (#615).** The README had two competing getting-started sections — "Getting started in 60 seconds" (which presupposed Palinode was *already installed*) sat *above* the real first-timer "Quick Start", and **Requirements** (including the Ollama + bge-m3 dependency) sat at the very bottom, below Quick Start, Usage, Tools, Stack, and Configuration. A stranger hit the "already installed" path first and the requirements last. Restructured to the audit skeleton: **Requirements** (moved up, now with the "no Ollama → keyword-only mode" callout), then **Install** (one path: clone to `~/palinode-src` → venv → `pip install -e .` → point `PALINODE_DIR` at `~/.palinode` → `palinode doctor` as the "did it work?" gate, with the wrong-Python venv note inline), then **Connect your editor**, then **Daily use** (the demoted `palinode init` per-project scaffolding, retitled and moved below install). Pitch/architecture prose unchanged.

### Fixed

- **First save on a fully-cold host no longer blocks until the embed timeout (#619, completes #611).** Until an embed has succeeded in-process, `index_file` now runs one bounded `probe_embed` (~2 s, negative verdict cached 30 s) instead of letting every section pay the full embed timeout — the residual first-save stall #611 flagged as a follow-on. Deferred sections are written as **FTS-only rows**: chunks + BM25 index land immediately, no `chunks_vec` entry — which is exactly the missing-index signal the existing re-embed branch (#251 fix B) keys on, so rows converge to fully-embedded on the first pass after the embedder warms, with no new bookkeeping. This also makes the CLI's "saved and keyword-searchable now" note (#611) *true* — previously an embed failure skipped the chunk row entirely, so the memory wasn't BM25-findable until the watcher's retry succeeded — and it makes keyword-only installs (no Ollama at all) both fast (one cached probe per window, not a timeout per section) and immediately searchable. A proven-warm embed path skips the probe entirely — zero overhead in the healthy steady state. `store.upsert_chunks` treats an empty embedding as a deliberate FTS-only write (no vec attempt, no error log, `vec_ok` untouched). New `tests/test_cold_save_fast_return.py` (11 tests: gate logic + TTL cache, deferred FTS-only pass, warm-rerun convergence, no-downgrade of already-indexed rows, vector-less upsert, `has_embedded_ok` semantics) and a suite-wide conftest default pinning tests to the proven-warm path.
- **Cold/absent-Ollama first run no longer looks broken (#611).** On a fresh install where Ollama is up but `bge-m3` is unpulled or cold, Palinode reported healthy while nothing embedded — a confusing false-green. Four honesty fixes: (1) **`/status` gains `embed_functional`** — a real, bounded (~2 s), cached one-token embed probe (`OllamaClient.probe_embed`), distinct from `ollama_reachable` which only GETs the daemon and can't tell a cold model from a working one; on a cold host `ollama_reachable` is `true` but `embed_functional` is `false`, so monitors see the true keyword-only state. (2) **`palinode doctor` can no longer hang silently** — the diagnostics runner now enforces a per-check wall-clock budget (default 15 s) in a daemon thread, reports an over-budget check as a `warn` timeout and moves on, converts a check that *raises* into an `error` result instead of aborting the whole run, and supports streaming each result as it lands. (3) **First embed failure logs one plain line** — "embeddings unavailable → keyword-only (BM25) mode → `ollama pull bge-m3`", once per process, instead of only per-call WARNINGs. (4) **`palinode save` shows "embedding deferred"** — when the inline embed doesn't complete, the CLI now prints a yellow "saved and keyword-searchable now; semantic recall follows" note under the green Saved line instead of leaving the impression the save failed (the file is always persisted and git-committed before embedding). New `tests/test_first_run_ux.py`. *(Note: a fully-cold first save can still block until the embed timeout before the circuit breaker opens; making that path fast-return unconditionally is a follow-on.)*
- **Per-harness MCP install docs point the Claude Code CLI at the wrong config file (#612).** `docs/INSTALL-CLAUDE-CODE.md` told users to hand-edit `~/.claude/claude_desktop_config.json` to wire the Claude Code **CLI** — but that file belongs to the Claude **Desktop** app; the CLI reads `~/.claude.json` / project `.mcp.json`. The stdio and remote-HTTP sections and the troubleshooting step now use the canonical CLI commands (`claude mcp add palinode -- palinode-mcp`, `claude mcp add --transport http palinode <url>`, `claude mcp list`, `palinode mcp-config --stdio/--http/--diagnose`) instead of hand-printed JSON that drifts, and the README gains a single **Connect your editor** table that delegates to the CLI per harness. Deep per-harness detail stays in `docs/MCP-INSTALL-RECIPES.md`.
- **Documentation drift sweep — tool counts, versions, sizes, dead install ads (#614).** A newcomer's first ten minutes hit several trust-eroding inconsistencies, now reconciled to ground truth: the MCP tool count (stated as **25 / 21 / 17** across README, `INSTALL-CLAUDE-CODE.md`, and the plugin README) is unified to the real **27**; the plugin README's stale `v0.6.1` / "26 commands" become the current CLI (40+ commands) with a generic CHANGELOG link; "PyPI publish coming soon" is replaced with the real `pip install palinode` / `uvx palinode` (0.9.1 is on PyPI); the BGE-M3 download size is corrected from a contradictory `568MB`/`1.2 GB` pair to `≈1.2 GB`; the stray `Qdrant (Mem0, separate) 6333` row — an internal-system reference that doesn't belong to Palinode — is removed from the QUICKSTART ports table; and the plugin-marketplace handle is corrected to the public org (`palinode@phasespace-labs`). (Deferred to the README restructure: the single-canonical-tool-table refactor so other docs *link* rather than restate, the `palinode --version` log-noise quieting, and the `init_db` first-run one-truth harmonization.)
- **Memory-dir split-brain in the install docs + shipped config example (#610).** The README Quick Start exports `PALINODE_DIR=~/.palinode`, but the shipped `palinode.config.yaml.example` set `memory_dir: "~/palinode"` (no dot) — copy the config as instructed and the two fight: `PALINODE_DIR` wins for some paths while the stale `memory_dir` leaks into others, so files write to one directory while the DB attaches to another and search silently returns nothing (the README's own Diagnose section names this as the most common failure). The config example now **comments out `memory_dir`** so a copied config inherits `PALINODE_DIR` instead of overriding it, and the docs are unified on one convention: memory lives at `~/.palinode` (via `PALINODE_DIR`), code clones to `~/palinode-src` (never the memory dir — `docs/INSTALL-CLAUDE-CODE.md` previously cloned into `~/palinode`, colliding with where the plugin docs put memory). `docs/DEPLOYMENT-GUIDE.md` and `claude-plugin/README.md` no longer use the dotless `~/palinode` for the store. The `palinode doctor` split-brain guards this already covered (`multiple_palinode_dirs`, `db_path_under_memory_dir`, `config_drift`, `phantom_db`) are unchanged — this closes the docs/config half that was *creating* the condition.

## [0.9.1] — 2026-07-04

### Added

- **`palinode worktree-reconcile` — reclaim stale dead-PID-locked git worktrees (#448).** Claude Code (and similar agents) create isolated worktrees under `.claude/worktrees/` locked with the owning session's PID; when a session crashes the lock outlives the process, so the worktree is never reclaimed — it bloats the repo and pollutes file-watch/index globs (the Palinode watcher sees ghost branches). The new command reconciles them **safely**: a locked worktree is removed only when its lock PID is dead (`os.kill` → `ProcessLookupError`) **and** its tree is clean **and** its branch has an upstream (so nothing unpushed is lost — `git worktree remove` drops only the directory; branch + commits survive). Anything alive, dirty, or lacking an upstream is skipped with a stated reason. **Dry-run by default**; `--execute` unlocks + force-removes + prunes; `--json` for scripting. Additionally, `palinode init` now scaffolds three `permissions.allow` rules (`Bash(git worktree remove/unlock/prune:*)`) into `.claude/settings.json` so agents can run the cleanup without tripping the auto-mode permission classifier (merged idempotently on re-run). New `tests/test_worktree_reconcile.py` (real git + bare-remote fixtures across the dead/alive/dirty/no-upstream cases and the CLI dry-run/execute paths) and init allow-rule tests.
- **`palinode mcp-config` now warns *live* when Claude Desktop is running (#373).** Editing `claude_desktop_config.json` while the app is open loses the edit — Claude Desktop rewrites that file from memory on quit (and silently strips `url`-form entries). The diagnostic already carried an always-on static "quit first" note; it now also does a **live process check** (`claude_desktop_running()`, previously only wired into `mcp-smoke`) and escalates to a loud "⚠ Claude Desktop appears to be RUNNING right now" warning when the app is actually up — while a `None` ("couldn't tell") verdict stays quiet rather than crying wolf. This completes the running-process auto-detection deferred from the v0.8.13 #373 fix, wired into the command users actually run to configure Claude Desktop. The pipe-friendly `--http`/`--stdio` emit modes stay clean (warning is diagnose-only). New `TestClaudeDesktopLiveWarning` in `tests/test_mcp_config_diagnose.py`.
- **`llms-install.md` — agent-bootstrap install recipe (#271).** A repo-root file that coding agents (Cline, Cursor, Claude Code, …) read preferentially over the README when installing autonomously. Unlike the narrative README, it is a top-to-bottom runnable recipe with **prerequisite detection built in**: shell one-liners that print `OK`/`MISSING` for the Ollama daemon and the `bge-m3` model, each followed by the macOS/Linux install-and-branch step — so a clean machine without Ollama gets it configured instead of failing. Every service-start and MCP command uses the **absolute venv path** (`$VENV/bin/…`) to avoid the wrong-Python trap (a venv script resolving its deps against system Python, e.g. a spurious `httpcore missing`), and Step 5 has the agent substitute that absolute path into the `palinode mcp-config --stdio` block. Ends with a `palinode doctor` + `palinode_status` verification gate before declaring success, plus a troubleshooting table. Motivated by a Cline preflight that self-recovered from both friction points but shouldn't have had to.

### Fixed

- **Oversized streamed (chunked) request bodies now return 413, not 400 — and it's actually tested (#297).** The streaming body-size guard (`_BodySizeLimitMiddleware`, #286) aborts an over-limit body by raising from the wrapped ASGI `receive`, but Starlette's body parser caught that exception first and surfaced its own **400 "error parsing the body"** — so a chunked upload over the limit was rejected (good) but with the wrong, misleading status (the intended **413 Payload Too Large** only ever fired for a raw ASGI caller). The middleware now wraps `send` too: once the limit trips, it overrides the framework's error response with the correct 413 end-to-end. Surfaced by closing the test gap the 2026-05-01 smoke run flagged — `curl --data-binary @file` sets `Content-Length` and takes the header fast-path, so the streaming byte-counting path was never exercised. New tests in `tests/test_body_size_limit.py`: a deterministic middleware-level check that the oversized tail is **never read** once the limit is crossed (413 fires mid-stream), and an end-to-end **real uvicorn server + raw-socket `Transfer-Encoding: chunked`** upload asserting a genuine 413 (the shape the smoke test intended but couldn't send).
- **FTS5 external-content `chunks_fts` no longer orphans rows after delete/supersede (#439).** `chunks_fts` is declared `content=chunks`; the chunk-delete paths removed its rows with a bare `DELETE … WHERE rowid=…`, which on an external-content FTS5 table can leave the inverted-index tokens behind (`count(chunks_fts) > count(chunks)`), so BM25 keyword recall was silently wrong — "I saved it but it doesn't show up in search" — until an unrelated save happened to trigger `rebuild_fts()`. All three delete paths (`store.delete_file_chunks`, the `index_file` re-index prune, and the `upsert_chunks` FTS retry branch) now route through a single `store.fts5_delete_chunk()` helper that issues the sanctioned FTS5 `'delete'` command (re-deriving the row's tokens from its still-present column values), keeping `count(chunks) == count(chunks_fts)` without any rebuild. The `upsert_chunks` "never DELETE-first against an empty FTS5 table" guard is preserved. New `tests/test_fts5_lockstep_delete.py` asserts lockstep across both production delete paths with no `rebuild_fts()` call, plus a build-independent guard that the bare idiom can't return.
- **MCP HTTP transport now warns on a token-less `0.0.0.0` bind — parity with the API server (#253).** The streamable-HTTP MCP transport (`palinode-mcp` serving `/mcp/`, #217) defaults to binding `0.0.0.0`, which exposes the full tool surface (`palinode_save`/`palinode_search`/`palinode_read`/…) on every interface. The startup gate already **refuses** the dangerous explicit case (`PALINODE_MCP_BIND_INTENT=public` with no token), but the *default* bind — `0.0.0.0`, no token, no public intent — only printed `Bearer auth: disabled` and never named the network exposure, unlike the API server which logs a loud "accessible from any network" warning for the same posture (#253). `main_http()` now emits that same warning (pointing operators at `PALINODE_MCP_HTTP_HOST=127.0.0.1` for local-only, or `PALINODE_MCP_BIND_INTENT=public` + `PALINODE_API_TOKEN` for an intentional Tailscale-style deploy), and logs an INFO line when a token is configured. Behavior-only on the log surface — the bind decision and the hard refusal gate are unchanged. New tests in `tests/test_mcp_http_bearer_auth.py` assert the default bind warns, a `127.0.0.1` bind stays quiet, and a public-intent+token bind suppresses the warning.

### Changed

- **Stripped internal issue references from user-visible help/schema text (#597).** CLI `--help` strings and MCP tool schema descriptions carried private-repo issue numbers (e.g. `--harness … — #145`, `Advisory project-memory review (#366)`, `--contradicts` "Typed conflict link (#533)"), which are meaningless — or point at an unrelated issue — once the code is synced to the public repo. Those trailing `#NNN` annotations are removed from the surfaces a user actually reads (`palinode … --help` output across `session-end`/`save`/`init`/`review`/`rollback`/`mcp-smoke`/`mcp-config`, and the `palinode_review` MCP tool description; MCP schema golden fixture regenerated to match). Internal code comments and test docstrings keep their `#NNN` refs — they're legitimate private-repo traceability that only the sync operator sees, mirroring the existing scrub policy that permits ADR string refs in comments while blocking ADR `.md` files. A new guard, `tests/test_no_issue_refs_user_surface.py`, walks the live Click command tree and the MCP tool schemas and fails if a `#NNN` reappears in any help/description string, so the cleaned baseline can't silently regress on a future PR. The code-comment cleanup follows as a second pass (below); docstrings remain deferred (see #597).
- **Scrubbed private issue refs from all shipping-source code comments (#597).** The comment tail of #597: every `#NNN` issue reference in a Python **comment** across `palinode/` and `tests/` (376 refs in 84 files) was removed via a `tokenize`-based pass that only ever edits comment tokens — never code, strings, or docstrings — with contextual cleanup for the shapes refs appear in (trailing `(#NNN)`, `#NNN:` labels, `(#NNN word…)`, `ADR-010 / #NNN`, comma-lists). `ADR-` string refs are kept (permitted by the scrub policy), and enumerations like `# fix #1` / `ranks #2` are untouched (the pattern matches only 2–4-digit issue-shaped refs). This removes the recurring public-sync noise where the sync operator had to eyeball every ref for a leak. The `test_no_issue_refs_user_surface.py` guard is extended with a `tokenize` scan that holds the source-comment baseline at zero, so a `#NNN` can't creep back into a comment on a future PR. Behavior-unchanged — comments only.

## [0.9.0] — 2026-06-28

### Added

- **Periodic project-memory review — `palinode review [project]` (#366).** A first-class "step back and review the whole project's memory" pass. It **composes** the deterministic health signals (stale active files, long-unresolved `open_question`s #72, open `contradicts` links #533, orphans, missing descriptions, wiki drift) scoped to a project, and translates the findings into **proposed** corrective ops in the executor's vocabulary (`PROPOSE_ARCHIVE`/`PROPOSE_UPDATE`/`PROPOSE_SUPERSEDE`) — **advisory and read-only: it proposes, never applies** (mirroring #533's `PROPOSE_CONTRADICTS` discipline; `SUPERSEDE` stays the only winner-picking op). Project scoping reads the `project/<slug>` entity from frontmatter directly, so the pass is **deterministic and offline** (no embedder/DB dependency) and safe to run on a nightly/weekly cron; embedding-based near-duplicate detection stays the explicit `dedup-suggest` call (surfaced as a hint in the report). Lands on CLI (`palinode review [project] [--format json|text]`), MCP (`palinode_review`), and REST (`POST /review`) per ADR-010 parity (plugin-exempt like `lint`/`topic_coverage`/`consolidate`), registered in `palinode/core/parity.py`. New `palinode/core/review.py` (`run_review`) + `tests/test_review.py` (whole-store findings, project scoping incl. typed refs and empty scope, read-only guarantee, proposed-op mapping, API endpoint); MCP schema golden and API route-inventory fixtures regenerated for the new tool/route.

- **`palinode mcp-config` emits ready-to-paste transport config blocks — stdio → streamable-HTTP migration (#217).** The streamable-HTTP MCP endpoint (`palinode-mcp` serving `/mcp/` on port 6341) is already deployed; the remaining migration work is client-config emission + docs. `palinode mcp-config` gains `--http` and `--stdio` emit modes alongside the existing default diagnostic: `--http` prints a copy-pasteable `{ "type": "http", "url": "http://<palinode-host>:6341/mcp/" }` block (with `--host` / `--port` / `--url` overrides), `--stdio` prints the local `command: palinode-mcp` block. TTY-aware — piped output is the raw JSON block (redirect straight into a config file), interactive output adds guidance and a `claude mcp add` one-liner. For forward-compat with bearer-auth parity (#289), `--http --bearer <token>` adds an `Authorization` header. The command stays read-only (never writes a user config file). `docs/MCP-CONFIG-HOMES.md` documents the stdio-vs-streamable-HTTP transport forms, the migration rationale (warm BGE-M3 model, no per-session Python cold-start, no persistent SSH tunnel), and the Claude-Desktop-only-accepts-stdio caveat. New `TestEmitBuilders` / `TestEmitCommand` in `tests/test_mcp_config_diagnose.py` cover URL resolution, both block shapes, the bearer header, and the `--http`+`--stdio` conflict.
- **Mechanical untyped cross-linking — `cross_refs` (#73).** During indexing the watcher now scans a memory's body for deterministic mentions of *other* memory files and records the matches in an untyped `cross_refs` frontmatter list — the machine-generated complement to the authored `entities:` ↔ `[[wikilinks]]` pair (PROGRAM.md wiki-maintenance contract). Matching is conservative and whole-token/whole-phrase (case-insensitive): a candidate is matched by its full `category/slug` path ref, its slug (only when hyphenated or ≥ `min_token_len`), or its distinctive title (multi-word or ≥ `min_token_len`, excluding generic stopword titles), so short/generic names like `api` or a memory titled `Status` never produce false links — "untyped refs are always correct". Refs are directional (only the scanned file's outbound mentions; no back-references), self-references are excluded, and the pass is **idempotent**: the file is rewritten + committed through the mutation choke point (`git_tools.write_memory_file` / `commit_memory_file`) only when the computed `cross_refs` actually change, so the watcher re-processing its own write terminates after one pass (no write-amplification loop). Gated by `capture.cross_refs.enabled` (default on) with a `capture.cross_refs.min_token_len` floor (default 6). The new `palinode/core/cross_refs.py` holds the pure matchers (`build_registry` / `detect_refs`) and the file-mutating `update_file_cross_refs`; the watcher (`palinode/indexer/watcher.py`) calls it as a post-index hook. **Scope deconfliction:** #73 delivers only the mechanical *untyped* layer — typed relations (`contradicts` / `backed_by`) are owned by #533, which builds on this. New `tests/test_cross_refs.py` covers the matchers (full-ref / slug / title hits, short-slug + stopword-title skips, whole-token boundaries, sorting), registry self/skip-dir exclusion, and the orchestrator (write-on-mention, idempotency, stale-ref removal, disabled-config no-op, self-exclusion).
- **Epistemic markers — a memory declares what KIND of claim it makes (#72, ADR-018).** A new optional frontmatter field `epistemic: fact | inference | open_question` lets a memory state its epistemic weight, orthogonal to `type` and `status`: `fact` (directly observed/verified), `inference` (derived/extrapolated — lower trust; should carry a `backed_by` once #533 lands), or `open_question` (explicitly unresolved). Absence of the field is its own trust-neutral state — `unmarked` (no epistemic claim made), deliberately **not** equated with `fact`: for an audit-grade store, "nobody declared this" must not inherit the authority of "verified". `unmarked` is neither flagged by lint nor asserted as verified by downstream consumers; `fact` is an explicit, earned marker. Every memory predating the field is `unmarked` and byte-for-byte unaffected; the field is persisted only when a marker is set. Settable on save across **all four surfaces** (ADR-010 parity) — MCP `palinode_save` enum param, REST `SaveRequest.epistemic`, CLI `palinode save --epistemic`, and the OpenClaw plugin — with the vocabulary as a single source of truth in `palinode/core/parser.py` (`VALID_EPISTEMICS` / `DEFAULT_EPISTEMIC`). `unmarked` is not a settable value (reached only by omission); an unknown value is rejected at the `/save` surface with HTTP 400 whether it arrives via the first-class param or the free-form `metadata` dict (the explicit param wins, validated once). On recall, asserted markers are labelled in MCP search results and the `/ui` provenance panel renders a **Claim type** row (`unmarked` trust-neutral, `open_question` in warn styling); `palinode lint` reports `stale_open_questions` — an `open_question` older than the 90-day stale threshold wants resolution. The marker is **sticky** (like `update_policy`/`created_at`): it carries forward across a re-save of the same slug that omits it, so a `fact`/`inference`/`open_question` is never silently dropped back to `unmarked` — to change it the writer states the new value explicitly. Foundation for the typed contradiction/evidence-backing links (#533) and the advisory project-memory review (#366). New `tests/test_epistemic_markers.py` (round-trip, default-not-written, invalid-rejected via param and metadata, CLI threading, lint staleness) plus MCP schema + forwarding parity cases in `tests/test_mcp_parity.py`.
- **Typed contradiction + evidence-backing links — `contradicts` / `backed_by` (#533, G4).** Supersession already expresses *resolved* disagreement (one fact wins, the loser is struck through and logged to history); audit-grade provenance also needs the two relationships it can't represent. `palinode save` now accepts two first-class **plaintext** frontmatter lists of `category/slug` refs: `contradicts: [...]` ("these conflict, neither wins yet — surfaced for review") and `backed_by: [...]` ("this fact is supported by that source/fact"). Both land on all four surfaces per ADR-010 — MCP (`palinode_save` schema + body-forward), REST (`SaveRequest` on `POST /save`), CLI (repeatable `--contradicts` / `--backed-by`), plugin (`palinode_save` TypeBox schema) — and are registered as canonical params in `palinode/core/parity.py`. Malformed refs (traversal, absolute paths, empty/non-string) are rejected at the save surface with HTTP 400, resolved from param-or-`metadata` (param wins) so a tunneled ref is validated too. `contradicts` is **bidirectional**: declaring `contradicts: [B]` adds a best-effort reciprocal back-link into B's own list (idempotent, via the `git_tools` write/commit choke point; never raises, never blocks the save — a missing target is skipped). `palinode lint` reports unresolved conflicts as a new `open_contradictions` finding (any file carrying a non-empty `contradicts` list) on every surface. The consolidation executor gains a non-destructive `PROPOSE_CONTRADICTS` op that records a contradicts link **without picking a winner** — `SUPERSEDE` stays the only winner-picking operation, and the op is exempt from the `update_policy: replace` guard since recording a conflict forks nothing into history. Ships PLAINTEXT only (the signed attestation layer is out of scope per ADR-016 §4). Independent of #73's untyped `cross_refs` (PR #590, not yet in main) — `contradicts`/`backed_by` are their own keys, the typed layer over #73's mechanical layer. New `tests/test_typed_links.py` covers persist/round-trip on both keys, the seeded conflicting pair (reciprocal back-link), 400 on malformed refs, the lint finding, and executor propose-not-resolve.
- **Cross-surface parity inventory guard — surface→registry drift (#170).** The ADR-010 parity test already walked the registry and checked each surface (registry→surface), but that direction is blind to a *new* capability shipped on a surface and never registered — the test only iterates operations it already knows about. `tests/test_surface_parity.py` now enumerates the **live** capabilities of each surface (MCP `list_tools()`, the FastAPI `app.routes`, the Click command tree) and asserts every one is accounted for by exactly one of three buckets in `palinode/core/parity.py`: `REGISTRY` (a parity-bound memory op), `INVENTORY_INFRA` (framework/admin/observability surface — Swagger/Redoc/OpenAPI, the `/ui` inspector, liveness probes, DB-maintenance + importer endpoints; the surface-identifier form of `ADMIN_EXEMPT_OPERATIONS`), or `INVENTORY_BACKLOG` (a memory-semantic op that ships today but isn't yet promoted into the registry, each mapped to its tracking issue — the #170 implementation backlog). A live capability in none of the three fails the build; a stale bucket entry (renamed/removed capability) also fails, mirroring the `known_drift` hygiene rule. Adds `test_no_unregistered_capabilities`, `test_inventory_accounting_is_not_stale`, and `test_inventory_buckets_are_disjoint` (parametrized per surface), the `registered_capabilities()` helper, and documents the guard + the registration backlog in `docs/PARITY.md`. This lands the contract enforcement only; promoting each backlog op into the registry with canonical params stays tracked on #170.
- **Deployed version surfaced in status / health / doctor (#579).** `/status`, `/health`, and `/doctor` HTTP responses now carry a `version` field resolved from the single source of truth (`palinode.__version__` / `importlib.metadata`, the same value `palinode --version` reports) — no hardcoded literal. The MCP `palinode_status` tool renders a `Version:` line and `palinode_doctor` passes the field through; `palinode status` (text view) and `palinode doctor` (header) mirror it, honoring the all-four-interfaces parity convention. Lets an operator confirm which release is actually running — motivated by the v0.8.14/v0.8.15 confusion. New tests assert the field is present on each HTTP surface and surfaces through the MCP status/doctor tools.
- **CI builds and smoke-installs the wheel before release (#575).** New `.github/workflows/wheel-smoke.yml` job (`wheel-smoke`, Python 3.11 + 3.12) runs `python -m build`, installs only the resulting wheel into a fresh venv with no source tree on the path, then smokes `palinode --version` / `palinode --help` and the exact import chain that crashed the v0.8.14 wheel (`import palinode.api.server; import palinode.mcp; import palinode.cli`). This is the root-cause guard for the v0.8.14 incident: the existing CI jobs use editable installs, which add the whole working tree to `sys.path` and therefore can never detect a subpackage missing from `[tool.setuptools] packages` — only building and installing the wheel exercises the package list that actually ships. Fires on `pull_request` and on `push` to `feat/**` / `bugfix/**`.
- **`deploy/systemd/install.sh --system` installs system-scope units (#252).** The installer previously only wrote `--user` units to `~/.config/systemd/user/` under `default.target`. The production palinode host runs **system units** in `/etc/systemd/system/` as root under `multi-user.target`, so the installer could not reconcile it at all. `--system` now writes to `/etc/systemd/system/` (root-checked), renders `WantedBy=multi-user.target`, and manages units with `systemctl` (no `--user`); `--user` remains the default. `WantedBy` is templated via `SYSTEMD_WANTED_BY`, set from the scope. The three templates now order on `network-online.target` (correct for services that bind a socket and call Ollama at startup). README gains a user-vs-system comparison and a system-host reconciliation runbook.

### Changed

- **Logging conventions applied to the embed / save / git-persistence / config-discovery paths (#337).** The apply-phase follow-up to the `docs/logging.md` convention (shipped in v0.8.13): the four diagnostic-heavy paths where "the system did the wrong thing silently" historically cost the most debugging time now surface their failures at the right level with structured `key=value` fields. **Embed:** the Gemini embed path (`_embed_gemini`) was an unwrapped `httpx.post` whose HTTP/transport errors raised unlogged — they now emit a WARNING (`op`, `model`, `endpoint`, `outcome`) before re-raising; the embed-degrade WARNING and the preflight-skip line gained structured fields (skip promoted DEBUG→INFO so an inactive ctx guard is visible). **Save / indexer:** `index_file` swallowed a per-section embed miss into a bare `embed_failure` flag with no log — it now emits a per-section WARNING naming the file + `section_id` and one summary WARNING with `sections_failed`; an unreadable source file, a vec0 presence-check DB error, and a vec0 prune failure (which orphans vectors, unlike the FTS prune) are now logged; the inline-index and write-time-schedule failures carry `exc_info` + fields (write-time demoted ERROR→WARNING as a non-fatal opt-in path). **Git-persistence:** `git_tools.blame` / `rollback` / `push` folded git `returncode`s into returned strings that never reached the log — failures now log (push/blame/pre-push-commit/rollback-commit at WARNING, a failed rollback checkout at ERROR), and the save-path `git push` return code is inspected. **Config-discovery:** config-load and validation failures moved from `print`→stderr to the logger (WARNING / ERROR), and the two `except ValueError: pass` env-var parses (`PALINODE_API_PORT`, `PALINODE_DESCRIBE_TIMEOUT_SECONDS`) now WARNING with the rejected `var`/`value` instead of silently falling back to the default. Control flow is unchanged — these are observability-only edits; no log line carries raw user content or secrets. New tests in `tests/test_git_tools.py`, `tests/test_config_env_parse_logging.py`, `tests/test_embedder_logging.py`, and `tests/test_save_inline_index.py` cover the newly-logged failure paths.

### Fixed

- **Systemd API template no longer hardcodes `PALINODE_API_BIND_INTENT=public` (#252).** The `--system` reconciliation of the production host crash-looped the API: the template baked in `PALINODE_API_BIND_INTENT=public`, and the app *requires* `PALINODE_API_TOKEN` whenever bind-intent is `public` (value-based check), but a local deployment bound `0.0.0.0` without a token — so it hit `REFUSING TO START`. Bind-intent is now the `PALINODE_API_BIND_INTENT` installer variable, **empty by default** (the API starts and only logs the 0.0.0.0 warning, no token needed); set it to `public` only alongside a token to suppress the warning. Documented in `deploy/systemd/README.md`; new regression tests in `tests/test_deploy_systemd.py` assert the template isn't hardcoded public and that the empty default never renders as public.
- **`deploy/systemd/install.sh` can reconcile a renamed watcher unit (#252).** The installer hardcoded `palinode-watcher` as both the template basename and the installed unit name, so on a host whose watcher unit was hand-named `palinode-indexer` (the layout the production palinode host migrated to) re-running the installer wrote a fresh `palinode-watcher.service` *alongside* the live `palinode-indexer.service` — two watcher units instead of one reconciled unit. A new `WATCHER_UNIT_NAME` variable (default `palinode-watcher`) controls the installed unit filename; the `ExecStart` (`python -m palinode.indexer.watcher`) is unchanged. Documented in `deploy/systemd/README.md` with a reconciliation note, and covered by new tests in `tests/test_deploy_systemd.py`.

## [0.8.15] — 2026-06-24

### Fixed

- **Wheel packaging includes the split API router package.** v0.8.14's source tree was correct, but the wheel omitted `palinode.api.routers` — the package created by the #314 `api/server.py` router split was never added to `[tool.setuptools] packages`, so an installed `palinode` console command crashed importing `palinode.api.server`. `pyproject.toml` now lists `palinode.api.routers`, and a new regression test (`tests/test_package_discovery.py`) asserts every in-tree Python package directory (anything with an `__init__.py` under `palinode/`) is present in the wheel package list, so a future subpackage can't silently drop out of the build again.

## [0.8.14] — 2026-06-24

The memory-architecture release. Two themes land together. **The provenance wedge** opens with a read-only, loopback-only local UI (`/ui`, Phases 0+1 — dashboard, browse/search, diffs, compaction review, quality queues, per-fact provenance panel) and a source-citation capture path (`sources:` quote+hash anchors, #459) — the audit-grade-memory read surface, all plaintext, shipping ahead of any signed layer. **The ADR-015 write-semantics axis** lands the `update_policy` append/replace declaration (#431), TTL / auto-archive for ephemeral monitoring memories (#482), telemetry recall-exclusion (#398), incident-status lifecycle validation, and the deterministic-executor guards that stop consolidation from forking a living document (SUPERSEDE/ARCHIVE/RETRACT refused on `update_policy: replace`). The recall-feedback loop is made durable end-to-end — the #371 write-back is grounded into ADR-007 demand-decay importance (#86) and hardened against four adversarial defects (recall-stat pollution, re-index metadata wipe, RETRACT fork, metadata-bypass validation). Under the hood, `api/server.py` is fully decomposed into router modules (server is now pure assembly, #314) alongside ranker / op-parse / enrichment / `_shared` extractions, and **every memory-file mutation now routes through one atomic choke point with per-file commits** (#564/#565/#566/#567) — pure substrate consolidation through one auditable write path. Plus the formal executor-determinism spec (#312), an OpenAI-compat CHAT fallback chain (#464), `session_end(push=true)` one-call note-ship (#378), `init --skills` (#474), and a `fastapi<0.137` pin closing the routeless-API regression (#544).

### Added

- **MIT `LICENSE` file at repo root.** `pyproject.toml` and the README already declared MIT, but no `LICENSE` file backed the claim — so GitHub's repo-metadata sidebar showed no license. Adds the canonical MIT text (© 2026 Paul Kyle). Ships publicly (not a scrub-forbidden path).

- **Local read-only provenance UI — Phase 0 (`/ui`).** A server-rendered, loopback-only web view of memory health and per-fact provenance, mounted on the existing API (`palinode-api`) under `/ui` — no new service, no build step, no CDN (templates + CSS ship in-package, offline-first). Phase 0 ships two views: a **Dashboard** (`GET /ui`) summarising memory health (total memories, chunks, core count, stale/orphaned/no-description/contradiction counts, plus 7-day commit count and a recent-memory list) and a **Fact detail** view (`GET /ui/memory/{path}`) that renders a memory's markdown body and a vertical **provenance panel**. The dashboard's "memories" count is the on-disk markdown-file count from the same `lint` scan that produces the orphaned/stale/no-description counts (markdown is the source of truth), so the figures stay coherent regardless of index state; "chunks" stays the indexed-DB metric and an "unindexed — start the watcher" hint explains a fresh/empty index. The UI is a pure client of existing capabilities — it introduces no business logic the store/API doesn't already expose (status/lint/read/git lineage/recall stats). Memory bodies are rendered server-side with `markdown-it-py` (raw HTML disabled) and then sanitized with `nh3` (an XSS backstop — this is an audit tool rendering agent-generated content). The provenance panel shows what is verifiable today honestly — git lineage (the Saved commit), supersession (frontmatter `supersedes`), and retrieval stats (recall count) — with muted "not yet captured" placeholders for the attestation / identity / trusted-timestamp / source-span / contradiction / recall-session fields that the data does not carry yet. **Loopback-only:** `/ui` hard-refuses (HTTP 403) when the API is bound to a non-loopback address; it is unauthenticated and read-everything, so there is no safe public path in P0. **Read-only:** no mutations. The markdown-render + sanitize + provenance-panel helpers are factored as store-agnostic modules (`palinode/api/ui/render.py`, `palinode/api/ui/provenance.py`) so other consumers can reuse them. New deps: `jinja2`, `markdown-it-py`, `nh3`. New `tests/test_ui_provenance.py` (real SQLite + tmp_path) covers dashboard render, fact render, markdown `<script>` sanitization, the loopback refusal, and the helper units.

- **Local read-only provenance UI — Phase 1 (browse / search / diffs / compaction / quality).** Wires the four previously-inert sidebar nav items into working views on the existing `/ui` router (still read-only, loopback-only, no new service, no build step, reusing the Phase 0 design system). **Memory list** (`GET /ui/memory`) — every browsable memory on disk (file-sourced, so it stays coherent with the dashboard's file-based counts on an unindexed store) with type / core / freshness filters, each row linking to its fact-detail page. **Search** — a search box on the memory list (`GET /ui/memory?q=`) that runs the existing `search_api` in process (no new ranking logic) and degrades to a soft "search unavailable" banner instead of a 500 when the embedder is unreachable. **Diffs** (`GET /ui/diffs`) — recent memory changes from git, grouped by day. **Compaction review** (`GET /ui/compaction`) — the last consolidation passes, read from git history (commits whose subject marks them a compaction/nightly pass) plus the `-history.md` audit-trail siblings; it reads history rather than triggering consolidation. **Quality queues** (`GET /ui/quality`) — `lint` findings (stale, orphaned, no-description, contradictions) plus a new missing-extraction-metadata bucket, each item linking to its fact. A new read-only `git_tools.recent_commits(days, limit, message_prefix)` provides the repo-wide commit list (counterpart to the per-file `history`); the view-shaping helpers live in a store-agnostic `palinode/api/ui/views.py` so other consumers can reuse the list/search/diff/quality shaping. A single `is_browsable_memory` predicate (excludes `-history.md` consolidation siblings and the skip-dirs) is the source of truth every memory surface agrees on — the sidebar memory badge, the dashboard MEMORIES card, the memory list, and the Quality queues all filter through it, so a `-history.md` sibling can't inflate the count or get falsely flagged as needing attention. The Diffs and Compaction views scrub each commit's touched-file list to memory files only (an `is_memory_file` predicate dropping `.palinode.db`, its `-journal`/`-wal`/`-shm` sidecars, and anything under `logs/` — the `git add -A` known-issue stages these); a commit with zero memory files after scrubbing is dropped from the Diffs view. New `tests/test_ui_phase1.py` (real SQLite + tmp_path) covers each view rendering seeded data, search hits + graceful degradation, the `-history.md`-not-counted/not-flagged coherence, DB/log scrubbing in diffs+compaction, and the helper units.

- **Source-citation capture path — `sources:` quote anchors (#459).** Completes the capture half of the source-citation feature (the verifier, `palinode.core.quote_verify`, landed earlier). Saves can now carry an optional `sources:` list of `{ref, quote, quote_hash}` anchors — each pins a memory to the exact passage it cites in another file. Exposed across all four surfaces with ADR-010 parity: `sources` on the `/save` API (`SaveRequest`), the `palinode_save` MCP tool (array-of-objects schema), the OpenClaw plugin (TypeBox), and `palinode save --cite 'REF::QUOTE'` on the CLI (repeatable; split on the first `::`). On save the `quote_hash` is auto-computed from the normalized quote when omitted, or validated against the quote when supplied — a stored hash that doesn't match its quote is an inconsistent anchor and is rejected (HTTP 400), as is any malformed entry (non-list, missing/empty `ref` or `quote`). Frontmatter stays clean when no anchors are given. The existing verifier is now wired into **`lint`** (`run_lint_pass` → `source_anchor_issues`, surfaced on the API `/lint` route and the CLI `palinode lint` report): each file's anchors are checked for drifted / source-missing / tampered status, a clean no-op for files with no `sources:`. `palinode/core/parser.py` gains a typed `parse_sources` accessor. New `tests/test_source_capture_g1.py` (real SQLite + tmp_path) plus three new plugin parity assertions (`npm test`).

- **Config-driven MCP tool advertisement surface (#499).** `tool_surface` / `PALINODE_MCP_SURFACE={core,full}` now controls which MCP tools `list_tools()` advertises. The default remains `full` for upgrade compatibility; `core` advertises the hot-path subset while dispatch capability remains unchanged.

- **Formal consolidation executor determinism spec (#312).** Added `docs/EXECUTOR-SPEC.md` as the public behavioral contract for `apply_operations`: operation preconditions/postconditions for KEEP, UPDATE, MERGE, SUPERSEDE, ARCHIVE, and RETRACT; ordering and idempotency rules; malformed-op, replace-policy, and nightly-merge rejection behavior; history preservation; atomic write semantics; and the current divergence from ADR-016's actor-class registry notes. This is the test oracle for #311 and the reference contract for future ports/integrations.

- **`session_end` can ship its own note in one call — `push` parameter (#378).** `palinode_session_end` / `POST /session-end` / `palinode session-end --push/--no-push` / the `palinode_session_end` MCP tool now accept an optional `push` (bool): `true` pushes the memory repo immediately after committing the session note, `false` suppresses the push even when `auto_push` is on, and omitted defers to `config.git.auto_push` (the legacy default, off — so existing callers are unchanged). The `/session-end` response gains `committed` and `pushed` booleans so a caller can report "saved + pushed" versus "saved — note committed locally but NOT pushed" honestly. Because `git push` is repo-wide, a single `session_end(push=true)` also ships any earlier same-session `/save` commits. This turns the `/wrap` note-ship from a forgettable trailing prose step into a structural property of the tool (see Changed). ADR-010 parity across API / MCP / CLI; plugin parity not required (`session_end` is not a plugin surface). New tests in `tests/test_session_end.py` cover the push decision matrix (param-true / default-off / param-none-honors-auto_push / param-false-overrides) and honest failure reporting.

- **TTL / auto-archive for ephemeral monitoring memories (ADR-015 §2.3, #482).** Completes the deterministic-monitor memory axis. A memory can now carry an expiry via `metadata.ttl` (a duration — seconds or `<N>{s,m,h,d,w}` — resolved to an absolute `expires_at` at save time) or an explicit `expires_at` ISO-8601 timestamp; a malformed value is rejected (HTTP 400). A new deterministic, idempotent **`archive-expired` sweep** flips every memory whose `expires_at` has passed to `status: archived`, so it ages out of default recall while staying on disk + in git for audit — leveraging #485's archived-status recall-suppression. Because a frontmatter-only status change doesn't move the body content-hash that `index_file` keys its fast path on, the sweep also calls the new `store.set_status_for_path()` to push the status into the chunk index directly (no body re-embed). Exposed with ADR-010 parity across the maintenance-op surfaces — CLI `palinode archive-expired [--dry-run]`, `POST /archive-expired`, and the `palinode_archive_expired` MCP tool (plugin-exempt, mirroring `consolidate`); intended for cron / the monitor harness. `daily/` notes are exempt; the sweep is idempotent (already-archived files are skipped). New `tests/test_ttl_archive_482.py` (real SQLite + tmp_path). The secondary `source:<probe>-deterministic` provenance hint (ADR-015 §2.3) is deferred to a follow-up.

- **Human-assigned memory priority (#259).** Saves can now carry optional `priority: 1..5` frontmatter, exposed across the API, CLI (`--importance N`, `--important`, `--critical`), and MCP surfaces (plugin parity tracked in #480). Missing priority is normal (`3`), `min_priority` filters search results after fetch, and hybrid ranking gets only a small bounded additive nudge (`_PRIORITY_RANK_WEIGHT`) so relevance remains dominant. The existing ADR-007 `chunks.importance` demand-decay float remains system-assigned and unchanged.

- **`palinode mcp-smoke claude-desktop` warns when Claude Desktop is running (#373).** Completes the code half of #373 (the docs half — the quit-before-editing warning in `docs/MCP-CONFIG-HOMES.md` and `palinode mcp-config --diagnose` — shipped in #435). Claude Desktop holds `claude_desktop_config.json` in memory and rewrites it on quit, silently clobbering any edit made while it runs (and stripping `url`-form MCP entries). A new best-effort `claude_desktop_running()` probe (argv-form `pgrep`/`tasklist`, no new dependency) matches the platform *application* — the macOS `Claude.app` bundle path, the Windows `Claude.exe` image — so it can never false-positive on the Claude **Code** CLI or a `claude` shell alias. When `palinode mcp-smoke claude-desktop` is run and the app is detected live, it prints a loud "quit before editing — edits get overwritten on quit; recovery order quit → edit → relaunch" warning to stderr (so a piped runbook stays clean). Detection is conservative: an undetermined result (unknown platform, probe missing/errored) stays silent rather than crying wolf. New `TestClaudeDesktopRunning` / `TestClaudeDesktopWarning` in `tests/test_cli_mcp_smoke.py` cover the returncode→`bool|None` mapping and that the warning fires only for `claude-desktop` when running is `True`.

- **`palinode init --skills {none|project|personal|both}` — install /save /ps /wrap as Claude Code *skills* (#474).** Current Claude Code merged user-scope commands into skills and no longer searches `~/.claude/commands/`, so a project-scope `/wrap` was only available in the inited repo. `--skills personal` installs the session commands to `~/.claude/skills/` so `/wrap` is typeable in **every** project; `project` writes `.claude/skills/<name>/SKILL.md`; `both` does both. Default `none` keeps existing behaviour unchanged (the legacy `.claude/commands/` scaffold under `--slash` is untouched). The skill bodies render from the same `*_COMMAND_BODY` constants as the slash commands (single source — they can't drift), so `/wrap` carries the push-twice ordering (#465). Non-destructive: existing skills are skipped without `--force`. New `tests/test_init_skills.py`.

- **OpenAI-compat primary + fallback chain for the CHAT role (auto-description / auto-summary) (#464).** The per-memory description (`_generate_description`) and summary (`_generate_summary`) paths gain a configurable model ladder. **(1) Primary protocol** — a new `auto_summary.api` selector: `"ollama"` (default, Ollama-native `/api/generate` — unchanged) or `"openai"`, which drives the primary through an OpenAI-compatible `/v1/chat/completions` endpoint at `auto_summary.ollama_url` (LM Studio / vLLM / a shim — e.g. an MLX qwen served by LM Studio on a Mac Studio). **(2) Fallback chain** — `auto_summary.llm_fallbacks: list[{model, url}]` (mirrors `consolidation.llm_fallbacks`; **empty default = zero behavior change**), each an OpenAI-compat endpoint, walked in order on primary failure. With `api: "ollama"` the chain fires on a brownout (`OllamaTimeout` / `OllamaCircuitOpen`); with `api: "openai"` it fires on **any** primary failure (a remote primary's connect/HTTP drop is exactly what backups cover) and also when the primary returns empty/garbage. **(3) Egress cap** — `auto_summary.llm_fallback_max_per_run` (default 10; `0` = unlimited) bounds how many deferred files may escalate to the chain (esp. its Sonnet link) in a single backfill walk. Reuses the existing `OllamaClient.chat_completions(..., base_url=...)` plumbing (nothing new in the client); the `generate()`→`chat_completions()` shape gap is bridged by wrapping the prompt as a single user message. Because both enrichment functions are reached **only** from the watcher-driven `/generate-summaries` backfill post-#405 — never the `/save` hot path — the whole ladder is structurally batched to the watcher cadence and `/save` latency is untouched whether the primary is healthy or down (no inline per-save egress). Example deployment ladder: Mac Studio MLX `qwen3-coder` primary → local vLLM `qwen-coder` → Sonnet shim. New `tests/test_chat_fallback.py` covers the OpenAI-compat primary (used / down-cascades / empty-cascades), the fallback walk + first-success-wins, description & summary cascade on any primary failure, the no-fallback and budget-exhausted deferral paths, and the per-run budget reset.

- **`update_policy` write-semantics axis (ADR-015 §2.1, #431 / #430 / #398).** A new optional save parameter and sticky frontmatter field, orthogonal to `type`, with two values: `append` (default — today's episodic behaviour) and `replace` (the memory is a living/current-state document). Exposed across all four surfaces with ADR-010 parity: `update_policy` on the `/save` API (`SaveRequest`), the `palinode_save` MCP tool (enum), and `palinode save --update-policy {append,replace}` on the CLI (threaded through `cli/_api.py`). It is persisted as **sticky frontmatter** so the file declares its own regime — the explicit param wins, otherwise a save that omits it inherits the value the file already carries; a save that never declares a policy writes no `update_policy` field at all. An unknown value is rejected (HTTP 400). **`append`'s default clobber behaviour is unchanged** — a same-slug save still overwrites in place (post-PR-A, preserving `created_at`); the §2.6 "append guards accidental clobbers" idea is explicitly **deferred** to a separate decision and is *not* part of this change. `update_policy` is a *declaration* that drives the consolidation contract (see Changed) and the future ledger substrate, not a new clobber-guard. New `tests/test_update_policy_axis.py` (real SQLite + tmp_path) covers round-trip + sticky carry-forward + param-overrides-sticky, the critical append-default-unchanged regression guard, CLI body parity, and `status` validation.

- **Telemetry recall-exclusion (ADR-015 §2.3, #398).** Memories carrying `metadata.kind: telemetry` in frontmatter (machine/monitor writes — e.g. deterministic monitoring probes) are now **hard-excluded** from default semantic recall (ADR-015 §6 Q3: hard-exclude, not down-rank) so monitoring churn no longer pollutes human recall. The filter lives in the shared store layer (`store.search` / `store.search_fts` / `store.list_recent`, inherited by `store.search_hybrid`) so every surface — API, MCP, CLI, plugin — inherits it (ADR-010 parity), the same pattern #371 used. Telemetry remains retrievable on demand via an explicit override: `include_telemetry: true` on the `/search` API, the `include_telemetry` MCP search arg, and `--include-telemetry` on the CLI. New `tests/test_telemetry_recall_exclusion.py` (real SQLite + tmp_path) covers default exclusion across vector/hybrid/FTS/recency, the explicit-override include path, a non-telemetry regression guard, and the end-to-end `/search` override.

- **Recall-write health check in `palinode doctor` (#371).** A new `fast`-tagged check, `recall_write_health`, reads `MAX(recall_count)` and the count of recalled rows directly from the `chunks` table. It reports **"recall metadata is being written"** when the loop is live, and **fails** ("loop appears severed") when chunks are indexed but `MAX(recall_count)=0` with zero rows ever recalled — exactly the production state the 2026-05-29 audit surfaced. Passes cleanly on an empty DB (nothing to recall). Remediation points the operator at running a search and re-checking.

- **Source-quote integrity primitive (`palinode.core.quote_verify`, #459 / public #65 Q2).** The deterministic, offline core of the quote-drift check requested upstream: `normalize_quote` / `quote_hash` (smart-punctuation + whitespace folding for stable hashing), `verify_quote` (pure — distinguishes an internally-tampered anchor from a drifted source), and `verify_memory_sources` (verifies a file's proposed `sources:` anchors, a clean no-op when none are present). Intentionally a plain integrity check — no cryptographic signing or attestation — so it has no dependency on the separate memory-attestation work. The frontmatter capture schema and the `doctor`/`lint` surface are outside this change; this lands the verifier mechanism with full unit coverage (`tests/test_quote_verify.py`).

- **`update_policy` + `include_telemetry` as first-class plugin args (ADR-015 §5 parity, #480).** The OpenClaw plugin (`plugin/index.ts`) now exposes `update_policy` on `palinode_save` (enum `append`/`replace`, TypeBox `Union[Literal]`) and `include_telemetry` on `palinode_search` (boolean), forwarding both as top-level fields in the API request body. Also closes pre-existing parity gaps for `priority` (save) and `min_priority` (search). The parity-registry test (`npm test`) gains six new assertions: schema-declaration checks, enum shape checks, and fetch-intercept threading checks for both params.

- **`palinode init` SessionEnd floor hook gains three robustness gates (#378 floor/ceiling convergence).** The canonical session-end capture hook (`HOOK_SCRIPT` in `palinode/cli/init.py`, scaffolded by `palinode init`) folds in the gates the #471 prototype proved out, so the floor capture shipped to every user is no longer a thin best-effort POST: **(1) skip-if-`/wrap`-ran** — if the transcript already holds a `palinode_session_end` tool call, the agent-authored "ceiling" capture is strictly richer than the deterministic floor, so the hook skips rather than writing a redundant duplicate (override with `PALINODE_HOOK_FORCE=1`); **(2) dry-run** — `PALINODE_HOOK_DRYRUN=1` prints the payload it would POST and writes nothing, for verifying hook wiring without touching the API; **(3) fallback log** — `curl -f` now fails on HTTP ≥400 too, and on any POST failure the payload is appended to `.claude/session-floor-fallback.jsonl` so a dropped capture is recoverable instead of lost. Always exits 0 (a floor-capture failure must never block session exit). New end-to-end gate tests in `tests/test_cli_init.py` run the rendered script under a stubbed `curl`/PATH. The local development `session-end-floor.sh` hook keeps its extra transcript-derived summary and CLI path, with a header documenting the convergence.

- **Logging convention doc (`docs/logging.md`, #337 Phase 2).** A short, prescriptive standard for log levels (pick by the reader's required action, not author sentiment — a caught failure is never INFO; a silently-handled failure still gets one line), mandatory `key=value` structured fields per event class (model call / indexing failure / git op / config resolution), the inventory of failure modes that must surface to operators (defaults-loaded, degraded model call, non-zero subprocess, partial index write, skipped startup gate), and rate-limiting rules (startup-once not per-request; summaries over streams). Future logging fixes cite it; the scoped Phase-1 audit of the embed / save / git-persistence / config-discovery paths that grounds it lives internally (53 sites, dispositions, Phase-3 sequencing). Doc-only — no behavior change.

- **Docs: Claude Code `auto`-permission-mode troubleshooting for `/wrap` / `/save` / `palinode_push` denials.** `docs/INSTALL-CLAUDE-CODE.md` gains a Troubleshooting entry explaining that in `auto` permission mode the remote-write MCP tools (`palinode_push`, `palinode_session_end`) can be denied by the permission classifier as un-allowlisted network egress — even on a user-invoked `/wrap`. Documents the fix (add `mcp__palinode__palinode_push` / `_session_end` / `_save` / `_consolidate` to `permissions.allow`, global vs. project scope, `mcp__<server>__<tool>` naming) and the by-design caveat that an agent cannot add these allowlist rules to `settings.json` itself.

### Changed

- **README repositioned to lead with audit-grade / git-native provenance.** The headline moves from "memory substrate for AI agents" to "audit-grade memory for AI coding agents — every fact you can `blame`, `diff`, `rollback`." Framing only; leads with provenance that already ships today (git lineage), no behavior change and no claim about not-yet-built capture (source-spans, extraction metadata).
- **Single memory-file mutation choke point (#564).** Every path that mutates a memory file now routes its write through one atomic primitive, `git_tools.write_memory_file(path, content)` (temp + fsync + rename, crash-safe), and its commit through `git_tools.commit_memory_file` / `commit_memory_files` (explicit-file staging). Migrated the formerly-scattered mechanisms onto them: the `/save` body write, the summary/description injectors, the consolidation executor's atomic write, ttl-archive, the consolidation runner's project/decision/status writes, the prompt-activate toggle, the openclaw/mem0/vault migration writers, the ingest pipeline, and the Obsidian wiki-footer sync. Pure substrate consolidation, no behaviour change — concentrating writes and commits in one module gives the project one auditable path for memory mutations. The executor's `_atomic_write_text` is retained as a thin local alias delegating to the choke point.
- **Single op-parse/normalize module for consolidation (#555).** "Is this a well-formed op?" was answered defensively in four places, each re-deriving the `op`/`operation` and `reason`/`rationale` aliases and the `isinstance`/nested-list defense: `runner._consolidate_project` (extract + `json_repair` + filter), `executor.apply_operations` (`op.get("op","KEEP").upper()`), `runner._proposed_changes`, and `write_time._translate_ops`. These now share `palinode/consolidation/op_parse.py` — `parse_operations(raw_text)` (a faithful extraction of the runner JSON-array parse + repair + filter, behaviour-preserving) plus canonical `op_kind(op)` / `op_reason(op)` accessors. A free win falls out: because `op_kind` coerces with `str()` before `.upper()`, a non-string `op` value no longer crashes on `.upper()` — it's stringified, matches no op type, and is skipped, closing one of the #311 executor validation gaps (its previously-`xfail`'d test in `test_executor_ops_coverage` is now a real pass). New `tests/test_op_parse.py`. Pairs with #554: the proposer's output is now the parser's input.
- **Injectable planning seam for consolidation (#554).** The model call and `executor.apply_operations` met inline, so the only way to test the runner→executor path was to mock `_consolidate_project` wholesale — skipping the real fact-extraction, prompt-building, JSON parse, operation application, and git commit. `_consolidate_project` / `_check_contradictions` now take an injectable `llm_fn` (`(system_prompt, user_prompt) -> (response_text, model_used)`, default = the live `_call_llm_with_fallback`), and `run_consolidation` / `run_nightly` thread it through. A fake adapter returning canned op-JSON drives the whole real pipeline. The model caller stays in `runner` (not relocated to a separate module) so the `runner.get_ollama_client` patch seam that `test_fallback` relies on is undisturbed. Behaviour unchanged; new `tests/test_proposer_seam.py` covers inject→real-parse, the no-facts short-circuit (model never called), and a full `run_consolidation`→executor apply with a fake model (no wholesale mock).
- **Hybrid-search ranking pipeline extracted into a pure `ranker` module (#553).** `store.search_hybrid` was a ~190-line method with seven scoring stages (RRF fusion → demand-decay re-rank → human-priority nudge → ambient-context boost → daily penalty → per-file dedup → threshold/date) inlined between the DB retrievals and the recall/freshness write-back, so a ranker-tuning change could only be exercised through the full hybrid path against a real SQLite + monkeypatched config globals. The scoring pipeline now lives in `palinode/core/ranker.py` as a pure `rank_hybrid(vec_results, fts_results, …)` that touches no database, filesystem, or network — `search_hybrid` stays the orchestrator (two retrievals, resolving `context_files` from the entity index, then `check_freshness` + `record_recall` on the ranked output). The decay/predicate helpers (`effective_importance`, `score_with_decay`, `_is_daily_file`, `_priority_value`) moved with it and are re-exported from `store` so `store.effective_importance` / `store._is_daily_file` keep resolving. The `_PRIORITY_RANK_WEIGHT` knob stays on `store` (passed into the ranker) so `patch.object(store, "_PRIORITY_RANK_WEIGHT", …)` still tunes ordering. Behaviour is unchanged (the end-to-end priority/decay/dedup tests pass untouched); new `tests/test_ranker.py` exercises RRF fusion, threshold, top_k, dedup, context boost, daily penalty, and the date window directly on plain dicts. Also drops a now-dead `import math` from `store.py`.
- **`palinode/api/routers/_shared.py` resolved into focused modules (#556, #314 follow-up).** The 742-line `_shared.py` grab-bag — which had no interface of its own (routers imported individual private helpers à la carte) — is split into five cohesive modules under `palinode/api/`: `path_safety.py` (memory-path resolution + traversal/symlink guards, #284), `rate_limit.py` (the per-IP request gate + request-size cap), `memory_write.py` (save-path entity/slug/wiki-footer/source normalization + the description-eligibility predicate), `search_helpers.py` (date/type/priority filters, snippet windowing, similarity + over-fetch rerank + session-end dedup), and `_util.py` (the genuinely cross-cutting leftovers: sanitized-500, UTC clock, CWD→slug, retrieval logger, reindex/auto-summary state). The two byte-identical cosine implementations (`_cosine` / `_cosine_similarity`) are collapsed to one with a back-compat alias. All ~10 router/UI importers are repointed to the new modules and `_shared.py` is deleted; every name stays importable from `palinode.api.server` via repointed re-exports, so existing `from palinode.api.server import _X` call sites (and tests) are unchanged. No public route or behavior change.
- **`palinode/api/server.py` split into router modules (#314).** Ten routes (`/list`, `/save`, `/session-end`, `/generate-summaries`, `/search`, `/search-associative`, `/dedup-suggest`, `/orphan-repair`, `/cluster-neighbors`, `/topic-coverage`) and their Pydantic models / helper functions are extracted into `palinode/api/routers/memory.py`, `palinode/api/routers/search.py`, and `palinode/api/routers/_shared.py`. The public route surface is unchanged; all symbols remain importable from `palinode.api.server` via re-exports.

- **`palinode/api/server.py` router split continued (#314).** Trigger, consolidation, and git/history routes and their request models are extracted into `palinode/api/routers/triggers.py`, `palinode/api/routers/consolidation.py`, and `palinode/api/routers/git_history.py`. The public route surface is unchanged; all moved symbols remain importable from `palinode.api.server` via re-exports.

- **Auto-summary/description enrichment de-duplicated into one module (#552, #314 follow-up).** The watcher-driven auto-description / auto-summary pipeline (`_generate_description`, `_generate_summary`, the CHAT primary/fallback one-liner helpers, `_clean_llm_oneliner`, `_inject_summary` / `_inject_description`, the `_DESCRIPTION_DEFERRED` sentinel, and the `_fallback_state` egress budget) existed as **byte-identical copies** in both `palinode/api/server.py` and `palinode/api/routers/_shared.py` after the #314 split — and the live `/generate-summaries` backfill straddled both (it reached the injectors via `_shared` and the generators via the server module). Both copies are collapsed into a single `palinode/api/enrichment.py`; `server.py` and `_shared.py` now re-export from it (≈800 lines of duplicated logic removed). Behavior is unchanged and the compat surface is preserved: `palinode.api.server._generate_description` / `_generate_summary` stay monkeypatchable (the backfill looks them up late via the server module), and `_DESCRIPTION_DEFERRED` / `_fallback_state` are the same objects across all three modules (identity comparison + in-place budget mutation both hold). The client-factory seam tests reach (`get_ollama_client`) moved with the code, so those patch targets are retargeted to `palinode.api.enrichment`. No public route or surface change.

- **`palinode/api/server.py` router split finished — server is now pure assembly (#314 stage 3/3, #512).** The final route handlers move out of `server.py` into `palinode/api/routers/health.py` (`/status`, `/health`, `/health/watcher`, `/health/auto-summary`, `/doctor`), `palinode/api/routers/maintenance.py` (`/ingest`, `/ingest-url`, `/rebuild-fts`, `/reindex`, `/lint`, `/entities*`, `/depends*`, `/migrate/*`), and `palinode/api/routers/session.py` (`/session-end`, `/prompts*`); `/read` and the reindex/auto-summary state dicts move alongside their handlers (`/read` → `routers/memory.py`; state → `routers/_shared.py`). `server.py` now contains zero `@app` route decorators — only the app factory, middleware install (order unchanged), `lifespan`, `include_router` × 8, module-level config/state, `main()`, and the re-export block that keeps `palinode.api.server` the public import namespace. The public route surface is byte-for-byte unchanged (golden inventory test green, unmodified).

- **MCP input-schema parameter descriptions slimmed without changing the tool contract (#499).** `palinode.mcp.list_tools()` now keeps routing-relevant semantics byte-identical while stripping issue/ADR citations and tightening rare power-user parameter descriptions. A new golden semantics test guards tool names, tool descriptions, required arrays, parameter names, and enum values, while a report-only schema-size test prints the review token surface.

- **Slash-command canonical source consolidated to the `palinode init` constants; this repo stops committing its own `.claude/commands/{wrap,save,ps}.md` (#378 / #474, ADR-011 update).** The repo kept committed copies of `/wrap`, `/save`, `/ps` *and* installed the same three as personal/project skills via `palinode init --skills` (#474), so every inited repo showed each command twice and the two copies drifted (the committed `/wrap` lagged the skill on the `push: true` change). Resolved by making the `*_COMMAND_BODY` constants in `palinode/cli/init.py` the **single source of truth** — they render into whichever surface a consumer installs (skills via `--skills`, or the legacy `.claude/commands/*.md` via `--slash`) — and removing the repo's own committed `.claude/commands/{wrap,save,ps}.md`. ADR-011 ("Deterministic Slash Commands") gains a dated update note: the determinism *decision* is unchanged, but the contract and its "This command is deterministic." footer now attach to the constants (enforced by `tests/test_cli_init.py` + `tests/test_wrap_push.py`), not to checked-in example files. `palinode init`'s scaffolding behavior is unchanged — it still emits the commands/skills into target projects. Docstrings/READMEs that pointed at `.claude/commands/*.md` are repointed to the constants. `tests/test_wrap_push.py` is refactored to assert the #353/#378 push contract against `WRAP_COMMAND_BODY` rather than a checked-in file.

- **Auto-description / auto-summary prompts tuned for faithfulness (follow-up to #464).** Grounded in a 10-memory blind A/B (Sonnet 4.6 vs qwen3-coder vs qwen3.6) that surfaced three recurring qwen failure modes on one-liners: (a) describing a *plan/proposal* as finished work, (b) mid-clause truncation, (c) over-narrowing to one detail. Both CHAT-role prompts (`_generate_description`, `_generate_summary`) now add "Be specific and concrete", an explicit "if the note is a plan or proposal, describe it as such rather than as finished work" instruction, a "ONE complete sentence … never cut off mid-word" framing, a lower 130-char description target (leaves headroom under the 150-char hard clip, reducing `…` truncations), and bans the "The user…" opener. Validated on the local qwen3-coder primary: plan-vs-done framing and truncation both improved with specifics preserved (an earlier "capture the overall scope" variant was rejected for over-abstracting people/spec notes). Prompt-text-only change — no API/behavior surface, no test pins the wording.

- **Demand-decay `importance`: grounded reinforcement + decay-on-read (ADR-007 §3.3/§3.4/§6, #86).** The #371 recall write-back is refined into ADR-007's *durable-demand* signal, grounded in 31 days of production retrieval telemetry. Four behavior changes: **(1) explicit-only gate** — only `mode == "explicit"` recalls nudge `importance`; passive/ambient/session-start priming (ADR-008/#358) does not (the memory was *offered*, not *sought*). `recall_count`/`last_recalled` still update on every hit (raw frequency/recency). `mode`/`session_id` now thread from `/search` (`SearchRequest`) → `store.search`/`store.search_hybrid` → `store.record_recall`; existing callers default to `explicit`, so behavior is unchanged until an ambient caller sets `mode="passive"` (the gate is built load-bearing for that path — see the STEP-0 finding in #86). **(2) session-deduplication** — `importance` is nudged at most once per `(chunk, session_id)`, recorded in a new `recall_nudges` table (`INSERT OR IGNORE` membership test); two hits on the same memory in one session = one reinforcement, but `recall_count` stays raw. **(3) exponential-approach reinforcement** — replaces the additive `+0.01` nudge with `importance ← importance + (cap − importance)·α` (α = 0.08), smooth and self-limiting; a median-2-demand memory lands ≈0.57, a p90-26-demand memory ≈0.90, saturating at the cap. **(4) decay-on-read at rank time** — when the decay ranker is enabled, ordering uses an *effective* importance `eff = base + (importance − base)·exp(−Δt/τ)` (τ = 14 d), **floored at base** so cold memories are never demoted below neutral; `eff` enters as a *bounded* re-rank boost (band 0.25, boost ∈ [1.0, 1.25]) that modulates within the relevance ranking rather than leading it — cold/unrecalled memories remain findable. New `DecayConfig` constants `importance_base`/`importance_cap`/`importance_alpha`/`importance_tau_days`; the per-type taus (`tau_critical` … `tau_ephemeral`) and the old additive `importance_nudge` are **deprecated** (retained for config-load compatibility, no longer the decay clock — see §3.4). `palinode doctor`'s `recall_write_health` check now also reports importance spread (are hot memories separating from base, or stuck at 0.5 — a flat distribution after sustained explicit cross-session demand hints the mode gate is mislabeled). New `tests/test_demand_decay_importance.py` (real SQLite + tmp_path) covers the explicit/passive gate, session dedup, the exponential-approach milestones at n∈{1,2,26}, decay-on-read halfway/floor behavior, and the cold-memory findability regression.

- **Consolidation never SUPERSEDEs/ARCHIVEs a living (`update_policy: replace`) document (ADR-015 §2.2, #431 §3).** The deterministic executor (`apply_operations`) now reads the target file's declared write-semantics regime once and, when it is `update_policy: replace`, **refuses** any `SUPERSEDE` or `ARCHIVE` op against it — these are the two ops that fork content into history (strikethrough + `supersedes-` sibling, or removal into the `-history.md` file), which would split the one current fact into a stale snapshot, the exact failure the axis exists to prevent. Refused ops are logged and counted under a new `protected_rejected` stat (flows through the runner/write-time stat aggregation as an opaque key). `UPDATE`/`MERGE`/`KEEP`/`RETRACT` remain allowed — a living doc is *updated in place*, never archived. A normal episodic doc (no `update_policy`, or `append`) supersedes/archives exactly as before — the guard is a strict no-op for it. Parsing the regime falls open to "no protection" on a malformed file so the guard can never block consolidation. New `tests/test_executor_replace_guard.py`.

- **Writer-supplied `status` is now validated against a combined lifecycle + incident allow-set (ADR-015 §2.2, #398).** `save_api` validates an incoming `status` (via `metadata.status`) against `VALID_STATUSES` = the existing KU lifecycle vocabulary (`active`/`archived`/`deprecated`) **plus** the incident lifecycle (`open`/`monitoring`/`resolved`); an unknown value is rejected (HTTP 400). The incident values are deliberately **disjoint** from the lifecycle values and from the default search-exclusion set (`config.search.exclude_status == ["archived"]`), so incident lifecycle and status-based recall exclusion share the one `status` field **without colliding**: an `open`/`monitoring`/`resolved` incident is never silently excluded from recall, while `archived` is still excluded exactly as before. This is the deliberate reconciliation choice — keep lifecycle in the existing `status` field rather than minting a separate field, because the vocabularies don't overlap (covered by the parametrized status tests + the two exclusion-regression tests in `tests/test_update_policy_axis.py`).

### Fixed

- **Consolidation commits per-file instead of a repo-wide `git add *.md` sweep (#565).** `runner._git_commit` previously ran `git add *.md **/*.md`, sweeping *every* dirty markdown file in the store into one commit — so a nightly/weekly consolidation touching N project files (and ttl auto-archive of N expired files) produced a single commit and could capture unrelated working-tree edits under a consolidation message. Both the consolidation runner and the ttl sweep now commit only the files the pass actually mutated, one per-file commit each (via the `git_tools` choke point), matching the live `/save` + write-time-dedup model. The prompt-activate toggle and session-end commit likewise stage only their explicit files, never a glob.

- **Per-file commits in the migration/import paths (#566).** `migration/openclaw.py` previously batched all created files into one commit and `migration/mem0_generate.py` did `git add . && git commit` (whole-tree, the same over-broad-staging risk). Both now commit each created memory in its own per-file commit through the `git_tools` choke point — each imported/backfilled memory is its own genesis mutation, and no migration path uses `git add .` / `git add -A` anymore. Vault import's write routes through the choke point too (committing stays with its CLI layer, which may target a directory other than `config.memory_dir`).

- **Cap `fastapi<0.137` — 0.137.1 regressed `include_router`, producing a routeless API (#544).** The dependency was unbounded (`fastapi>=0.115`), so CI fresh-installs picked up the just-released **fastapi 0.137.1**, in which `app.include_router(router)` silently fails to add the router's routes to the app. Every route moved into a sub-router (#314 router split) vanished, so the API came up with only the FastAPI built-ins. This broke `test_api_route_inventory` and all `test_surface_parity[*/api/*]` (48 failures) in CI while passing locally on the cached working fastapi 0.135.2. Confirmed by a minimal repro: `include_router` works on 0.135.2/0.136.x and drops routes on 0.137.1 (independent of starlette, which is 1.3.1 in both). Pinned to the last good line (0.136.x) until upstream fixes the regression.

- **`pytest-timeout` added as dev dependency; 60 s thread timeout set globally.** Any future non-hermetic test that hangs now fails fast with its name rather than stalling the run indefinitely. `timeout = 60` + `timeout_method = "thread"` in `[tool.pytest.ini_options]`. Split from #517.

- **`consolidate` dry-run is now a true preview (#487).** `dry_run=true` returns proposed consolidation operations without applying file changes, status summaries, daily-note archival, or git commits.
- **`reindex` now garbage-collects index rows for files removed from disk; FTS/chunk/vec stay in lockstep (#308).**
- **Shipping path scan no longer false-positives on private-repo PRs adding non-shipping paths (#443).** The path scanner private-PR mode now treats newly added non-shipping paths as expected private-repo state, while release-audit mode remains fail-closed for public audit.

- **`pending_descriptions` no longer counts (or reprocesses) structural files — the backfill drains instead of looping forever (#472).** The `/generate-summaries` description backfill and the `pending_descriptions` count (surfaced via `/status` and `/health/auto-summary`) both counted *every* `.md` file missing a `description` field — including `daily/` journals, `archive/`, `specs/` (incl. `specs/prompts/`), and top-level docs like `README.md` / `PROGRAM.md`. The description write-back (`_inject_description`) is a no-op for those non-memory files, so the count never reached zero and each nightly sweep burned a full GPU enrichment pass regenerating ~95 descriptions that were immediately thrown away (live on `.85`: `specs/prompts/consolidation.md` re-described every ~12 s, `description_errors: 0`, never persisted). Fix: one shared eligibility predicate `_is_description_eligible(relpath)` — derived from the same `_TYPE_TO_CATEGORY` map `save_api` writes through (hoisted to module scope so the writer, the count, and the worklist can't drift; the #341 single-source lesson) — gates both call sites. A file is eligible iff it lives directly under a memory-category directory (`people`/`decisions`/`projects`/`insights`/`research`/`inbox`); structural and top-level files are excluded. On a tree of only structural files, `pending_descriptions` is now `0`. New `TestDescriptionEligibility` in `tests/test_auto_summary_async.py` (real files + `tmp_path`) covers the predicate, count-exclusion, worklist-exclusion (generator never invoked), and an eligible-file regression guard. No write-back behavior changed.
- **`/read` recall-recording now uses the resolved absolute path (#479).** `store.record_recall_for_paths` matched on the caller-supplied relative path (`"insights/foo.md"`), but `index_file` stores chunks with the absolute path (`/var/lib/palinode/insights/foo.md`). The WHERE clause never matched any rows, so every `/read` call silently left `recall_count=0` and `last_recalled=NULL` — the exact integration seam #371's store-level tests passed green over. Fix: pass `resolved` (the absolute path already computed by `_resolve_memory_path`) instead of the relative `file_path` to `record_recall_for_paths`. New `tests/test_read_recall_e2e.py` covers the full save → index → `/read` → DB-assert pipeline end-to-end.
- **`store.search_internal()` — structural guard preventing future internal callers from re-polluting recall stats (ADR-015 H1, #481).** Adds a thin `search_internal()` helper in `palinode/core/store.py` that wraps `search()` with `record_access` hard-set to `False` and absent from its signature — callers cannot accidentally re-introduce pollution. Migrates the two existing ADR-015 H1 internal callers (`consolidation/runner.py::_check_contradictions`, `api/server.py::_embedding_candidates`) from `store.search(..., record_access=False)` to `store.search_internal()`. A grep-guard test (`tests/test_search_internal_guard.py`) scans `palinode/` source for bare `store.search(` calls in non-allowlisted modules and fails if any appear without `record_access=False`, catching regressions where a new maintenance caller forgets the opt-out.

- **Replace-guard fail-open now emits a WARNING; `search()` / `search_fts()` connection hygiene (#483).** Two minor robustness fixes: (1) `_is_replace_policy` in the consolidation executor previously fell open silently when frontmatter was unreadable — a corrupted living document lost its SUPERSEDE/ARCHIVE/RETRACT protection with no observable signal. Now logs a `WARNING` on the fail-open path; when the raw text contains `update_policy: replace` the warning includes an explicit "may be unprotected" hint. Fail-open behaviour is unchanged (consolidation is never blocked). (2) `store.search()` and `store.search_fts()` called `db.close()` only on the happy path — an exception during row processing left the connection open. Both now use `try/finally` to guarantee close on all paths. Existing test suite passes; new `tests/test_robustness_483.py`.

- **Priority ranking weight `_PRIORITY_RANK_WEIGHT` is now test-tuned, not hard-coded-pending (#486, follow-up to #259/#478).** #259 specified the human-priority RRF nudge should be tuned against a ranking test; it shipped hard-coded at `0.025` with a "pending empirical tuning" note. New `tests/test_priority_ranking_486.py` pins the two ordering properties that justify the value — (1) a strong match at normal priority (3) still outranks a clearly weaker match at max priority (5), and (2) similar-relevance hits are ordered by priority — by mocking the RRF inputs so the expected ordering is deterministic (no magic fused score is asserted). A teeth test proves the weight is load-bearing: inflating it lets a max-priority weak match overtake a stronger one. `0.025` (a ±0.05 band over priority 1..5) is confirmed as the tuned value with the test as its rationale; the `store.py` comment is updated accordingly.

- **ADR-015 write-semantics hardening — four post-merge defects found by adversarial review (H1–H4).** A multi-dimension review of the merged write-semantics work surfaced four production-reachable defects the existing suite passed green over:
  - **H1 — internal reads no longer pollute recall stats.** `store.search()` records access metadata by default (correct for human recall), but two *internal* callers omitted the opt-out, so every consolidation dedup lookup (`consolidation/runner.py`) and every dedup/orphan/cluster/topic-coverage candidate scan (`api/server.py::_embedding_candidates`) bumped `recall_count` and nudged `importance` on over-fetched slates nobody recalled — re-introducing, from a new path, exactly the monitoring-churn pollution the #398 telemetry-exclusion prevents. Both now pass `record_access=False`, matching the `search_hybrid` inner-pass pattern. (Chose the surgical opt-out over inverting the default, which would have broken the documented `search()`-records-by-default contract in `test_recall_feedback.py`.)
  - **H2 — re-index no longer wipes accumulated recall metadata.** `upsert_chunks` used `INSERT OR REPLACE`, whose column list omits `importance`/`recall_count`/`last_recalled`; SQLite's delete-and-reinsert reverted them to schema defaults on *every* content change (consolidation UPDATE/MERGE, manual edit, sticky-frontmatter rewrite). With #86 making the ranker read those columns, the reinforcement signal was being destroyed precisely when a memory was actively used. Switched to `INSERT … ON CONFLICT(id) DO UPDATE` that refreshes only the content columns and leaves the recall signal intact.
  - **H3 — RETRACT no longer forks a living (`update_policy: replace`) document.** The §2.2 guard refused SUPERSEDE/ARCHIVE on a replace-doc but allowed RETRACT — yet `_retract_fact` strikethrough-tombstones the current fact in place *and* appends a `-history.md` sibling, the same history-fork the guard exists to prevent (RETRACT is LLM-emitted for provably-wrong facts per the compaction prompt). RETRACT is now guarded alongside SUPERSEDE/ARCHIVE on replace-docs; a wrong value in a living doc is corrected with UPDATE. Still allowed on normal episodic docs.
  - **H4 — `update_policy` supplied via the `metadata` dict is now validated.** Only the first-class `update_policy` param was validated; a value passed through `metadata={...}` skipped validation, merged into frontmatter verbatim, and could silently arm the executor replace-guard. `save_api` now resolves the effective policy from param-or-metadata (param wins), validates that (HTTP 400 on unknown), and writes the single validated value — mirroring how `status` was already handled.
  - Regression tests added for all four: internal-read non-pollution + re-index durability (`tests/test_recall_feedback.py`), RETRACT-on-replace rejection + episodic parity (`tests/test_executor_replace_guard.py`), metadata-bypass validation + param-precedence (`tests/test_update_policy_axis.py`).

- **`ARCHIVE` no longer leaves obsolete facts in default recall (#485).** The deterministic executor's `ARCHIVE` op (and the old-version side of `SUPERSEDE`) relocates a fact into a `{base}-history.md` sibling — but that history file was created with no `status` frontmatter, so the indexer chunked it as `active` and `config.search.exclude_status = ["archived"]` never suppressed it. The one class of fact `ARCHIVE` exists to hide kept resurfacing in default `/search`, just sourced from the history file — contradicting PROGRAM.md's "move to `status: archived`, never hard-delete" contract. Fix: history files now carry `status: archived` frontmatter (new-file template + a `_ensure_archived_frontmatter` injector that upgrades legacy history files on the next append), so archived/superseded content is excluded from default recall while staying indexed and retrievable on demand (`status_exclude_list=[]`). PROGRAM.md documents the relocate-to-history mechanism explicitly. New `tests/test_archive_recall_485.py` proves the archived fact is absent from default recall and present with the explicit-include path (real SQLite + tmp_path), and the `test_executor.py` ARCHIVE test now asserts the resolved contract.

- **`/wrap` ships its own session note via `session_end(push=true)`, not a forgettable trailing push (#378, refines #353).** The `palinode init` `/wrap` scaffold (`WRAP_COMMAND_BODY`), the heavy-wrap scaffold (`WRAP_HEAVY_COMMAND_BODY`), and the dev command called `palinode_push` before `palinode_session_end`. But `session_end` *commits* the daily note / status / indexed file and only *pushes* when `config.git.auto_push` is enabled (default off) — so the push-before-only flow left the wrap's own session note unpushed until some later push, and the final session before a gap never reached the remote. The fix folds the note-ship **into the tool** via the new `push` param (see Added): the flow is now `palinode_push` (sync prior work, #353) → `palinode_session_end` **with `push: true`** (commit *and* ship the note in one call). This is strictly more robust than the earlier "push-twice prose" intermediate — even an agent that botches the sequence and only calls `session_end(push=true)` still ships the note, because the guarantee no longer depends on remembering a third step. The heavy wrap had the same latent bug (its Step 4 note, committed *after* the Step 2 push, was never pushed) and is fixed the same way. `tests/test_wrap_push.py` now guards that both scaffolds invoke `session_end` with `push: true`.

- **`created_at` is now preserved on existing-slug overwrite (ADR-015 §2.4, #430).** Previously `save_api()` re-stamped *both* `created_at` and `last_updated` to now on every write, including overwrites of an existing slug — so re-saving the same logical memory destroyed its first-seen timestamp, the engine defect behind the #430 living-document churn (144 `uptime-kuma` files in ~1.5 days, each a distinct timestamped slug). Fix: before building the frontmatter, if the target file already exists, parse its existing `created_at` and carry it forward; only `last_updated` advances to now. A genuinely new slug still stamps `created_at = now`. This is deliberately **not** gated behind `update_policy` (that param is PR-B) — re-saving the same `(category, slug)` is the same logical memory, so birth-time preservation is the correct unconditional default. Fallback when an existing file lacks `created_at` in frontmatter: stamp now (the git-log first-commit lookup in ADR-015 §2.4 is deferred to a later refinement). New `tests/test_created_at_preservation.py` (real SQLite + tmp_path) covers overwrite preservation across N updates, brand-new-slug stamping, per-slug independence, and the no-`created_at` fallback.

- **Recall-feedback loop now actually writes access metadata back to `chunks` (ADR-006/007, #371).** The retrieval hook fired (the audit log proved ~2,049 retrievals/7 days) but `recall_count` stayed `0`, `last_recalled` stayed `NULL`, and `importance` stayed `0.5` across the whole corpus — so every downstream recency/importance/decay policy ran on null data. Root cause: `store.search()` and `store.search_fts()` omitted the chunk `id` from their result dicts, so the write-back already present in `search_hybrid` (`r.get("id")`) silently no-oped. Fix: surface `id` in both result dicts and centralize the write-back in the shared store layer — a single batched, resilient `record_recall()` (and `record_recall_for_paths()` for the read path) increments `recall_count`, stamps `last_recalled` (tz-aware UTC ISO-8601), and nudges `importance` upward by `decay.importance_nudge` toward `decay.importance_cap` (bounded reinforcement — ADR-007 leaves the importance-update rule unspecified; this is the simplest faithful reading). Wired into `/search` (vector + hybrid) and `/read`; MCP and CLI inherit it through the API (ADR-010 parity). Write failures are logged and swallowed — the latency-sensitive read path never fails on a stats write. Access-metadata writes happen regardless of the `decay.enabled` ranker flag (that flag only gates the `score_with_decay` re-ranking term). New `tests/test_recall_feedback.py` covers stamping exactly the hit chunks, accumulation across repeated recall, the importance nudge + cap, write-failure resilience, the file-path (read) variant, and the doctor health check — all on real SQLite + tmp_path.

- **Heavy `/wrap` template is now non-GitHub aware (#440, follow-up to #419).** Found by dogfooding the heavy `/wrap` against a non-GitHub **Gitea** repo. Three GitHub-first assumptions in `WRAP_HEAVY_COMMAND_BODY`: (1) the **merge** step ran `gh pr list` and a "no known GitHub host" error could read as a *halt* rather than a graceful skip — now it explicitly skips merge (not a halt) on a non-GitHub remote and points at the host's own CLI (`tea` for Gitea); (2) the **push** step pushed all unpushed commits blind — now it states the all-or-nothing assumption, **lists** `@{u}..HEAD` first, and treats a committed-but-not-ready commit as a stop-and-ask; (3) the **triage** auto-file sub-step assumed `gh` — now names the per-host tool. Template + tests only (`palinode/cli/init.py`, `tests/test_init_wrap_heavy.py`); no runtime code path.

## [0.8.13] — 2026-05-30

Audit-driven hardening release. Continues the v0.8.11 → v0.8.12 theme: each release closes the class of bug the previous one surfaced. This one closes the **Ollama-traffic-surface class** (the recurring #335/#336-style incidents) and the **API-parity tail**. Headline: every Ollama call in `palinode/` now flows through one centralized `OllamaClient` (per-role routing so an embed call can't hit the chat host by construction, jittered retry, a per-role circuit breaker that opens loudly, typed errors, structured JSON-line logging, and rolling p50/p95/error-rate metrics surfaced on `/status` + a `palinode doctor` check). Auto-description is now fully async so `/save` never blocks on the LLM (#405). MCP write-path timeouts now tell the model to verify-before-retry instead of duplicating (#416). `/search` gains caller-composed recall primitives — `type_deny` + per-request `max_chars` (#391) — closing the gap where a monitoring probe's `type_deny` was silently ignored and past RCAs leaked into present-tense prompts. Plus a heavy per-repo `/wrap` variant (#419), the `plugin/INSTALL.md` host-side opt-in flags doc (#400), and a Claude Desktop config-overwrite warning (#373).

### Added

- **`type_deny` and per-request `max_chars` on `/search` (#391).** Two additive, back-compat request params: `type_deny: list[str]` excludes results whose frontmatter `type` is in the list (takes precedence over the existing `types` allow-list — a type in both is dropped), and `max_chars: int` overrides `config.search.snippet_max_chars` for the request (clamped to `[1, 8000]`). Closes the gap where the plugin's `monitoring` preset forwarded `type_deny: ["RCA", "Postmortem", "Reflection"]` but the server silently ignored the field. See ADR-014 for the layering decision and deferred items.
- **`docs/MCP-CONFIG-HOMES.md` — Claude Desktop config-overwrite warning (#373).** Added a prominent warning to the Claude Desktop section: quit the app before editing `claude_desktop_config.json` — edits made while it is running are overwritten on next quit; the app also silently strips `url`-form MCP entries (only stdio `command`+`args` is accepted). The correct recovery order (quit → edit → relaunch) and a one-line repro pointer are included. `palinode mcp-config --diagnose` now surfaces a static one-line reminder for Claude Desktop users. Running-process auto-detection (`palinode init --claude-desktop` refusal when the app is live) is deferred to v0.8.14.
- **`plugin/INSTALL.md` — host-side opt-in flags for openclaw-palinode (#400).** Documents the `allowPromptInjection` and `allowConversationAccess` flags required in the OpenClaw host config for non-bundled plugins on 2026.5.x. Without them the plugin loads and shows `Status: loaded` but tools and hooks are silently disabled. Includes the exact config block, per-flag rationale, and a verification checklist (gateway log + agent-quotes-memory test).

- **Heavy `/wrap` variant as a per-repo `palinode init` policy (#419, closes #378 by reference).** `palinode init` gained `--wrap-policy [light|heavy]` (default `light` — existing installs are unchanged). The default light `/wrap` still just pushes and calls `palinode_session_end`. `--wrap-policy heavy` scaffolds a heavier `.claude/commands/wrap.md` that, before archiving, runs an ordered four-step sequence: **(1) merge** the current branch's open PR when CI is green (squash; lists and stops if multiple PRs are open unless `--all`); **(2) push** unpushed commits on `main` and feature branches (never force-push by default); **(3) triage** dangling items into the four-destination papercut/INBOX/GH-issue/Palinode hierarchy via the `triage` skill (dry-run → confirm → apply; asks when routing is uncertain); **(4) `palinode_session_end`** fired *last* so the record captures post-merge SHAs and freshly-filed issue numbers. Every step **halts loudly on failure** — a merge conflict, non-green CI, or failed push stops the sequence rather than silently skipping ahead; an unreachable Palinode degrades to a manual-save stub with a warning. Heavy is opt-in per repo because it mutates the repo (merge/push) and must never be a surprise; the choice is also recorded as a `wrap-policy: heavy` line in the scaffolded CLAUDE.md memory block for inspectability. 14-test suite in `tests/test_init_wrap_heavy.py` pins the template contract and the light/heavy scaffold split.

- **`docs/ollama-degraded.md` operational runbook (#338).** Detect (doctor `ollama_circuit_health`, the `/status` `ollama` block, `/health`, the `palinode.ollama.events` log lines, direct `curl` probes), how Palinode behaves per failure class (embed down → `[]` + skip/retry; chat down → deferred description / empty summary; consolidation down → fallback chain; durable writes always succeed), recovery steps, breaker/retry/timeout tuning, and pointers to #335/#336/#337. Closes the last item under #338.

- **Ollama traffic metrics on `/status` + a `palinode doctor` Ollama-health check (#338 Phase 5).** `/status` now carries an `ollama` block — `OllamaClient.metrics()` per role: `p50_ms` / `p95_ms` / `error_rate_5m` / `count_5m` and `circuit_state`, over a rolling 5-minute window — so monitors can distinguish "reachable but degraded" from a flat reachable bool. A new `fast`-tagged doctor check, `ollama_circuit_health`, reads those in-process metrics (zero network I/O; runs inside the API process via `/doctor?fast=true`, so MCP `palinode_doctor` sees live circuit state) and reports **error** when any role's circuit is open, **warn** when p95 > 5 s ("Ollama degraded"), and a healthy/no-traffic info otherwise — replacing the binary reachable/unreachable signal per #338's acceptance criterion. The liveness probes in `/status`, `/health`, and `/health/auto-summary` now route through a new `OllamaClient.ping(role)` (a raw GET that **bypasses** the circuit breaker, retries, and metrics — a liveness check must report the host's actual reachability, not the breaker's state). This clears the last direct-`httpx`-to-Ollama calls: all Ollama I/O in `palinode/` now goes through `OllamaClient` (#338 acceptance criterion met).

- **Centralized `palinode/core/ollama_client.py` — single mediation layer for all Ollama I/O (#338, Phase 1+2+3 foundation).** Before this, every caller (embedder, the `/api/generate` description/summary paths, consolidation, lint) built its own `httpx` request, set its own timeout, and swallowed its own errors — palinode was an unmediated dependency on a single Ollama host's instantaneous responsiveness, which is the architecture behind the recurring #335/#336-class incidents. The new `OllamaClient` provides: **per-role routing** (`OllamaRole.EMBED` → embed host, `CHAT` → chat/generate host, `CONSOLIDATION` → its own URL), with typed methods (`embed`/`generate`/`chat`/`show`) bound to a role so an embed call cannot be sent to the chat host by construction; **retry with jittered exponential backoff** on transient failures (read/connect timeout, 5xx), with per-call `retries=0` to opt latency-sensitive paths out; **a per-role circuit breaker that opens loudly** (WARNING + surfaced state) and fast-fails subsequent calls with a typed `OllamaCircuitOpen` in sub-millisecond time instead of waiting for a timeout, half-opening after a cooldown to probe recovery; **typed exceptions** (`OllamaError`/`OllamaUnreachable`/`OllamaTimeout`/`OllamaCircuitOpen`) so callers never receive a bare httpx error; **structured JSON-line logging** (#337 convention: `{event, op, role, endpoint, model, latency_ms, retry_count, circuit_state, outcome}`); and **rolling per-role latency/error metrics** (`p50_ms`/`p95_ms`/`error_rate_5m`, 5-minute window) for a future `/status` + `palinode doctor` surface. Additive only — no existing caller is routed through it yet; callers migrate in follow-on phases (embed path, generate paths, consolidation) under #338, each needing smoke-rig validation. 22-test unit suite in `tests/test_ollama_client.py` drives the acceptance criteria (typed errors, breaker opens at threshold, open-circuit fast-fail does zero network I/O, per-role routing, structured fields, percentile metrics).

### Changed

- **Auto-description is now fully async — `/save` never blocks on the LLM (#405, follow-up to #336/#403).** The inline `_generate_description` call was the last LLM hop on the `/save` hot path: #336 capped it with a timeout/circuit-breaker, but a *warm-but-contended* chat model still blocked the response for up to `describe_timeout_seconds` (default 5 s), surfacing to sub-10 s REST clients as a "write timeout" while the durable write had already committed. `/save` now defers the description exactly like auto_summary (#403) — it writes the file without a `description` field, returns `description_pending: true` for eligible saves, and returns in `embed_time + write_time` (typically < 500 ms) regardless of model state. `config.auto_summary.enabled` is now the single master switch for *all* LLM enrichment (description **and** summary): disabling it makes `/save` fast unconditionally and stops both description and summary scheduling. A caller-supplied `description` (via `metadata`) is still respected and never deferred. The watcher-driven `/generate-summaries` backfill lands the description out of band (~30 s); the file is born with no `description` key during the window, by design. **Also fixes a latent bug from #336:** the watcher's description-retry called `POST /generate-summaries`, but that endpoint only filled *summaries* — deferred descriptions were never actually backfilled. `/generate-summaries` now fills both (descriptions are not core-gated; every file missing one gets it), and exposes `descriptions_generated` / `description_errors` in its response. Observability: `/status.auto_summary` and `/health/auto-summary` gained `last_run_descriptions` / `last_run_description_errors`, and `/health/auto-summary` gained a `pending_descriptions` backlog count alongside the existing summary backlog. New tests in `tests/test_auto_summary_async.py` (description backfill: inject, skip-existing, defer-as-error, disabled-skip; plus the `pending_descriptions` surface) and a rewritten `TestSaveDescriptionPending` in `tests/test_description_graceful_degrade.py` pinning the new "never call the LLM inline" contract.

- **Consolidation + lint LLM calls now route through the centralized `OllamaClient` (#338 Phase 4).** `consolidation/runner.py::_call_llm_with_fallback` and `lint/contradictions.py::_call_llm_for_contradiction` were the last direct-`httpx` Ollama callers. They target an OpenAI-compatible `/v1/chat/completions` server, so the client gained a `chat_completions(messages, model, base_url=…, …)` method (CONSOLIDATION role) that returns the assistant message content and raises `OllamaError` on transport failure or a malformed response. The consolidation fallback chain stays in the runner — each attempt passes its own `base_url`/`model` (via the new per-call `base_url` override on the client) and uses `retries=0`, because the chain itself is the retry strategy and shouldn't re-hammer each slow (600 s) host. Behaviour preserved: the runner still walks primary → fallbacks and raises `RuntimeError` only when all fail; the contradiction check still returns `""` (→ `UNKNOWN`) on failure. The only remaining direct-`httpx` Ollama touch is the `/health` liveness probe in `api/server.py`, intentionally left raw (a liveness check shouldn't be gated by the circuit breaker) pending the `/status`+doctor metrics phase.

- **Embedding path now routes through the centralized `OllamaClient` (#338 Phase 3).** `embedder._embed_local` and `check_model_context` no longer build their own `httpx.post` — they call `OllamaClient.embed()` / `OllamaClient.show()` (EMBED role → the configured embedding host). `OllamaClient.embed()` now owns the full embed contract: the `/api/embed` → `/api/embeddings` legacy fallback (now triggered **only** on a 404 API-version mismatch, not on transient timeouts — slightly less wasted latency on a down host), both response shapes, and context-overflow detection. The public contract is unchanged: `embed()` returns `[]` on connectivity/timeout failure (the signal the indexer uses to skip + retry) and raises `EmbeddingContextError` on a context-window overflow. `EmbeddingContextError` and `_is_ctx_overflow_message` moved to `palinode.core.ollama_client` and are re-exported from `palinode.core.embedder` for backward compatibility. Per-call embed logging now lands on the structured `palinode.ollama.events` JSON surface (with embed I/O gaining retry, the circuit breaker, and rolling latency/error metrics for free); the embedder keeps a single privacy-preserving summary WARNING (`text_len`, never raw text) when an embed degrades to `[]`. `OllamaError` gained a `status_code` attribute so the embed path can tell a 404 from other HTTP errors.

- **Auto-description and auto-summary now route through the centralized `OllamaClient` (#338 Phase 2).** `_generate_description` and `_generate_summary` in `palinode/api/server.py` no longer build their own `httpx.post` — they call `get_ollama_client().generate(..., role=CHAT, retries=0)`. Behaviour-preserving for the happy path, with two operational gains: (1) routing the inline description through the per-role **circuit breaker** means a chat-host brownout fast-fails to `description_pending`/deferred instead of spending the full 5 s timeout on *every* save; (2) circuit-open is now treated like a timeout (defer + watcher-retry), and a malformed Ollama body surfaces as a typed `OllamaError` (fallback) rather than a bare `JSONDecodeError`. `retries=0` keeps both paths single-shot so the #336 latency contract holds. The centralized client also now wraps a non-JSON response body in `OllamaError` so no caller ever sees a raw decode error.

### Fixed

- **auto_summary / auto-description output quality on small instruct models (#338 / auto_summary UX).** Some small instruct models routinely ignored the prompt's length cap — emitting 200+ char "one-sentence" results that the old code chopped mid-word — and prepended meta-preamble ("The memory describes …", "Here's the summary:") despite the "no preamble" instruction. Two fixes: the description/summary prompts now explicitly forbid those lead-ins and restate the hard character limit; and a new `_clean_llm_oneliner` post-processor strips the common preamble/label lead-ins and clips overshoot at a sentence/word boundary (with an ellipsis) instead of truncating mid-token. Conservative — legitimate sentence subjects (e.g. "The system decided …") are left untouched. Eight `_clean_llm_oneliner` unit tests plus updated description/summary tests in `tests/test_description_graceful_degrade.py` / `tests/test_description.py`.

- **MCP write-path timeouts now tell the model to verify before retrying (#416).** When `palinode_save` or `palinode_session_end` exceeded the request timeout, the MCP layer returned a generic `Error: Request to ... timed out.` — but the durable write often succeeded server-side (a slow `auto_summary` or embedding step outlasting the timeout). That misled callers into blindly retrying and creating duplicate entries. These two write-path tools now return a `Timeout:`-prefixed message that says the write may have committed and instructs the caller to `palinode_search` for a distinctive phrase before retrying. Read-path tools keep the plain timeout message. The `palinode_save` tool description mirrors the same hint so the model rationalizes the verify path. The `Timeout:` prefix is recognized by the MCP call-audit error detector so timed-out writes are still logged as errors. Tests in `tests/test_mcp.py` cover the message contract and drive the async dispatcher with a mocked slow server.

## [0.8.12] — 2026-05-25

Targeted hot-path patch tail to 0.8.11. Headline fix: `auto_summary` is no longer called synchronously inside `/save`. The inline LLM call could block the response for the model's full first-token latency; on a cold or contended Ollama this presented to REST consumers as a "write timeout" while writes were succeeding server-side. The release also delivers `/health/auto-summary` and a `/status.auto_summary` block so monitor agents can detect a stalled async summary pipeline, bounded snippets on `/search-associative`, and a `recallProfile` config field with five named presets in the openclaw-palinode plugin.

### Changed

- **`auto_summary` is now async — moved off the `/save` hot path.** Previously `/save` called `_generate_summary` inline whenever a file qualified (`core:true`, no `summary`, content >= `min_content_chars`), blocking the response for the LLM's full first-token latency. On a cold or contended Ollama this could turn into a multi-second wait; REST consumers with conservative timeouts could see "write timeouts" while the write was actually succeeding server-side. The watcher already debounced `/generate-summaries` calls for files matching the same criteria (`palinode/indexer/watcher.py::_schedule_summary_generation`), so the fix is small: drop the inline call, surface `summary_pending: true` in the `/save` response when the file qualifies (mirroring the existing `description_pending` pattern), and let the watcher path do the LLM work out of band. Embeddings are unaffected — they still run inline.

### Added

- **`/health/auto-summary` endpoint.** New auth-exempt health check parallel to `/health/watcher`, designed for external monitor agents to detect a stalled async summary pipeline. Returns `status: "ok" | "degraded" | "down"` with a `reason` field. Probes the auto_summary Ollama URL (which may differ from the embed URL), scans for pending files (`core:true`, no summary, body >= threshold) capped at 1000, and applies a decision tree: `down` if Ollama unreachable; `degraded` if pending backlog ≥ 50 OR last run had errors with non-zero pending OR last run > 30min old with non-zero pending; `ok` otherwise. Disabled `auto_summary` always returns `ok` with a clarifying `reason`.
- **`auto_summary` block in `/status`.** Surfaces `last_run_at`, `last_run_duration_ms`, `last_run_count`, `last_run_errors`, `last_error`, `total_runs`, `total_errors` from a new module-level `_auto_summary_state` populated by `/generate-summaries` on every run. Mirrors the shape of the existing `reindex` and `write_time_*` observability blocks. Eleven regression tests in `tests/test_auto_summary_async.py`.

### Fixed

- **`/search-associative` now per-result snippet-enriches its response.** The associative spreading-activation endpoint was overlooked when `_enrich_with_snippets` landed for `/search` and `/search-recent`. A single associative hit on a multi-fact aggregated file could still return tens of KB of un-truncated `content`, defeating the budget guarantee that the rest of the search surface honours. Fix: one call to `_enrich_with_snippets(results, req.query, config.search.snippet_max_chars)` in `search_associative_api` mirrors the `/search` pattern. `content` is preserved untouched for API/CLI consumers; `snippet` and `content_truncated` are added per result. Three-test regression suite in `tests/test_search_associative_snippet.py` pins the behaviour.

### Plugin

- **openclaw-palinode: `recallProfile` config field + five named presets.** autoRecall was previously a binary switch with hardcoded four-source injection. A short prompt could expand into tens of thousands of tokens of effective input when semantic search matched large incident-style memory files and the model proceeded to reason about that prior incident rather than execute the current request. Size *and* modality were both wrong. Fix: named recall profiles (`coding`, `monitoring`, `investigation`, `writing`, `conversation`, plus `minimal` / `off`) compose source enablement, per-source caps, type allow/deny, and a total-budget hard cap. `coding` preserves existing behaviour (default if unspecified). `monitoring` ships triggers only, denies `RCA`/`Postmortem`/`Incident`/`Reflection`, caps at 3K. `recallProfileConfig` shallow-overrides individual fields without forking a preset. `autoRecall: false` still works (forces `off`). Plugin also switches semantic + associative result rendering to prefer the server's query-windowed `snippet` field over blunt `r.content.slice()`, with a fallback for older servers. Wrapping element now includes the profile name (`<palinode-memory profile="...">`) and the info log line surfaces profile + sources + final injection size for observability. Type filters (`type_allow` / `type_deny`) are forwarded defensively to `/search` and `/search-associative`; older Palinode servers ignore unknown body keys. Seven unit tests in `plugin/test/recall-profile.test.ts` pin the catalog shape and override semantics.

## [0.8.11] — 2026-05-25

M1 hardening tail + audit-driven critical-bug remediation. 13 issues closed across leak-regression guards (#341, #275-prep), MCP registry hygiene (#313), doctor FTS5 sync surfacing (#316), cross-surface session-end timeout (#377), /wrap push semantics (#353), embedder logging (#383), four silent-failure-returns-success criticals (#384–#387), Ollama context-window hardening (#335), and graceful-degrade auto-description (#336). Two audit deliverables shipped on dedicated branches (#337 logging, #378 session-end). One investigation comment drafted (#373 Claude Desktop). #338 (centralized Ollama client) explicitly deferred to v0.8.12.

### Changed

- **`upsert_chunks` return contract: `int` → `dict{written, vec_ok, fts_ok}` (#385).** The function previously returned a bare integer (chunks written). It now returns a dict so callers can detect per-index health without a separate query. `index_file` and `POST /save` both surface `indexed_vec` and `indexed_fts` from this result. MCP `palinode_save` warns when either flag is False.

### Fixed

- **OpenClaw autoRecall memory now uses system-role framing (#358).** The plugin extracts the `<palinode-memory profile="...">` composer into a single exported helper and returns recalled memory through `systemContext` instead of the flat user-prepend channel; the fallback composer uses explicit `reference_context` / `user_instruction` delimiters for hosts without a system surface.

- **`upsert_chunks` vec0 and FTS5 write failures are now logged and surfaced (#385 / C3).** Both the pre-INSERT DELETE and the INSERT-after-DELETE pair on `chunks_vec` were wrapped in bare `except Exception: pass`. A vec0 structural failure silently produced a `chunks` row with no corresponding `chunks_vec` row — the chunk was FTS5-searchable but invisible to vector search. Fix: vec0 final-retry failures log at ERROR with `exc_info=True`; FTS5 sync failures log at WARNING; the INSERT-first FTS5 pattern avoids the "malformed" DELETE-on-empty bug.
- **`POST /save` now returns `git_committed`, `indexed_vec`, and `indexed_fts` (#386 / C4, #385).** The git auto-commit block logged at error level but the response had no field — `git_committed: false` was invisible to callers. Now `git_committed` is True only when `auto_commit=True` and the git subprocess completes without raising. Added `exc_info=True` to the error log. `indexed_vec` and `indexed_fts` are surfaced from `index_file` outcome. MCP `palinode_save` uses all three flags for the `_save_warnings` path.
- **Consolidation runner YAML parse failures now log and count instead of silently skipping (#387 / C5).** `_collect_daily_notes` and `_get_decisions_for_project` both had `except Exception: pass/continue` on YAML parse errors. Corrupt frontmatter silently dropped files from consolidation. Fix: both log WARNING with filepath, exception, and recovery hint ("run `palinode lint`"). `_collect_daily_notes` returns `(notes, skipped_count)`; callers include `yaml_parse_errors` in the run summary when non-zero. Body text is still collected even when frontmatter fails.
- **`recent_save_embeddings` DB open failure now logs WARNING instead of silently returning `[]` (#384 / C2).** A missing or corrupt DB caused the dedup window to silently disable, making every save appear unique. Now logs at WARNING with `db_path` and exception so operators can correlate dedup misses with infrastructure issues.

- **`palinode/core/embedder.py` now has a logger; all Ollama failure paths surface (#383 / C1).** The module had no logger at all — every embed failure (timeout, HTTP error, connect error, unexpected response shape) was silent, forcing operators to correlate downstream symptoms (zero search hits, dedup misses, Phase 7 smoke flakes) with no log context. Added `logger = logging.getLogger(__name__)` and per-failure log calls: each exception class (TimeoutException, HTTPStatusError, ConnectError) logs at WARNING with `exc_info=True` and structured context (model, endpoint, text_len, timeout setting, retry index). Unexpected-shape 200 responses log at WARNING with `response_keys`. Successful embed logs at DEBUG with timing. Terminal all-endpoints-exhausted case logs at WARNING with model, url, text_len, and timeout_seconds — the exact context needed to correlate with smoke-rig reports. Raw text is never logged; only `text_len` appears so PII does not reach log aggregators.
- **Session-end timeout raised to 90s on all three surfaces (#377).** The 30s CLI timeout and 10s hook curl timeout were too short for multi-decision payloads (BGE-M3 dedup embed + git commit on a remote private-network host). All three surfaces now use a shared `SESSION_END_TIMEOUT_SECONDS = 90.0` constant from `palinode.core.defaults` (overridable via `PALINODE_HOOK_TIMEOUT` / `PALINODE_SESSION_END_TIMEOUT` env vars). CLI, MCP, and hook all import or reference the same source of truth; module-load assertion guards in `cli/_api.py` and `mcp.py` catch future drift at import time. Hook script `PALINODE_HOOK_TIMEOUT` default is 30s; `settings.json` runner timeout raised to 35s to stay ahead of curl. CLI now distinguishes `ReadTimeout` (slow API, recoverable) from `ConnectError` (API down) with separate error messages. Eight new regression tests in `tests/test_session_end_timeout.py`.
- **`/wrap` now pushes to remote before archiving (#353).** The `/wrap` slash command calls `palinode_push` (MCP tool) before `palinode_session_end`, so local commits are on the remote before the daily note is written and context is cleared. Skips silently when there are no unpushed commits or no remote is configured; surfaces a clear message on push failure so the operator can decide whether to proceed. `palinode init`'s `WRAP_COMMAND_BODY` is updated to match.
- **Embed path hardened against Ollama context-window mismatch (#335).** When Ollama returns a 200 OK with `{"error": "prompt is too long for max context"}` (its silent-truncation failure mode when `num_ctx` is too small), `_embed_local` now raises `EmbeddingContextError` — a typed exception with `model`, `text_len`, and `ollama_message` attributes and a recovery hint pointing at the modelfile fix. Added a lazy preflight check (`check_model_context`) that queries `/api/show` on the first embed call and logs a WARNING if `num_ctx` is below 8192 (bge-m3's actual capability vs. Ollama's 4096 default — the exact regression from 2026-05-04). Preflight runs once per process (thread-safe) and never blocks embed on failure.
- **`palinode_save` auto-description now has a hard timeout with graceful degrade (#336).** Previously the description-generation call to Ollama used a hardcoded 15 s timeout with no degrade path — a cold-loading or overloaded Ollama would stall every `/save` for the full duration. Now: (1) `_generate_description` has a configurable timeout (`config.auto_summary.describe_timeout_seconds`, default 5 s, override via `PALINODE_DESCRIBE_TIMEOUT_SECONDS`) that returns a `_DESCRIPTION_DEFERRED` sentinel on `TimeoutException`; (2) the `/save` handler detects the sentinel, saves the file without a description, and includes `description_pending: true` in the response so callers know to expect a fill-in; (3) the watcher detects files with no `description` field after any file event and schedules a debounced retry via `/generate-summaries` (10 s window, accumulates rapid saves). The audit Q2 finding is also fixed: non-timeout description failures (e.g. `ConnectError`) were logged at `INFO`; they now log at `WARNING`.

### Added

- `tests/test_server_json_version_alignment.py` — CI guard that fails if `server.json` top-level `version` or any `packages[*].version` drifts from `pyproject.toml[project.version]`. Silent drift was possible: `mcp-publisher publish` would ship the manifest with the wrong version pin with no runtime error to surface it. Four tests cover: top-level version match, per-package version match, JSON parseability, and TOML parseability — fail loud on missing files or corrupt parse so no check silently passes (#313).
- **`palinode doctor` FTS5 sync check (#316).** New `fts5_sync` check detects row-count drift between the `chunks` source table and the `chunks_fts_docsize` FTS5 shadow table. A mid-write exception, schema migration, or crashed bulk-index run can leave FTS5 with fewer entries than `chunks`, causing BM25 keyword search to silently miss content. The check compares the two counts and fails with WARN + recovery hint ("run `palinode reindex`") when they diverge. Tagged `fast` — pure SQLite read, no network I/O. Surfaces automatically through `palinode_doctor` MCP tool and `GET /doctor?fast=true` API endpoint.

## [0.8.10] — 2026-05-22

M1 hardening + UX polish. This release carries forward the newer hardening, CLI, and docs-discipline work after the earlier public `0.8.9` reliability release. No breaking changes; one new opt-in MCP parameter (`palinode_search full=True`).

### Removed

- **Stop tracking `build/` and `dist/` artifacts in git (#295).** 45 stale build outputs (43 from `build/lib/palinode/*` and 2 from `dist/palinode-0.7.0*` — three releases old) were checked in. They go stale fast, bloat clones, and confuse `pip install -e .`. They were also the largest leak category caught by the 2026-05-01 pre-v0.8.7 scrub audit that triggered the #292 belt-and-suspenders path scrub. `.gitignore` now excludes `build/`, `dist/`, and `*.egg-info/` generically; regression guard in `tests/test_no_build_artifacts_tracked.py` fails CI if anyone re-adds them.

### Changed

- **`/search` API now populates a bounded `snippet` field on every result, and `palinode_search` MCP tool renders it by default (#352).** Pathologically large chunks (flat files with no section breaks could produce 50KB+ single chunks) used to blow the MCP tool-result budget — two routine searches were enough to exceed Claude Code's ceiling. The fix splits the contract: API preserves full `content` for CLI/API consumers, adds `snippet` (default cap 400 chars, configurable via `config.search.snippet_max_chars`) windowed on the first matched query term. MCP renders snippet by default with a "use palinode_read for full text" footer when anything was truncated; new `full=True` parameter on `palinode_search` opts into a 4KB-capped content render for the rare case it's needed. `palinode search` CLI also prefers the new `snippet` field over its prior blind 200-char content truncation, so TTY output now shows a centered match window instead of arbitrary leading text — with a legacy fallback when talking to an older API server.
- **Silent-misconfiguration paths now warn loud-and-recoverably (M1 hardening, #273 + #354).**
  - `load_config()` emits a `WARNING` when no `palinode.config.yaml` is found and built-in defaults are loaded, listing every path searched plus the recovery hint ("set `PALINODE_DIR` or drop a config file at..."). The stderr startup banner also changes from `Palinode config: defaults` to `Palinode config: ⚠ defaults (no config file found)` so production deployments where systemd wires `PALINODE_DIR` but an interactive ssh session doesn't can't silently run `palinode lint` against the wrong filesystem (#273).
  - API server lifespan warns at startup when `config.git.auto_commit` is enabled but `memory_dir` is not a git repository — every `/save`'s `git commit` was silently no-op'ing with no operator signal. The warning includes the exact `git init <dir>` recovery command (#354).

### Documentation

- **`/save` endpoint docstring now shows the canonical request schema (#299)** — FastAPI's auto-generated `/docs` UI renders the docstring, so new integrators see `{content, type, slug, entities, title}` directly. Explicitly notes that the body field is `content` (not `body`) and that `category` is *derived* from `type`, not a separate input — the legacy/wrong shape that misled at least one smoke-test prompt.
- **README API reference and inline `/save` endpoint docstring now document the request-body size cap (#298)** — `PALINODE_MAX_REQUEST_BYTES` default 5 MB. Code, README, OPERATIONS.md, and the endpoint docstring are now aligned. Added `tests/test_docs_schema_alignment.py` (5 tests) to keep code and docs in sync — fails CI if the constant changes without the docs being updated, or if the SaveRequest model grows a `body`/`category` field.

### Fixed

- **Executor writes are now crash-safe (#310).** The deterministic consolidation executor now writes both target markdown files and `-history.md` sidecars via temp-file + `fsync` + atomic replace, so a mid-write crash preserves the last complete on-disk state instead of truncating a memory file.
- **`palinode config view` no longer crashes with `TypeError: isinstance() arg 2 must be a type` (#274).** Root cause: `from palinode.cli.list import list_cmd` had the side effect of binding the `palinode.cli.list` submodule onto the `palinode.cli` package namespace, shadowing the builtin `list`. The nested `to_dict` helper in `config_view` then resolved `list` to the submodule and `isinstance(obj, <module>)` raised. Fixed by renaming the submodule to `palinode/cli/list_cmd.py` (the CLI command name `palinode list` is unchanged). Also added a `builtins.list` reference + defensive `try/except TypeError` fallback in `to_dict` so any future unserialisable field degrades to `repr()` instead of crashing the whole view. While in the area, also fixed an undefined-`console` reference in `config_view` (separate latent bug previously hidden by the TypeError).

### Added

- Release-blocking `mcp-tool-coverage` CI job in `.github/workflows/ci.yml` and `.github/workflows/main-ci.yml` — runs `test_mcp_e2e.py` + `test_mcp_stdio.py` without `continue-on-error`, gating every PR and post-merge sweep on full MCP tool coverage (#346, parent #342).
- `docs/LAUNCH-CHECKLIST.md` "Harness smoke (release blocker)" section with 9 per-harness checkboxes (Tier 1: Claude Code, Codex, Generic IDE; Tier 2: Cursor, Claude Desktop, Cline, Zed, Windsurf, Continue) and a pointer to `docs/HARNESS-SMOKE.md` for procedures (#346, parent #342).
- PR template checkbox reminding contributors to update `TOOL_SMOKE_ARGS` when adding or removing MCP tools (#346, parent #342).
- `tests/test_launch_checklist_harness.py` and `tests/test_pr_template_smoke_args.py` regression guards for the new CI-gate infrastructure (#346, parent #342).
- `docs/HARNESS-SMOKE.md` — per-harness smoke checklist covering all 9 Tier 1+2 MCP harnesses (Claude Code, Codex, Generic IDE, Cursor, Claude Desktop, Cline, Zed, Windsurf, Continue) with a canonical 5-call sequence, expected output snippets, and troubleshooting notes. Tier 3 harnesses (OpenClaw, Hermes AI, Pi) documented as future/best-effort (#345, parent #342).
- `palinode mcp-smoke` CLI subcommand — `--list` prints all supported harnesses with tier info (TTY-aware), `<harness>` prints a copy-paste smoke runbook, `--json` emits a parseable record, and `--record` appends a JSONL entry to `.palinode/harness-smoke-runs.jsonl` for launch-gate validation in Phase 4 (#346). Tier 3 harnesses are hard-refused with an explanatory message (#345, parent #342).
- `docs/MCP-CONFIG-HOMES.md` — added Codex CLI (`~/.codex/config.toml`, TOML format) and Generic IDE (`~/.gemini/generic-ide/mcp_config.json`) config-path sections (#345).
- `tests/integration/test_mcp_stdio.py` — end-to-end stdio JSON-RPC test that spawns `palinode-api` on a random port and drives `palinode-mcp` via real MCP `stdio_client` + `ClientSession` (#344, parent #342). Verifies the transport layer that every harness uses: `initialize` handshake, `tools/list` completeness, and `tools/call` over stdio for all 25 tools. Catches stdio framing, JSON-RPC ID handling, lifecycle, and env-var inheritance bugs that the in-process Phase 1 test (#343) cannot. Marked `@pytest.mark.slow` (~23s due to subprocess startup).
- `tests/integration/_smoke_args.py` — shared `TOOL_SMOKE_ARGS` registry consumed by both `test_mcp_e2e.py` (Phase 1) and `test_mcp_stdio.py` (Phase 2). Single source of truth keeps in-process and stdio coverage in lockstep; the drift guard in `test_mcp_e2e.py` covers both.

### Plugin

- **OpenClaw plugin updated for 2026.5.x compatibility (#368).** Type and dev-dependency alignment for the OpenClaw plugin tree (`@types/node`, `typescript`) with the latest OpenClaw release; `package-lock.json` regenerated. No product-surface changes.

## [0.8.9] — 2026-05-14

M1 hardening + UX polish. Six issues closed across the silent-misconfiguration cluster (config defaults, git persistence), CLI bug fixes, MCP tool-result budget overruns, and per-PR CHANGELOG/doc discipline. No breaking changes; one new opt-in MCP parameter (`palinode_search full=True`).

### Removed

- **Stop tracking `build/` and `dist/` artifacts in git (#295).** 45 stale build outputs (43 from `build/lib/palinode/*` and 2 from `dist/palinode-0.7.0*` — three releases old) were checked in. They go stale fast, bloat clones, and confuse `pip install -e .`. They were also the largest leak category caught by the 2026-05-01 pre-v0.8.7 scrub audit that triggered the #292 belt-and-suspenders path scrub. `.gitignore` now excludes `build/`, `dist/`, and `*.egg-info/` generically; regression guard in `tests/test_no_build_artifacts_tracked.py` fails CI if anyone re-adds them.

### Changed

- **`/search` API now populates a bounded `snippet` field on every result, and `palinode_search` MCP tool renders it by default (#352).** Pathologically large chunks (flat files with no section breaks could produce 50KB+ single chunks) used to blow the MCP tool-result budget — two routine searches were enough to exceed Claude Code's ceiling. The fix splits the contract: API preserves full `content` for CLI/API consumers, adds `snippet` (default cap 400 chars, configurable via `config.search.snippet_max_chars`) windowed on the first matched query term. MCP renders snippet by default with a "use palinode_read for full text" footer when anything was truncated; new `full=True` parameter on `palinode_search` opts into a 4KB-capped content render for the rare case it's needed. `palinode search` CLI also prefers the new `snippet` field over its prior blind 200-char content truncation, so TTY output now shows a centered match window instead of arbitrary leading text — with a legacy fallback when talking to an older API server.
- **Silent-misconfiguration paths now warn loud-and-recoverably (M1 hardening, #273 + #354).**
  - `load_config()` emits a `WARNING` when no `palinode.config.yaml` is found and built-in defaults are loaded, listing every path searched plus the recovery hint ("set `PALINODE_DIR` or drop a config file at..."). The stderr startup banner also changes from `Palinode config: defaults` to `Palinode config: ⚠ defaults (no config file found)` so production deployments where systemd wires `PALINODE_DIR` but an interactive ssh session doesn't can't silently run `palinode lint` against the wrong filesystem (#273).
  - API server lifespan warns at startup when `config.git.auto_commit` is enabled but `memory_dir` is not a git repository — every `/save`'s `git commit` was silently no-op'ing with no operator signal. The warning includes the exact `git init <dir>` recovery command (#354).

### Documentation

- **`/save` endpoint docstring now shows the canonical request schema (#299)** — FastAPI's auto-generated `/docs` UI renders the docstring, so new integrators see `{content, type, slug, entities, title}` directly. Explicitly notes that the body field is `content` (not `body`) and that `category` is *derived* from `type`, not a separate input — the legacy/wrong shape that misled at least one smoke-test prompt.
- **README API reference and inline `/save` endpoint docstring now document the request-body size cap (#298)** — `PALINODE_MAX_REQUEST_BYTES` default 5 MB. Code, README, OPERATIONS.md, and the endpoint docstring are now aligned. Added `tests/test_docs_schema_alignment.py` (5 tests) to keep code and docs in sync — fails CI if the constant changes without the docs being updated, or if the SaveRequest model grows a `body`/`category` field.

### Fixed

- **`palinode config view` no longer crashes with `TypeError: isinstance() arg 2 must be a type` (#274).** Root cause: `from palinode.cli.list import list_cmd` had the side effect of binding the `palinode.cli.list` submodule onto the `palinode.cli` package namespace, shadowing the builtin `list`. The nested `to_dict` helper in `config_view` then resolved `list` to the submodule and `isinstance(obj, <module>)` raised. Fixed by renaming the submodule to `palinode/cli/list_cmd.py` (the CLI command name `palinode list` is unchanged). Also added a `builtins.list` reference + defensive `try/except TypeError` fallback in `to_dict` so any future unserialisable field degrades to `repr()` instead of crashing the whole view. While in the area, also fixed an undefined-`console` reference in `config_view` (separate latent bug previously hidden by the TypeError).

### Added

- Release-blocking `mcp-tool-coverage` CI job in `.github/workflows/ci.yml` and `.github/workflows/main-ci.yml` — runs `test_mcp_e2e.py` + `test_mcp_stdio.py` without `continue-on-error`, gating every PR and post-merge sweep on full MCP tool coverage (#346, parent #342).
- `docs/LAUNCH-CHECKLIST.md` "Harness smoke (release blocker)" section with 9 per-harness checkboxes (Tier 1: Claude Code, Codex, Generic IDE; Tier 2: Cursor, Claude Desktop, Cline, Zed, Windsurf, Continue) and a pointer to `docs/HARNESS-SMOKE.md` for procedures (#346, parent #342).
- PR template checkbox reminding contributors to update `TOOL_SMOKE_ARGS` when adding or removing MCP tools (#346, parent #342).
- `tests/test_launch_checklist_harness.py` and `tests/test_pr_template_smoke_args.py` regression guards for the new CI-gate infrastructure (#346, parent #342).
- `docs/HARNESS-SMOKE.md` — per-harness smoke checklist covering all 9 Tier 1+2 MCP harnesses (Claude Code, Codex, Generic IDE, Cursor, Claude Desktop, Cline, Zed, Windsurf, Continue) with a canonical 5-call sequence, expected output snippets, and troubleshooting notes. Tier 3 harnesses (OpenClaw, Hermes AI, Pi) documented as future/best-effort (#345, parent #342).
- `palinode mcp-smoke` CLI subcommand — `--list` prints all supported harnesses with tier info (TTY-aware), `<harness>` prints a copy-paste smoke runbook, `--json` emits a parseable record, and `--record` appends a JSONL entry to `.palinode/harness-smoke-runs.jsonl` for launch-gate validation in Phase 4 (#346). Tier 3 harnesses are hard-refused with an explanatory message (#345, parent #342).
- `docs/MCP-CONFIG-HOMES.md` — added Codex CLI (`~/.codex/config.toml`, TOML format) and Generic IDE (`~/.gemini/generic-ide/mcp_config.json`) config-path sections (#345).
- `tests/integration/test_mcp_stdio.py` — end-to-end stdio JSON-RPC test that spawns `palinode-api` on a random port and drives `palinode-mcp` via real MCP `stdio_client` + `ClientSession` (#344, parent #342). Verifies the transport layer that every harness uses: `initialize` handshake, `tools/list` completeness, and `tools/call` over stdio for all 25 tools. Catches stdio framing, JSON-RPC ID handling, lifecycle, and env-var inheritance bugs that the in-process Phase 1 test (#343) cannot. Marked `@pytest.mark.slow` (~23s due to subprocess startup).
- `tests/integration/_smoke_args.py` — shared `TOOL_SMOKE_ARGS` registry consumed by both `test_mcp_e2e.py` (Phase 1) and `test_mcp_stdio.py` (Phase 2). Single source of truth keeps in-process and stdio coverage in lockstep; the drift guard in `test_mcp_e2e.py` covers both.

## [0.8.8] — 2026-05-01

A pure-security release in response to the MCP Marketplace security audit.
Closes 27 of the 30 findings (5 critical, 8 high, 12 medium, 2 low). No
breaking changes; all hardening is additive. Local-first deployments keep
working without ceremony.

### Security

- **Optional bearer-token authentication on the API server.** Set
  `PALINODE_API_TOKEN` (or `PALINODE_API_TOKEN_FILE` for docker-secrets
  style deployments) to require `Authorization: Bearer <token>` on every
  request other than `/health` and `/health/watcher`. Off by default to
  preserve zero-friction local dev. The startup gate now refuses to launch
  when `PALINODE_API_BIND_INTENT=public` is set without a token, closing
  the public-bind hardening gap. Comparison uses `hmac.compare_digest` to
  remove the timing side-channel. The gate fires at module import so it
  triggers under `uvicorn palinode.api.server:app` (the canonical systemd
  ExecStart pattern), not just from `main()`.
- **Bearer-token authentication on the MCP HTTP transport (#289).** The
  MCP HTTP server (port 6341) now enforces the same `Authorization: Bearer
  <token>` requirement as the API server when `PALINODE_API_TOKEN` is set —
  closing the gap where an authenticated API was reachable unauthenticated
  via the MCP HTTP surface. Token source is shared (`PALINODE_API_TOKEN` /
  `PALINODE_API_TOKEN_FILE`): one deployment, one secret. A separate
  `PALINODE_MCP_BIND_INTENT=public` gate (distinct from
  `PALINODE_API_BIND_INTENT`) refuses to start the MCP HTTP server when
  publicly bound without a token. The gate lives **inside `main_http()`**
  (not at module import) so importing `palinode.mcp` for the stdio
  transport — which never calls `main_http()` — does not trigger it.
  `/healthz` is exempt so uptime probes don't need the token. The shared
  auth primitives (`BearerAuthMiddleware`, `load_api_token`,
  `validate_auth_config`) are extracted into `palinode.core.auth` so
  neither server duplicates the security-sensitive comparison logic.
- **Dependency lower-bounds added** to exclude 15 known CVEs against
  `pyyaml`, `httpx`, `sqlite-vec`, `fastapi`, `uvicorn`, `pydantic`, and
  `mcp`. All currently-installed versions are already past the fix
  windows; this codifies that floor.
- **Path traversal hardening** in `_resolve_memory_path` migrated from
  `os.path.realpath`/`commonpath` to `pathlib.Path.resolve(strict=True)`
  + `Path.is_relative_to()`. Generic `"Invalid path"` returned to clients
  (no filesystem-info leak); original input logged at INFO for operators.
- **Streaming body-size enforcement.** New ASGI middleware counts bytes
  per chunk and rejects with HTTP 413 mid-stream. Closes the
  chunked-encoding bypass that the previous header-only check missed.
- **Wiki footer entity validation.** Slugs must match `^[A-Za-z0-9._-]+$`
  before being emitted inside `[[wikilinks]]`; malformed slugs are
  dropped with a warning rather than corrupting markdown.
- **LLM prompt content** in `_generate_description` and `_generate_summary`
  now wrapped in `<user_content>` delimited tags with neutralization of
  injected close tags. Best-effort defense against prompt-injection.
- **Subprocess argv-form audit** confirmed all `subprocess.run` calls in
  the codebase use list-of-args, never `shell=True`. AST-based test in
  `tests/test_subprocess_argv_form.py` fails CI on any future regression.
- **CORS wildcard rejection** at startup. `PALINODE_CORS_ORIGINS=*` now
  refuses to launch with a clear error; each origin must parse as a
  valid http/https URL with non-empty netloc.
- **Secret-redacting logging filter** prevents API keys (`sk-...`,
  `xoxb-...`, AWS keys) and basic-auth-in-URL credentials from leaking
  via `logger.exception()` tracebacks if a memory file contains them.
- **Rate limiter dict bounded.** `_rate_counters` now prunes expired
  entries on every check and caps at `PALINODE_RATE_LIMIT_MAX_KEYS`
  (default 10000) with oldest-window eviction. Prevents memory growth
  under varied-IP scans.
- **TOCTOU mitigation** in file reads. New `_open_memory_file_text()`
  helper uses `os.open(..., O_RDONLY | O_NOFOLLOW)` so symlink swaps
  raise `OSError` rather than silently following the link.
- **Narrowed broad `except Exception` blocks** at LLM, HTTP, and git
  call sites. Specific exception types (`httpx.HTTPError`, `OSError`,
  `json.JSONDecodeError`, etc.) make root-cause tracing easier and
  prevent operational errors from masking security signal.

### Fixed

- CI security-scan job: bandit findings annotated with `# nosec` plus
  rationale rather than suppressed wholesale. `pip-audit` now runs (was
  blocked by the bandit failure in v0.8.5).
- `INSTALL-CLAUDE-CODE.md` tool count corrected (21 → 25) and four
  previously-undocumented tools added to the table:
  `palinode_cluster_neighbors`, `palinode_topic_coverage`,
  `palinode_depends`, and `palinode_timeline` (deprecated alias).

### Internal

- Confirmed `search_api` uses parameterized SQL throughout, FTS5 input
  sanitization, and bounded result-limits — no LLM call inside.
- Pre-existing test flake `test_session_end_creates_daily_and_individual`
  (dedup collision) is unrelated to this release; tracked separately.

## [0.8.6] — 2026-04-29

### Added

- `pyproject.toml` bumped to **v0.8.6** and `[tool.setuptools] packages` list corrected: `palinode.diagnostics`, `palinode.diagnostics.checks`, `palinode.import_`, and `palinode.lint` were missing and would have been silently omitted from the wheel. All declared packages now match on-disk layout.
- `palinode mcp-config --diagnose` now covers **Roo Cline** (`rooveterinaryinc.roo-cline`) in addition to the original Cline extension. Roo Cline uses a different extension ID and settings filename (`mcp_settings.json` instead of `cline_mcp_settings.json`).
- `docs/MCP-INSTALL-RECIPES.md` — new **JetBrains AI Assistant** section (section 6): stdio and HTTP snippets, settings UI path, Settings Sync note, troubleshooting table. Covers IntelliJ IDEA, PyCharm, WebStorm, GoLand, Rider, CLion, DataGrip, RubyMine.
- `docs/MCP-INSTALL-RECIPES.md` — transport quick reference expanded into a "which transport?" decision block with use-when guidance.
- `docs/MCP-CONFIG-HOMES.md` — JetBrains section added (UI-first, version-specific path caveat) and Roo Cline paths added. Closes public #24.
- `tests/integration/test_mcp_e2e.py` — E2E test suite for the MCP client flow: exercises every major MCP tool (search, save, session_end, status, read, history, doctor, list) via in-process FastAPI dispatch with no Ollama required (#122).
- `tests/integration/test_security.py` — Security test suite covering OWASP top-10: path traversal, null bytes, symlink escape, SQL injection, SSRF, CORS enforcement, rate limiting, request size limit, no stack traces, YAML injection, CRLF header injection, and XSS/script injection (#123).
- `palinode_cluster_neighbors` / `palinode cluster-neighbors` / `POST /cluster-neighbors` — given a memory file path, returns the top-K semantically related files that are NOT already wikilinked to or from it; surfaces implicit relationships for the LLM to propose new cross-links (#235).
- `palinode_topic_coverage` / `palinode topic-coverage` / `POST /topic-coverage` — given a topic phrase, returns `{covered, best_match, similarity}` indicating whether an existing wiki page already covers the topic; use before ingesting new content to avoid redundancy (#235).
- Both new tools are exposed across all four cross-surface targets (MCP, REST API, CLI, parity registry) and covered by `tests/test_embedding_tools.py` (#235).
- IETF KU frontmatter alignment (issue #106): `parse_ku_fields()` in `palinode/core/parser.py` recognizes `ku_version`, `confidence`, and `lifecycle` fields; `config.ku_compat` flag (default `enabled: false`) controls auto-population on save; `confidence` is surfaced as a top-level key in search results when set. See `docs/HOW-MEMORY-WORKS.md` for field semantics.
- `palinode import --from-vault <path>` — import existing Obsidian vault .md files into the palinode memory store. Infers category from PARA directory structure (Projects→`projects/`, Areas→`decisions/`, Resources→`research/`, Archive→`archive/`), daily-note filename patterns, and frontmatter `type:` field. Rewrites wikilinks to point at new slugged paths; orphaned links are left as-is with a warning. Supports `--apply` (default is dry-run), `--overwrite`, and `--into-category` override. Implemented in `palinode/import_/vault.py` and `palinode/cli/import_vault.py` (#236).
- `flake.nix`, `nix/services/palinode-service.nix`, `nix/services/mcp-service.nix` — Nix flake and NixOS service modules for palinode API, watcher, and MCP server; community contribution welcome for refinement on real NixOS boxes (#38).
- `external_refs` frontmatter field for SDLC object linking — attach GitLab MR/issue/pipeline, GitHub PR, Linear, Jira, or any free-form key/value ref to a memory at save time. Supported across API (`POST /save`), CLI (`palinode save --external-ref KEY=VALUE`, repeatable), MCP (`palinode_save`), and plugin. Recognised keys render with pretty labels in search results; unrecognised keys pass through unchanged (#115).
- `palinode_depends` — milestone dependency modeling tool (#97). Reads `depends_on`, `blocks`, and `parallel_with` frontmatter from ProjectSnapshot files and returns the dependency neighbourhood for a slug; `--unblocked` (CLI) / `unblocked=true` (MCP/REST) returns all items whose every dependency is done. Exposed on all four surfaces: MCP (`palinode_depends`), REST (`GET /depends/{slug}`, `GET /depends/_unblocked`), CLI (`palinode depends <slug>`), and plugin (`palinode_depends`).
- `palinode lint --deep-contradictions` — opt-in LLM-confirmed semantic contradiction check across all `type: Decision` memories. Uses embedding similarity to identify candidate pairs (configurable `--similarity-threshold`, default 0.75), then calls the configured LLM endpoint to classify each as CONTRADICTION / AGREEMENT / UNRELATED. Hard cap via `--max-llm-calls` (default 50). Default `palinode lint` is unchanged and makes no LLM calls (#98).
- `tests/test_mcp_tool_count.py` — assertion test that keeps the `docs/MCP-SETUP.md` available-tools table in sync with `palinode/mcp.py` registered tools (#238).
- `tests/integration/test_mcp_e2e.py` — every-tool smoke registry (`TOOL_SMOKE_ARGS`) and parametrized `test_every_tool_dispatches` exercise all 25 MCP tools in-process with minimal valid args; a drift guard `test_smoke_args_covers_all_tools` sources the tool list from `@server.list_tools()` so a new tool added without a smoke entry fails with a clear instruction (#343, parent #342). Lenient flag tolerates graceful errors for tools that legitimately can't complete in a sealed test env (`palinode_ingest`, `palinode_consolidate`, `palinode_push`, `palinode_doctor_deep`).
- `docs/LAUNCH-CHECKLIST.md` — pre-launch readiness checklist for v1.0 (#125).
- `docs/MCP-SETUP.md` — Codex CLI section (#52).
- `docs/INSTALL-CLAUDE-CODE.md` — Cursor, Generic IDE, and Codex CLI sections with skill paths and MCP config locations (#52).
- `README.md` — "Supported Platforms" table listing all supported clients (#52).
- GitHub Actions CI workflow (`.github/workflows/ci.yml`) with unit-tests (Python 3.11/3.12 matrix), integration-tests, and security-scan jobs triggered on every push and PR (#121).
- GitHub Actions post-merge sweep (`.github/workflows/main-ci.yml`) triggered on push to `main`; auto-opens a GitHub issue on regression (#198).
- User-facing slash commands (`/wrap`, `/save`, `/ps`) audited and documented as deterministic — each command maps to a single named tool with a fixed argument shape; LLM synthesizes content, not routing (issue #138).
- Integration test suite expanded to 24 tests in `tests/integration/test_api_roundtrip.py`, covering git-commit behaviour, CORS origin enforcement, additional path-traversal and null-byte cases, missing-field validation, and an explicit save-index-search-read roundtrip. (issue #120)
- Retrieval-event instrumentation (#256): every `palinode_search`, `palinode_read`, `palinode_history`, and `palinode_blame` call now appends a structured `RetrievalEvent` to `.audit/retrievals.jsonl`, distinguishing `explicit` (tool-call) from `passive` (auto-inject) modes. No ranker behavior change.
- `palinode retrieval-stats` CLI command reads the JSONL log and reports event totals, explicit/passive breakdown, top-20 retrieved files, retrieval-frequency distribution, and mean/median time-since-last-retrieval.
- `instrumentation.capture_retrievals` config key (default `true`) and `PALINODE_INSTRUMENTATION_DISABLED=1` env var to suppress retrieval logging for privacy.

### Changed

- `PalinodeAPI.__init__` now accepts an optional `client: httpx.Client` argument for test injection (#197).
- `palinode_history` now accepts `detail="full"` for commit-level diffs (#32); `palinode_timeline` added as a deprecated alias.
- Plugin TypeScript schemas now match all canonical params (#176) — 11 missing params added to `palinode_search` and `palinode_save`; cross-surface parity contract is fully enforced for the plugin surface.
- `docs/MCP-SETUP.md` — removed prose tool count; the available-tools table is now the source of truth; added `palinode_doctor` and `palinode_doctor_deep` rows (#238).
- `docs/MCP-SETUP.md`, `docs/MCP-INSTALL-RECIPES.md`, `deploy/systemd/README.md`, `README.md` — clarified that `palinode-mcp-sse` serves streamable-HTTP at `/mcp/` (name is historical); use `"type": "http"` and always include the trailing slash (#258).
- Nightly consolidation (`nightly.allowed_ops`) now includes `MERGE` (#202). The executor enforces a same-day guard: only facts sharing the same `[YYYY-MM-DD]` date prefix may be merged in a nightly run. Cross-date or undated MERGE proposals are rejected with a log warning and counted as `merge_rejected` in the stats dict.

### Fixed

- Default `audit.log_path` is now resolved to an absolute path under `memory_dir` at config load time, eliminating the spurious `audit_log_writable` doctor warning on every fresh install (#254).
- `mcp_config_homes` doctor check no longer reports a misleading "run \`palinode init\`" message when palinode is running over SSH stdio — detects `SSH_CONNECTION` and returns an informational result explaining the remote context (#255).
- `0.0.0.0` binding warning is now suppressed when `PALINODE_API_BIND_INTENT=public` is set, allowing intentional network-exposed deployments (e.g., private VPN) to start quietly (#253).
- `POST /save` now writes `last_updated` equal to `created_at` on initial file creation so freshly saved memories are not immediately flagged as stale by the freshness checker (#177).
- `check_freshness()` now computes per-section hashes (matching the indexer) instead of a whole-body hash; multi-section files no longer always report stale (#203).
- `palinode init` HOOK_SCRIPT (the scaffolded SessionEnd hook) now uses `jq -s` slurp extraction for both MSG_COUNT and FIRST_PROMPT, eliminating the SIGPIPE class entirely. #257 fixed the same bug pattern in `examples/hooks/palinode-session-end.sh` but the scaffolded version in `palinode/cli/init.py` was missed; #267 closes that gap so `palinode init` produces a non-buggy hook on fresh installs.

## [0.8.0] — 2026-04-27

### Changed

- README.md and docs/QUICKSTART.md updated to promote Obsidian integration and `palinode doctor` as headline features for the v0.8.x rollout.
- `/save` is now the canonical mid-session checkpoint slash command; `/ps` remains as a back-compat alias and `palinode init` scaffolds both.

### Added

- `palinode doctor` across CLI, API, and MCP, including a constrained `--fix` mode for safe setup repairs.
- `docs/DOCTOR.md`, a full diagnostic guide covering the check catalog, `--fix`, and common failure cases.
- `palinode init --obsidian`, `palinode obsidian-sync`, and a broader Obsidian workflow with scaffolding, wiki footer support, and migration guidance.
- `palinode_dedup_suggest` and `palinode_orphan_repair` across CLI, API, and MCP.
- Expanded MCP config diagnostics for Claude Code, Claude Desktop, Cline, Zed, and project-local `.mcp.json`.
- Version-controlled systemd unit templates and an installer under `deploy/systemd/`.
- Search improvements including score-gap dedup, daily-note penalty tuning, canonical-question anchoring, and raw cosine exposure.
- Session-end semantic dedup for recently indexed saves.
- Additional docs around MCP setup and Obsidian workflows.

### Fixed

- `/list` now sorts newest first instead of filesystem glob order.
- `POST /save` now embeds inline before returning, and the watcher verifies vector-index presence before skipping unchanged content.
- Default `db_path` now follows `PALINODE_DIR` overrides more reliably.
- `palinode doctor --json` now emits only JSON on stdout.
- `/health` now reports live chunk and entity counts.
- Fresh-empty-database creation is refused when `memory_dir` already contains memories.
- Startup validation is stricter around `db_path`, `memory_dir`, and reindex concurrency.
- Several timestamp surfaces now use consistent UTC handling.
- `.gitignore` no longer hides legitimate code paths under `palinode/` and `examples/`.
- Worktree test resolution is more reliable for editable installs.

### Removed

- Root-level placeholder systemd unit files superseded by the version-controlled templates and installer under `deploy/systemd/`.

---

## [0.7.2] — 2026-04-26

Bug-fix release with small UX additions. Brings the public repo up to date with two production-impacting fixes (MCP array coercion, SessionEnd hook reasoning) plus search filters and structured session metadata. v0.8.0 remains reserved for a later major feature release.

### Added

- **`/search` filters and recency-only mode (#141)** — `types: [...]` and `since_days: N` are now honored. Empty query routes to a recency-only path that orders by `created_at desc` with no semantic ranking. Backed by a new `store.list_recent()` that pushes type filtering into SQL via `json_extract`. Downstream consumers that wanted "recent Insights" or "recent Decisions from the last 14 days" can now do it in a single call.
- **Structured `session_end` metadata (#145)** — `palinode_session_end` accepts `harness`, `cwd`, `model`, `trigger`, `session_id`, `duration_seconds`. Fields land in the daily-note text and the indexed file's frontmatter. If `project` is omitted but `cwd` is provided, the project slug auto-derives from the cwd's basename via the same slug rules `palinode init` uses.
- **`palinode_save` `ps=true` shortcut (#136)** — MCP parity with the CLI `--ps` flag. `palinode_save` accepts either an explicit `type` or `ps=true` (shorthand for ProjectSnapshot). Conflict between `ps=true` and a non-ProjectSnapshot `type` errors clearly rather than silently ignoring one.
- **Scope frontmatter parsing (#107)** — `scope`, `visibility`, `access` fields recognized in memory frontmatter. Parser-only in this release; search-time use lands in a follow-up.
- **CLI banner** — `palinode --version` and `palinode banner` print the ASCII density-gradient mark.
- **`docs/VALIDATION-STRATEGY.md` (#137)** — formalizes a four-layer model (Tool fired / Data on disk / Retrievable / Behavioral) for validating any cross-session feature, with PR-checklist template. Cross-linked from `docs/INSTALL-CLAUDE-CODE.md`.

### Fixed

- **MCP tolerates JSON-encoded array arguments (#147)** — some MCP transports double-encode array args as JSON strings. Previous behavior rejected with Pydantic 422 ("expected array, received string") on `palinode_session_end` and `palinode_save`, and silently corrupted the `paths` filter on `palinode_diff` (`",".join(string)` was joining char-by-char). New `_coerce_str_array` helper decodes JSON-array strings while passing native lists through unchanged.
- **SessionEnd hook reason filter (#149)** — the hook's README claimed a `clear` matcher that never existed in `settings.json`. Replaced with explicit script-side filtering via a new `PALINODE_HOOK_REASONS` env var. Default allowlist: `clear logout prompt_input_exit other`. Override to narrow (e.g. `"clear"`) or extend (`+resume`, `+bypass_permissions_disabled`).
- **Empty-transcript captures (#151)** — SessionEnd hook was capturing 0-message sessions despite `PALINODE_HOOK_MIN_MESSAGES=3`. Root cause: `grep -c '.'` on empty input emitted `"0"` and exited 1; the `|| echo "0"` fallback then appended another `"0"`, producing the literal three-byte string `"0\n0"` which made the integer test error and fall through. Fix: drop the `|| echo "0"` (grep always emits an integer regardless of exit), use `|| true` to absorb the non-zero, default to `0` if the pipeline produces nothing.
- **Test isolation** — full-suite test runs no longer hit 5 failures in `test_write_time` due to scope-chain reload state pollution.

### Documentation

- **SSH keepalive options for remote-stdio MCP (`docs/MCP-SETUP.md`, `docs/INSTALL-CLAUDE-CODE.md`)** — `ServerAliveInterval=30`, `ServerAliveCountMax=3`, and `TCPKeepAlive=yes` added to the example configs. This helps long-lived SSH-backed MCP sessions survive idle network drops and reconnect more cleanly after laptop sleep or WiFi changes.

### Tests

- 325 tests passing at release time.

---

## [0.5.0] — 2026-04-10

First tagged release. Persistent memory for AI agents with git-versioned markdown as source of truth, hybrid SQLite-vec + FTS5 search, and model-assisted consolidation applied as validated operations.

### Added

**Core storage and search**
- SQLite-vec vector store with BGE-M3 embeddings (1024d) via any OpenAI-compatible endpoint (Ollama, vLLM, etc.)
- Hybrid search: vector similarity + BM25 (FTS5) fused via reciprocal rank fusion
- Hash-on-read freshness validation — detects out-of-band file edits without a full reindex
- File watcher daemon with debounced reindex and fault isolation

**Consolidation and compaction**
- Schema-validated consolidation operations applied as reviewable git commits
- Weekly full-corpus consolidation with configurable LLM backend
- Nightly lightweight consolidation pass (`--nightly` flag) bounded to `UPDATE`/`SUPERSEDE` for safer incremental updates
- Model fallback chains — primary → fallback → fallback on timeout or HTTP error
- Prompt versioning system — extraction/compaction prompts stored as memory files with `active: true` frontmatter

**Interfaces (all four expose the same capabilities)**
- **MCP server** — Streamable HTTP transport (also supports stdio) with 18 tools. Stateless HTTP client, point it at any Palinode API server
- **REST API** — FastAPI on port 6340, 20+ endpoints covering search, save, diff, triggers, history, blame, rollback, consolidation, session-end, lint, migrate
- **CLI** — 26 commands wrapping the REST API via Click. TTY-aware (human output interactive, JSON when piped). Remote access via `PALINODE_API` env var
- **Plugin** — OpenClaw lifecycle hooks for agent frameworks with inject/extract patterns

**New MCP tools in this release**
- `palinode_lint` — scan memory for orphaned files, stale active files, missing frontmatter, potential contradictions
- `palinode_blame` / `palinode_history` / `palinode_rollback` — git-backed provenance tools
- `palinode_trigger` — register prospective triggers that inject memory files when matching context is detected
- `palinode_prompt` — list, read, and activate versioned LLM prompt files

**Capture and session management**
- `/session-end` endpoint — appends session summary to daily notes + one-liner to project status files
- Session-end hook for Claude Code — auto-captures sessions on exit, idempotent, non-blocking
- Entity extraction from daily notes with keyword fallback for untagged content

**Migration**
- `palinode migrate` — import existing markdown memory systems (OpenClaw format) with `--review` mode for dry-run inspection

**Security and hardening**
- Path validation on all file operations (rejects `..`, symlinks outside memory directory)
- Secret scrubbing on save path via configurable regex patterns
- Exclude-paths list prevents search results from surfacing files in `.secrets`, `credentials`, etc.

**Documentation**
- Architecture decision records covering the deterministic executor design
- Remote MCP setup guides for Claude Code, Claude Desktop, Cursor, Zed
- Example memory files (`examples/people/`, `examples/projects/`, `examples/decisions/`, `examples/insights/`)
- Compaction walkthrough (`examples/compaction-demo/`) — a memory file across 3 passes with blame + diff output

**Tests**
- 92 tests covering parser, store, executor, API, CLI, migration, and hybrid search

### Changed
- All inference is local by default. Cloud API keys (Gemini, OpenAI) are opt-in via environment variables
- REST API binds to `127.0.0.1` by default; set `PALINODE_API_HOST=0.0.0.0` to expose on LAN
- FastAPI uses lifespan protocol (deprecated `on_event` removed)
- Git commits stage only `*.md` files, never the SQLite journal/WAL/SHM

### Fixed
- Watcher no longer crashes the API server if the memory directory is temporarily unavailable
- CLI display keys match API response keys across all commands
- Migration tool correctly handles frontmatter with embedded colons

### Removed
- Deprecated SSE MCP transport (replaced by Streamable HTTP per canonical MCP SDK pattern)

---

## [0.1.0] — 2026-03-22

Initial public release. Minimum viable memory system.

### What worked at launch

- SQLite-vec vector store with BGE-M3 embeddings via Ollama
- File watcher daemon auto-indexing markdown on create/modify/delete
- FastAPI server with `/search`, `/save`, `/status`, `/reindex` endpoints
- Markdown parser with YAML frontmatter extraction and heading-level section chunking
- CLI with `search` and `stats` commands
- Plugin with core memory injection, topic-specific retrieval, and three tools (`palinode_search`, `palinode_save`, `palinode_status`)
- Session capture to daily notes on agent end
- Systemd user services for `palinode-api` (port 6340) and `palinode-watcher`

### Architecture decisions

| Decision | Choice | Rationale |
|---|---|---|
| Source of truth | Markdown files, git-versioned | Human-readable, survives everything |
| Vector store | SQLite-vec (embedded) | No server, matches file-based philosophy |
| Embeddings | BGE-M3 via Ollama | Local, private, strong on structured text |
| Prompts | Read from `specs/prompts/*.md` | Version-controlled, editable, diffable |

### Known limitations at 0.1.0

- No WAL mode on SQLite — concurrent writes can lock
- Session capture wrote raw text to daily notes (no LLM extraction)
- No consolidation scheduler
- No entity linking
- No MCP server (plugin-only integration)

All of these are addressed in 0.5.0.
