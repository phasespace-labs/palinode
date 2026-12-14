# Palinode MCP Setup

Connect Palinode's MCP tools to your AI coding assistant. Two transport options:

| Transport | When to use | Key field |
|-----------|-------------|-----------|
| **Streamable HTTP** | Remote server, any IDE | `"url": "http://your-server:6341/mcp/"` |
| **stdio** | Local install, same machine | `"command": "palinode-mcp"` |

HTTP is recommended for remote setups — no SSH pipes, survives disconnects, works with every client.

**Per-client copy-pasteable install recipes** (Cursor, Windsurf, Continue, Cline, Zed) live in
[MCP-INSTALL-RECIPES.md](MCP-INSTALL-RECIPES.md). Each recipe includes the exact JSON/YAML
snippet, restart sequence, verification step, and troubleshooting table for that client.

---

## Prerequisites

- Palinode API running (`palinode-api` on port 6340)
- For HTTP transport: `palinode-mcp-http` *(serves streamable-HTTP at `/mcp/`)* running on port 6341 — `palinode-mcp-http --host 0.0.0.0 --port 6341` for remote clients; flags override `PALINODE_MCP_HTTP_HOST` / `PALINODE_MCP_HTTP_PORT`, which override the defaults (`127.0.0.1`, `6341`). A non-loopback bind requires `PALINODE_API_TOKEN` (or the explicit opt-out `PALINODE_API_ALLOW_UNAUTH=1`) — see [SECURITY.md](../SECURITY.md#the-mcp-http-transport)
- For stdio transport: `pip install -e .` so `palinode-mcp` is on PATH

---

## Claude Code

### Option 1: CLI (quickest)

```bash
# HTTP (remote)
claude mcp add palinode --transport http --url http://your-server:6341/mcp/

# stdio (local)
claude mcp add palinode -- palinode-mcp
```

### Option 2: Project config (`.mcp.json` in project root)

```json
{
  "mcpServers": {
    "palinode": {
      "type": "http",
      "url": "http://your-server:6341/mcp/"
    }
  }
}
```

> **URL note:** Always use the trailing slash (`/mcp/` not `/mcp`). Without it, the server issues a 307 redirect that strict MCP clients may reject.

### Option 3: Global config (`~/.claude/settings.json`)

```json
{
  "mcpServers": {
    "palinode": {
      "command": "palinode-mcp",
      "env": {
        "PALINODE_API_HOST": "your-server",
        "PALINODE_API_PORT": "6340"
      }
    }
  }
}
```

Restart Claude Code after editing config files. See [INSTALL-CLAUDE-CODE.md](INSTALL-CLAUDE-CODE.md) for the full guide including LaunchAgent setup and the session skill.

---

## Claude Desktop

Edit `claude_desktop_config.json`:
- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

**HTTP (remote, streamable-HTTP transport):**
```json
{
  "mcpServers": {
    "palinode": {
      "type": "http",
      "url": "http://your-server:6341/mcp/"
    }
  }
}
```

> `palinode-mcp-http` serves **streamable-HTTP** at `/mcp/`. Configure clients with `"type": "http"` (not `"type": "sse"`). Always include the trailing slash in the URL.

**stdio (local):**
```json
{
  "mcpServers": {
    "palinode": {
      "command": "palinode-mcp",
      "env": {
        "PALINODE_DIR": "/path/to/.palinode"
      }
    }
  }
}
```

Restart Claude Desktop after saving.

---

## Cursor, Windsurf, Continue, Cline, Zed

See **[MCP-INSTALL-RECIPES.md](MCP-INSTALL-RECIPES.md)** for complete per-client workflows
including exact config snippets, restart sequences, and troubleshooting blocks.

---

## Codex CLI

Add to `~/.codex/config.toml`:

```toml
[mcp_servers.palinode]
url = "http://your-server:6341/mcp/"
```

Codex CLI has no skills system. The full palinode MCP tool set is available in conversations once the server is reachable.

---

## Remote setup via SSH (stdio fallback)

If your IDE only supports stdio and you need remote access, pipe over SSH:

```json
{
  "mcpServers": {
    "palinode": {
      "command": "ssh",
      "args": [
        "-o", "StrictHostKeyChecking=no",
        "-o", "BatchMode=yes",
        "-o", "ServerAliveInterval=30",
        "-o", "ServerAliveCountMax=3",
        "-o", "TCPKeepAlive=yes",
        "youruser@your-server",
        "PALINODE_DIR=~/.palinode palinode-mcp"
      ]
    }
  }
}
```

Requires passwordless SSH (`ssh-copy-id youruser@your-server`). HTTP transport is preferred when available.

The three `ServerAlive*` / `TCPKeepAlive` options keep the SSH session alive across NAT/relay idle timeouts (especially common when piping through a VPN like Tailscale). Without them, the MCP connection silently dies after a few minutes of inactivity and you'll see `Connection reset by peer` in the IDE's MCP logs. The keepalives also let SSH detect a dead connection within ~90s after laptop sleep / WiFi change, so the IDE's reconnect logic kicks in faster.

---

## Environment variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `PALINODE_DIR` | `~/.palinode` | Memory file directory |
| `PALINODE_API_HOST` | `127.0.0.1` | API server host (MCP connects here) |
| `PALINODE_API_PORT` | `6340` | API server port |
| `PALINODE_MCP_HTTP_HOST` | `127.0.0.1` | Bind address for HTTP MCP server (`palinode-mcp-http --host …` overrides it). Non-loopback requires `PALINODE_API_TOKEN` or `PALINODE_API_ALLOW_UNAUTH=1` — the transport refuses to start otherwise. |
| `PALINODE_MCP_HTTP_PORT` | `6341` | Port for HTTP MCP server (`palinode-mcp-http --port …` overrides it) |
| `PALINODE_MCP_SURFACE` | `core` | MCP tool surface: `core` (the default) serves the 12 hot-path tools and refuses any other tool, even one a client calls by name; `full` serves every tool. Same as `tool_surface` in the config. An HTTP client can narrow a `full` server to `core` for itself with the `X-Palinode-Surface: core` header, for example in one repo's MCP config; it can never widen a `core` server |
| `PALINODE_MCP_READ_ONLY` | _(unset)_ | `1` runs this MCP server read-only: it lists only the tools annotated read-only and refuses every other tool, even by name. Same as `mcp_read_only: true` in the config. A malformed value turns read-only mode on. See [AGENTS-AND-BOTS.md](AGENTS-AND-BOTS.md#a-read-only-bot-a-read-only-instance) |
| `PALINODE_MCP_CLIENT_TOKEN` / `_FILE` | _(unset)_ | A token for this HTTP MCP instance only: it gates `/mcp/` in place of `PALINODE_API_TOKEN`, which the process keeps for its own API calls. Give it to a bot with a read-only instance. An unreadable `_FILE` stops the server from starting |
| `PALINODE_PROJECT` | _(auto-detect from CWD)_ | Pins the project for this process: every recall call resolves it — session init, context prime and ambient search alike — ahead of repository/CWD detection. A per-call `project` argument still wins. Must be a slug or a `project/<slug>` ref; anything else is refused, not ignored. |
| `PALINODE_API_TOKEN` | _(unset)_ | Bearer token for the API **and** the HTTP MCP server (which has no token of its own — it gates `/mcp/` with this and sends the same token on its own calls to the API). **Required** when `PALINODE_API_HOST` or `PALINODE_MCP_HTTP_HOST` is non-loopback — the server refuses to start otherwise (see [SECURITY.md](../SECURITY.md#api-authentication)). |
| `PALINODE_API_ALLOW_UNAUTH` | _(unset)_ | Set to `1` to let the API and the HTTP MCP server start token-less on a non-loopback bind (network-isolated hosts only). One knob for both; each warns on every start. |
| `PALINODE_API_BIND_INTENT` | _(unset)_ | Set to `public` to confirm intentional public exposure and suppress the non-loopback bind warning. Requires `PALINODE_API_TOKEN`. |

> **Deprecated names.** `palinode-mcp-sse` (console script) and `PALINODE_MCP_SSE_HOST` / `PALINODE_MCP_SSE_PORT` (env vars) are accepted as aliases for `palinode-mcp-http` and `PALINODE_MCP_HTTP_HOST` / `PALINODE_MCP_HTTP_PORT`, log a deprecation warning at startup, and will be removed in a future release. When both names are set, the `_HTTP_` name wins. Migrate systemd/nix units by editing `ExecStart`, then `systemctl daemon-reload`.

---

## Available tools

A default install serves the 12 `core` tools: `palinode_session_init`,
`palinode_search`, `palinode_save`, `palinode_read`, `palinode_list`,
`palinode_session_end`, `palinode_status`, `palinode_push`,
`palinode_entities`, `palinode_trigger`, `palinode_ingest` and
`palinode_doctor`. Set `PALINODE_MCP_SURFACE=full` (or `tool_surface: full`)
for every tool below. `palinode doctor` reports what each surface costs in
schema tokens.

| Tool | What it does |
|------|-------------|
| `palinode_session_init` | Session-start context digest: resolved project scope, core memories, recent decisions, open action items |
| `palinode_search` | Semantic + keyword hybrid search over memory; `resolve: linked\|full` attaches bounded replacement / conflict / support evidence per hit with explicit coverage, plus a resolution — a current answer, an unresolved conflict with both sides, or insufficient evidence |
| `palinode_resolve` | Bounded resolution: what memory holds *right now* for a question or one record — the assertions that stand with their source revisions, what replaced what, conflicts with every side intact, and what is explicitly unknown, under an output budget that can shrink the answer but never settle a conflict |
| `palinode_save` | Write a new memory item (persists to git); `path` names the file to write in place of `<category>/<slug>.md` |
| `palinode_ingest` | Fetch a URL and save as research reference |
| `palinode_status` | Health check + index stats |
| `palinode_list` | List memory files by category, frontmatter (`where`) or file-name glob (`name`); `sort: recent` is newest first by `last_updated`, else `created_at`, and `since_days` keeps the last N days. Each row shows its `last_updated` date. Recall's newest snapshot and session-end note: `name: "*-snapshot-*"` and `name: "session-end-*"`, each with `sort: recent`; neither matches a `compaction-checkpoint-*` |
| `palinode_read` | Read a specific memory file |
| `palinode_entities` | Entity graph traversal |
| `palinode_history` | Git history of a memory file; `detail="full"` adds per-commit diffs |
| `palinode_blame` | Per-line provenance for a memory file |
| `palinode_trace` | Composed provenance lineage for a memory file: sources, saved/changed commits, supersession, typed links, recall |
| `palinode_explain` | Explain one delivery by its receipt reference: what was supplied, at which revisions, under which scope — and what was never recorded |
| `palinode_diff` | What changed across memory in the last N days |
| `palinode_rollback` | Revert a memory file to a previous version |
| `palinode_push` | Push memory changes to remote git |
| `palinode_lint` | Scan for orphaned files, contradictions, stale content |
| `palinode_review` | Advisory project-memory review: composes health signals, proposes corrective ops (read-only). `core: true` reviews the core set: one proposed op per core memory |
| `palinode_corrections` | List correction candidates mined from harness transcripts — proposals only, nothing applied |
| `palinode_correction_preview` | Show what correcting or retiring one memory would change — reads only, returns the revision `apply` requires back |
| `palinode_correction_apply` | Apply a previewed correction; needs `confirm` and the preview's revision, refuses a stale or ambiguous target |
| `palinode_correction_dismiss` | Record that a correction candidate was reviewed and declined, with its reason |
| `palinode_correction_undo` | Preview (default) or apply the undo of a correction — restores the previous assertion, deletes no history |
| `palinode_trigger` | Register prospective memory triggers |
| `palinode_prompt` | Manage versioned LLM prompt files |
| `palinode_consolidate` | Run memory consolidation (long-running — see below) |
| `palinode_archive` | Retire one specific memory — archive it, or supersede it with a named replacement |
| `palinode_restore` | Bring an archived memory back into default recall — the inverse of `palinode_archive` |
| `palinode_unretract` | Withdraw one preference's mention-level retraction from one memory |
| `palinode_forget_withdraw` | Take a forget request back — restore what it archived, un-strike what it retracted |
| `palinode_archive_expired` | Archive ephemeral memories whose TTL has expired |
| `palinode_session_end` | Capture session outcomes to daily notes |
| `palinode_project_init` | Create a project's record (`projects/<slug>.md`) and the status file consolidation compacts into; leaves an existing file untouched |
| `palinode_dedup_suggest` | Pre-write check: existing files semantically near a draft (Obsidian wiki contract) |
| `palinode_orphan_repair` | Given a broken `[[wikilink]]`, return semantically near candidate targets |
| `palinode_cluster_neighbors` | Given a file path, return semantically related files NOT already wikilinked to or from it |
| `palinode_topic_coverage` | Given a topic phrase, check whether any wiki page already covers it |
| `palinode_doctor` | Fast diagnostic pass — checks paths, services, config, and index health |
| `palinode_doctor_deep` | Full diagnostic with canary write test (~10–15s) |
| `palinode_depends` | Dependency tree for a milestone/task slug; `unblocked=true` lists ready-to-start items |

### `palinode_consolidate` can outlast your client

A consolidation pass calls the LLM once per project group, and the server gives each call up to 600 s. The MCP server therefore waits `PALINODE_CONSOLIDATE_TIMEOUT` seconds (default 900) instead of the 30 s it uses for deterministic routes — but **your MCP client applies its own tool-call timeout on top of that, and it is usually shorter**. Either way the pass is not cancelled: the API runs it to completion, holds `.palinode/consolidation.lock` until it finishes (so a retry returns 409), and writes the result to the API log and `logs/consolidation.log`. When Palinode's own budget is the one exceeded, the tool returns `{"status": "timeout", "server_still_running": true, …}` saying exactly that rather than a bare error. For a store large enough to hit the ceiling regularly, run the pass from cron or `palinode consolidate` rather than from a chat client.

### Obsidian wiki-maintenance tools

The four tools `palinode_dedup_suggest`, `palinode_orphan_repair`, `palinode_cluster_neighbors`, and `palinode_topic_coverage` are part of the Obsidian integration's wiki-maintenance contract. They give the LLM cheap embedding-based checks: "does a near-duplicate already exist?", "this `[[wikilink]]` has no target — what's the right file to point at?", "what related pages have no wikilink yet?", and "is this topic already covered?". All four are MCP-callable from any compatible client and are documented in detail in [OBSIDIAN.md](OBSIDIAN.md#the-embedding-tools), including default similarity thresholds and the embedding-text preprocessing that runs before comparison.

---

## Verify it works

After setup, ask your assistant:

```
Use palinode_status to check memory health
```

You should see file counts, index size, and embedding model info. Then try:

```
Search palinode for "recent project decisions"
```

If the status check fails, verify:
1. `palinode-api` is running and reachable (`curl http://your-server:6340/status`)
2. For HTTP transport: `palinode-mcp-http` *(serves streamable-HTTP at `/mcp/`)* is running (`curl http://your-server:6341/mcp/`)
3. For stdio: `palinode-mcp` is on PATH (`which palinode-mcp`)
4. `PALINODE_DIR` exists and contains at least one `.md` file

If the MCP tools appear but your changes aren't taking effect after a config edit, you may have edited the wrong config file. Each client reads a different path:

```bash
palinode mcp-config --diagnose
```

See [MCP-CONFIG-HOMES.md](MCP-CONFIG-HOMES.md) for the full canonical-location reference.
