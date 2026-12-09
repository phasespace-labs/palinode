#!/bin/bash
# palinode-hook-version: 0.27.0
# palinode-post-compact.sh — save Claude Code's compaction summary as a checkpoint.
#
# Fires on Claude Code PostCompact (manual /compact and auto-compaction). The
# hook input carries `compact_summary`, the summary Claude Code wrote of the
# conversation so far. This saves it as one ProjectSnapshot per session, slug
# compaction-checkpoint-<session_id>, so a long session has a recent
# checkpoint long before it reaches SessionEnd. A later compaction in the same
# session replaces it in place; git keeps the earlier versions.
#
# It writes no daily note, status line or session-end entry, and the record is
# not core memory. The summary is a model's account of the session, so it is
# saved as epistemic: inference, under a header saying that approvals and
# instructions recorded in it applied to that session only.
#
# Fail-silent by design. Gated by the same persisted capture controls as the
# SessionEnd hook: a denial or unavailable service exits before anything is
# sent, and the API rechecks a capture pause at write time.
#
# Install: `palinode init --hook` copies this to .claude/hooks/ and registers
# it on PostCompact, synchronously: Claude Code cancels an async hook.

set -euo pipefail

# No jq → no way to parse the hook payload or build JSON. Bail silently.
command -v jq >/dev/null 2>&1 || exit 0

PALINODE_API="${PALINODE_API_URL:-http://localhost:6340}"
# Max time (seconds) each curl call may run. The hook's settings.json timeout
# must be greater than this value.
HOOK_TIMEOUT="${PALINODE_HOOK_TIMEOUT:-30}"
# Longest summary body saved, in characters. A longer one is cut with a marker.
MAX_CHARS="${PALINODE_HOOK_COMPACT_MAX_CHARS:-32000}"
case "$MAX_CHARS" in
  ''|*[!0-9]*) MAX_CHARS=32000 ;;
esac

# Optional bearer auth for token-protected deployments (PALINODE_API_TOKEN).
# The ${AUTH[@]+…} expansion is the bash-3.2-safe empty-array idiom (set -u).
AUTH=()
if [ -n "${PALINODE_API_TOKEN:-}" ]; then
  AUTH=(-H "Authorization: Bearer ${PALINODE_API_TOKEN}")
fi

INPUT=$(cat)
TRANSCRIPT_PATH=$(echo "$INPUT" | jq -r '.transcript_path // empty' 2>/dev/null) || exit 0
CWD=$(echo "$INPUT" | jq -r '.cwd // empty' 2>/dev/null) || exit 0
SESSION_ID=$(echo "$INPUT" | jq -r '.session_id // empty' 2>/dev/null) || exit 0
SUMMARY_LEN=$(echo "$INPUT" | jq -r '.compact_summary // "" | length' 2>/dev/null) || exit 0

# The session id names the checkpoint, and an empty summary has nothing to keep.
[ -n "$SESSION_ID" ] || exit 0
[ "${SUMMARY_LEN:-0}" -gt 0 ] || exit 0

# Repository identity, sent the way the session-start and per-prompt hooks
# send it, so a checkpoint lands in the project its session reads. A linked git
# worktree (an agent's .claude/worktrees/<task>, a workspace beside the
# repository) is named after its task, and a server on another machine cannot
# run git here to find out which repository it is. Send the main worktree's
# root instead: the parent of the shared git dir.
#
# A directory git places in no repository at all (a sandbox copy, a scratch
# directory) has no identity to send. The hook says so (git_identity: false),
# and the checkpoint is saved under no project rather than one named after the
# directory, unless PALINODE_PROJECT or the server's project_map names one.
# Best effort and local-only: without git, nothing is claimed either way.
SESSION_CWD="$CWD"
GIT_IDENTITY=""
if [ -n "$CWD" ] && command -v git >/dev/null 2>&1; then
  COMMON_DIR=$(git -C "$CWD" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || COMMON_DIR=""
  case "$COMMON_DIR" in
    */.git) CWD="${COMMON_DIR%/.git}" ;;
  esac
  if [ -z "$COMMON_DIR" ] && [ -d "$CWD" ]; then
    case "$(LC_ALL=C git -C "$CWD" rev-parse --git-dir 2>&1)" in
      *"not a git repository"*) GIT_IDENTITY=false ;;
    esac
  fi
fi
# The server may be on another machine and cannot see this environment, so an
# explicit PALINODE_PROJECT travels with the request, as on the recall hooks.
CLIENT_PROJECT="${PALINODE_PROJECT:-}"
CLIENT_PROJECT="${CLIENT_PROJECT#project/}"
CLIENT_SCOPE=$(jq -n --arg cwd "$CWD" --arg project "$CLIENT_PROJECT" '
  {cwd: $cwd} + (if $project != "" then {project: $project} else {} end)') || exit 0

control_check() {
  curl -sS -f \
    -X POST "${PALINODE_API}/controls/check" \
    ${AUTH[@]+"${AUTH[@]}"} \
    -H "Content-Type: application/json" \
    -d "$1" \
    --connect-timeout 2 \
    --max-time "${HOOK_TIMEOUT}" 2>/dev/null
}
allowed() {
  [ "$(echo "$1" | jq -r 'if .allowed == true then "yes" else "no" end' 2>/dev/null)" = "yes" ]
}

# This preflight intentionally precedes sending any summary text. A malformed
# or unavailable response fails closed without emitting user content.
CONTROL_PAYLOAD=$(jq -n --argjson scope "$CLIENT_SCOPE" \
  --arg source_path "$TRANSCRIPT_PATH" --arg git_identity "$GIT_IDENTITY" \
  '{action: "capture", source_path: $source_path, automatic: true} + $scope
   + (if $git_identity == "false" then {git_identity: false} else {} end)') || exit 0
if ! CONTROL=$(control_check "$CONTROL_PAYLOAD"); then
  # An API older than 0.27.0 refuses the git_identity field. Ask it again
  # without the field; it then resolves the directory as it always has.
  [ "$GIT_IDENTITY" = "false" ] || exit 0
  CONTROL=$(control_check "$(echo "$CONTROL_PAYLOAD" | jq -c 'del(.git_identity)')") || exit 0
fi
allowed "$CONTROL" || exit 0
PROJECT=$(echo "$CONTROL" | jq -r '.project // empty' 2>/dev/null) || exit 0
# The repository root is checked above. The directory the session ran in is
# checked as well, so an exclusion that covers a worktree but not its
# repository still stops the checkpoint before any summary text is sent.
if [ "$SESSION_CWD" != "$CWD" ]; then
  SESSION_CONTROL=$(control_check "$(echo "$CONTROL_PAYLOAD" | jq -c --arg cwd "$SESSION_CWD" '.cwd = $cwd')") || exit 0
  allowed "$SESSION_CONTROL" || exit 0
fi

NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ)

# The whole payload is built inside jq from the hook input, so the summary
# never passes through shell word-splitting or quoting.
PAYLOAD=$(echo "$INPUT" | jq -c \
  --arg project "$PROJECT" --arg now "$NOW" --argjson max "$MAX_CHARS" '
  # Claude Code wraps its summary in <analysis>…</analysis> and
  # <summary>…</summary> lines. A closing </summary> left at the end of the
  # content is what the API refuses as tool-envelope markup, so whole-line
  # wrapper tags become Markdown headings before the save.
  (.compact_summary | split("\n") | map(
      if test("^\\s*<analysis>\\s*$") then "## Analysis"
      elif test("^\\s*<summary>\\s*$") then "## Summary"
      elif test("^\\s*</(analysis|summary)>\\s*$") then ""
      else . end) | join("\n")) as $summary
  | .session_id as $sid
  | (.trigger // "unknown") as $trigger
  | (if ($summary | length) > $max
     then $summary[0:$max] + "\n\n[Truncated: kept \($max) of \($summary | length) characters.]"
     else $summary end) as $body
  | {
      type: "ProjectSnapshot",
      slug: ("compaction-checkpoint-" + $sid),
      title: ("Compaction checkpoint, Claude Code session " + $sid[0:8]),
      content: ("Automatic checkpoint from Claude Code. When session `\($sid)` compacted"
        + " (\($trigger), \($now)), Claude Code wrote the summary below of the"
        + " conversation up to that point. Nobody reviewed it. Approvals,"
        + " instructions and plans recorded in it applied to that session only;"
        + " they are not standing permission.\n\n---\n\n" + $body),
      epistemic: "inference",
      source: "claude-code-compaction",
      metadata: {
        session_id: $sid,
        compaction_trigger: $trigger,
        compacted_at: $now,
        harness: "claude-code"
      }
    }
  + (if $project != "" then {project: $project} else {} end)' 2>/dev/null) || exit 0

# Dry-run: print what would be POSTed and write nothing.
# PALINODE_HOOK_DRYRUN=1 to enable.
if [ "${PALINODE_HOOK_DRYRUN:-0}" = "1" ]; then
  echo "[palinode-post-compact DRYRUN] would POST ${PALINODE_API}/save"
  echo "$PAYLOAD"
  exit 0
fi

# No fallback file on failure: a 403 may mean capture was paused after the
# preflight, and a summary written to disk would outlive that decision.
printf '%s' "$PAYLOAD" | curl -sS -o /dev/null -f \
    -X POST "${PALINODE_API}/save" \
    ${AUTH[@]+"${AUTH[@]}"} \
    -H "Content-Type: application/json" \
    --data-binary @- \
    --connect-timeout 5 \
    --max-time "${HOOK_TIMEOUT}" 2>/dev/null || true

exit 0
