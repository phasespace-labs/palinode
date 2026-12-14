# Palinode Deployment Guide

Lessons from running Palinode in production across multiple machines with Claude Code, Claude Desktop, and Cursor.

## Architecture: one server, many clients

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│  Machine A   │     │  Machine B   │     │  Machine C   │
│  Claude Code │     │  Cursor      │     │  Claude Desk │
│              │     │              │     │              │
│  settings:   │     │  settings:   │     │  settings:   │
│  url: host   │     │  url: host   │     │  url: host   │
│  :6341/mcp   │     │  :6341/mcp   │     │  :6341/mcp   │
└──────┬───────┘     └──────┬───────┘     └──────┬───────┘
       │                    │                    │
       └────────────────────┼────────────────────┘
                            │ Streamable HTTP
                   ┌────────▼────────┐
                   │    Server       │
                   │  palinode-api   │  ← port 6340
                   │  palinode-mcp   │  ← port 6341
                   │  palinode-watch │
                   │  ~/.palinode/   │  ← memory files
                   │  .palinode.db   │  ← SQLite-vec
                   └─────────────────┘
```

Install Palinode on **one** machine (the server). Client machines need zero local install — they connect via MCP URL.

## Server setup

```bash
# Install
git clone https://github.com/phasespace-labs/palinode
cd palinode
python3 -m venv venv && source venv/bin/activate
pip install -e .

# Create memory directory
mkdir -p ~/.palinode && cd ~/.palinode && git init
export PALINODE_DIR=~/.palinode

# Configure embeddings (requires Ollama with bge-m3)
cp palinode.config.yaml.example ~/.palinode/palinode.config.yaml
# Edit: set embeddings.primary.url to your Ollama endpoint

# Run services
palinode-api     # FastAPI on :6340
palinode-mcp-http  # MCP Streamable HTTP on :6341
palinode-watcher   # File indexer
```

For production, run the processes as services: Docker Compose (`docker compose up -d` at the repo root — bundles Ollama and the model pull), systemd on Linux (`deploy/systemd/`), or launchd on macOS (`deploy/launchd/`). See the README's **Running as a service** section.

## Client setup

Add to `~/.claude/settings.json` (Claude Code) or `claude_desktop_config.json` (Claude Desktop):

```json
{
  "mcpServers": {
    "palinode": {
      "url": "http://your-server:6341/mcp"
    }
  }
}
```

That's it. No local install needed.

## Transport selection

| Transport | When to use | Config |
|-----------|------------|--------|
| **Streamable HTTP** | Remote server (recommended) | `"url": "http://host:6341/mcp"` |
| **stdio** | Local install, single machine | `"command": "palinode-mcp"` |
| ~~SSH tunnel~~ | Don't — disconnects unpredictably | — |

## SessionEnd hook (auto-capture)

Create `~/.claude/hooks/palinode-session-end.sh` to automatically capture every Claude Code session:

```bash
#!/bin/bash
set -euo pipefail

PALINODE_API="${PALINODE_API_URL:-http://your-server:6340}"

INPUT=$(cat)
TRANSCRIPT_PATH=$(echo "$INPUT" | jq -r '.transcript_path // empty')
CWD=$(echo "$INPUT" | jq -r '.cwd // empty')

if [ -z "$TRANSCRIPT_PATH" ] || [ ! -f "$TRANSCRIPT_PATH" ]; then
  exit 0
fi

# Claude Code transcript format:
#   User:      {type: "user", message: {role: "user", content: "text"}}
#   Assistant: {type: "assistant", message: {content: [{type: "text", text: "..."}]}}
MSG_COUNT=$(jq -r 'select(.type == "user") | .message.content // empty' \
  "$TRANSCRIPT_PATH" 2>/dev/null | grep -c '.' 2>/dev/null || echo "0")

if [ "$MSG_COUNT" -lt 3 ]; then
  exit 0
fi

PROJECT=$(basename "$CWD" 2>/dev/null || echo "unknown")
FIRST_PROMPT=$(jq -r 'select(.type == "user") | .message.content // empty' \
  "$TRANSCRIPT_PATH" 2>/dev/null | head -1 | cut -c1-200)

SUMMARY="Auto-captured session (${MSG_COUNT} messages). Topic: ${FIRST_PROMPT}"

curl -s -o /dev/null \
  -X POST "${PALINODE_API}/session-end" \
  -H "Content-Type: application/json" \
  -d "$(jq -n \
    --arg summary "$SUMMARY" \
    --arg project "$PROJECT" \
    --arg source "claude-code-hook" \
    '{summary: $summary, project: $project, source: $source, decisions: [], blockers: []}'
  )" \
  --connect-timeout 5 \
  --max-time 10 || true
```

Register it in your Claude Code user settings: `$CLAUDE_CONFIG_DIR/settings.json`
when `CLAUDE_CONFIG_DIR` is set (some launchers set it per profile),
`~/.claude/settings.json` otherwise. Keep the script in `~/.claude/hooks/` either
way: the command names it by that path.

`palinode init --hook`, run from your home directory, does both: it installs the
packaged scripts in `~/.claude/hooks/` and registers them in that settings file in
this user form, so they run in every project. Codex, Cursor and Antigravity have no
form that runs in every project, so `--codex-hook`, `--cursor-hooks` and
`--agy-hooks` refuse to run from your home directory. Run them in each project.

The registration:

```json
{
  "hooks": {
    "SessionEnd": [{
      "hooks": [{
        "type": "command",
        "command": "~/.claude/hooks/palinode-session-end.sh",
        "timeout": 35
      }]
    }]
  }
}
```

**Important:** The transcript format uses nested `message.content`, NOT top-level `content`. Using the wrong format causes silent failures (MSG_COUNT = 0, hook exits early).

## Ambient context search

When searching from a project directory, results from that project are automatically boosted. Configure in `palinode.config.yaml`:

```yaml
context:
  enabled: true
  boost: 1.5
  auto_detect: true       # project/{basename(cwd)} auto-detected
  project_map:             # explicit overrides (exact, case-sensitive name match)
    my-project: project/my-project
```

A request whose project resolves is also **isolated** to it: records tagged to a
different project are left out of search, the per-turn resolve and the
session-start prime (records tagged to no project stay). Project names compare
case-insensitively, and the curated `entity-aliases.yaml` in the memory directory
(the same file entity lookup already uses) makes every member of a `project/`
group count as its canonical project, both for the records' tags and for the
request's resolved project. Stored tags are not rewritten. `palinode doctor`
reports large project tags that neither that file, a `project_map` entry nor a
project record covers (`project_tags_unmapped`).

## Injection budgets

The same `context:` block caps what Palinode puts into a context window without
being asked. The two surfaces are budgeted separately — the startup payload is
paid once a session, the recall block on every message:

```yaml
context:
  injection_max_chars: 6000    # session-start digest (/context/prime,
  injection_max_tokens: 1500   # palinode_session_init, palinode prime)
  injection_by_client:         # optional per-client session-start budgets,
    codex: {max_chars: 3000}   # keyed by the client name the hook sends
  recall_max_chars: 3000       # per-turn recall block
  recall_max_tokens: 750
  core_gist_max_chars: 1500    # `palinode lint` flags core memories above this;
                               # a save setting core=true above it is refused
  core_default_ttl_days: 180   # expires_at stamped on a core save that gives none
  project_activity_days: 60    # the digest's Projects section counts writes over
                               # this window; the core review proposes pausing an
                               # active project with none in it
```

Tokens are estimated at 4 chars/token (an estimate, not a tokenizer); both caps
in a pair are enforced. Set a pair to `0` and that surface keeps only its own
line/count bounds — the pre-budget behaviour, byte for byte.

Over budget, the digest packs in priority order and degrades in one direction:
a plain row may be demoted to its gist and pointer, but a kept row never loses a
qualifier and a conflict never loses a side — conflict groups that do not fit
become one explicit `⚠ N conflicts omitted for budget — see …` stub that keeps
the source pointers. Omissions appear in the response's `_budget` object and as
a WARNING in the API log; nothing is trimmed silently.

Or set `PALINODE_PROJECT=project/my-project` as an env var.

Use `--no-context` on the CLI to disable: `palinode search "query" --no-context`

## Deployment checklist

- [ ] Server: palinode-api running on :6340
- [ ] Server: palinode-mcp-http running on :6341 (or stdio for local)
- [ ] Server: palinode-watcher running
- [ ] Server: Ollama with bge-m3 reachable
- [ ] Server: git initialized in PALINODE_DIR
- [ ] Client: MCP URL in settings.json
- [ ] Client: SessionEnd hook installed and tested
- [ ] Client: Verify with `palinode status` (CLI) or `palinode_status` (MCP tool)
- [ ] Test: `palinode_save` followed by `palinode_search` returns the saved memory
