#!/bin/bash
# palinode-hook-version: 0.27.0
# palinode-session-end.sh — Auto-capture Claude Code and Codex sessions to Palinode.
#
# Fires on SessionEnd (including /clear, logout, exit). Reads the transcript
# from stdin JSON, extracts a minimal summary, and POSTs to palinode-api.
#
# Fail-silent by design — never block Claude Code exit. Automatic capture is
# gated by the persisted control service; a denial or unavailable service exits
# before reading a transcript and never writes a content-bearing fallback.
#
# Install:
#   1. Copy to .claude/hooks/palinode-session-end.sh (or ~/.claude/hooks/…)
#   2. chmod +x .claude/hooks/palinode-session-end.sh
#   3. Register in .claude/settings.json — see ./settings.json in this dir.
#
# Or just run: `palinode init` — it installs all of this for you.

set -euo pipefail

PALINODE_API="${PALINODE_API_URL:-http://localhost:6340}"
MIN_MESSAGES="${PALINODE_HOOK_MIN_MESSAGES:-3}"
# Max time (seconds) the curl POST is allowed to run.  Raise with
# PALINODE_HOOK_TIMEOUT if your host is slow (cold Ollama, WAN Tailscale, NFS).
# The Claude Code hook runner timeout in settings.json must be > this value.
HOOK_TIMEOUT="${PALINODE_HOOK_TIMEOUT:-30}"

# Reasons to capture on. Default broad: clear, logout, normal exit (other),
# and non-interactive EOF. Override with PALINODE_HOOK_REASONS to narrow
# (e.g. "clear") or extend (add "resume" / "bypass_permissions_disabled").
# See https://code.claude.com/docs/en/hooks.md for the full reason list.
ALLOWED_REASONS="${PALINODE_HOOK_REASONS:-clear logout prompt_input_exit other}"

# Optional bearer auth for token-protected deployments (PALINODE_API_TOKEN).
# The ${AUTH[@]+…} expansion is the bash-3.2-safe empty-array idiom (set -u).
AUTH=()
if [ -n "${PALINODE_API_TOKEN:-}" ]; then
  AUTH=(-H "Authorization: Bearer ${PALINODE_API_TOKEN}")
fi

INPUT=$(cat)
TRANSCRIPT_PATH=$(echo "$INPUT" | jq -r '.transcript_path // empty')
CWD=$(echo "$INPUT" | jq -r '.cwd // empty')
SESSION_ID=$(echo "$INPUT" | jq -r '.session_id // empty')
SOURCE_REASON=$(echo "$INPUT" | jq -r '.source // .reason // "other"')

# Repository identity, sent the way the session-start and per-prompt hooks
# send it, so a capture lands in the project its session reads. A linked git
# worktree (an agent's .claude/worktrees/<task>, a workspace beside the
# repository) is named after its task, and a server on another machine cannot
# run git here to find out which repository it is. Send the main worktree's
# root instead: the parent of the shared git dir.
#
# A directory git places in no repository at all (a sandbox copy, a scratch
# directory) has no identity to send. The hook says so (git_identity: false),
# and the capture is saved under no project rather than one named after the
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
  {cwd: $cwd} + (if $project != "" then {project: $project} else {} end)')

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

# This preflight intentionally precedes every transcript operation. A malformed
# or unavailable response fails closed without emitting user content.
CONTROL_PAYLOAD=$(jq -n --argjson scope "$CLIENT_SCOPE" \
  --arg source_path "$TRANSCRIPT_PATH" --arg git_identity "$GIT_IDENTITY" \
  '{action: "capture", source_path: $source_path, automatic: true} + $scope
   + (if $git_identity == "false" then {git_identity: false} else {} end)')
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
# repository still stops the capture before the transcript is read.
if [ "$SESSION_CWD" != "$CWD" ]; then
  SESSION_CONTROL=$(control_check "$(echo "$CONTROL_PAYLOAD" | jq -c --arg cwd "$SESSION_CWD" '.cwd = $cwd')") || exit 0
  allowed "$SESSION_CONTROL" || exit 0
fi

# Drop reasons we're not capturing. Word-boundary match on a space-padded
# allowlist so substrings (e.g. "log" in "logout") don't false-positive.
case " $ALLOWED_REASONS " in
  *" $SOURCE_REASON "*) ;;
  *) exit 0 ;;
esac

# No transcript → nothing to capture.
if [ -z "$TRANSCRIPT_PATH" ] || [ ! -f "$TRANSCRIPT_PATH" ]; then
  exit 0
fi

# Codex (`palinode init --codex-hook`) runs this same script on its SessionEnd
# event, whose transcript is a Codex rollout (first line `session_meta`).
# Rewrite it into the Claude Code shape everything below reads: each user input
# and each `*_call_output` becomes a user turn (so the triviality gate counts
# alike), each agent message an assistant turn, and a palinode_session_end
# call a tool_use. `source_path` stays the real transcript path. Codex caps a
# SessionEnd hook at 3 seconds, so keep its registered timeout at 3.
READ_PATH="$TRANSCRIPT_PATH"
CLIENT_SOURCE="claude-code-hook"
if jq -e -n 'input | .type == "session_meta"' "$TRANSCRIPT_PATH" >/dev/null 2>&1; then
  CLIENT_SOURCE="codex-hook"
  READ_PATH=$(mktemp "${TMPDIR:-/tmp}/palinode-codex-transcript.XXXXXX") || exit 0
  trap 'rm -f "$READ_PATH"' EXIT
  jq -c '(.payload // {}) as $p
    | if .type == "event_msg" and $p.type == "item_completed" and $p.item.type == "UserMessage" then
        {type: "user", message: {content: [ $p.item.content[]? | select(.text != null) | {type: "text", text: .text} ]}}
      elif .type == "event_msg" and $p.type == "item_completed" and $p.item.type == "AgentMessage" then
        {type: "assistant", message: {content: [ $p.item.content[]? | select(.text != null) | {type: "text", text: .text} ]}}
      elif .type == "response_item" and (($p.type // "") | test("_call_output$")) then
        {type: "user", message: {content: [ {type: "tool_result"} ]}}
      elif .type == "response_item" and (($p.name // "") | test("palinode_session_end$")) then
        {type: "assistant", message: {content: [ {type: "tool_use", name: $p.name} ]}}
      elif .type == "event_msg" and (($p.invocation.tool // "") == "palinode_session_end") then
        {type: "assistant", message: {content: [ {type: "tool_use", name: "palinode_session_end"} ]}}
      elif .type == "event_msg" and $p.type == "item_completed" and ($p.item.type // "") == "McpToolCall"
           and (($p.item.tool // "") == "palinode_session_end") then
        {type: "assistant", message: {content: [ {type: "tool_use", name: "palinode_session_end"} ]}}
      else empty end' "$TRANSCRIPT_PATH" > "$READ_PATH" 2>/dev/null || exit 0
fi

# Skip-if-/wrap-ran (floor/ceiling): if the human already ran /wrap this
# session, the transcript holds a `palinode_session_end` tool call (Claude
# Code records it as `mcp__<server>__palinode_session_end`). That
# agent-authored capture (summary + decisions + blockers, each with a why) is
# strictly richer than this deterministic floor, so writing the floor too just
# duplicates. Skip. Override with PALINODE_HOOK_FORCE=1 to capture regardless.
if [ "${PALINODE_HOOK_FORCE:-0}" != "1" ] \
   && jq -e -s 'any(.[]; .type == "assistant"
       and any(.message.content[]?; .type == "tool_use"
           and ((.name // "") | test("^(mcp__.+__)?palinode_session_end$"))))' \
       "$READ_PATH" >/dev/null 2>&1; then
  exit 0
fi

# Claude Code transcript format (JSONL):
#   user:      {type: "user", message: {role: "user", content: "text"}}
#   assistant: {type: "assistant", message: {content: [{type: "text", text: "..."}]}}
#
# All extractions use `jq -s` (slurp) so all reductions happen INSIDE jq.
# Earlier versions piped `jq | head -1` and `jq | grep -c '.'`, which was
# fragile under `set -o pipefail`: the downstream consumer exits early, the
# next jq write hits a closed pipe → SIGPIPE → pipefail aborts the script.
# Slurping reads JSONL lines into an array; map+filter+slice runs without an
# early-exit downstream consumer, eliminating the SIGPIPE class entirely.
MSG_COUNT=$(jq -r -s 'map(select(.type == "user") | .message.content // empty) | length' \
  "$READ_PATH" 2>/dev/null || echo 0)
MSG_COUNT=${MSG_COUNT:-0}

# Skip trivial sessions (few messages = not worth a memory).
if [ "$MSG_COUNT" -lt "$MIN_MESSAGES" ]; then
  exit 0
fi

# The first human ask is a *topic hint*, not content — and in Claude Code it is
# routinely wrapped in harness markup (slash-command expansion, system
# reminders, bash/IDE blocks). Left in, that markup is embedded and indexed as
# though it were what the session was about. Strip it here, at the
# source: wrapper blocks whose body is machinery lose the whole block; the
# command-name tags lose only the tags, keeping the human-meaningful text.
#
# The topic is the first user turn that still has human text after stripping,
# not blindly the first user turn: after /clear the transcript opens with a
# harness-generated (`isMeta`) <local-command-caveat> turn, then the bare
# `/clear` invocation, and only then the real ask. So: skip `isMeta`
# turns, drop the caveat block whole, treat a command invocation with empty
# args as no text, read only `text` blocks from block-array content (a
# tool_result turn has no human text), and take the first non-empty result.
# `|| echo ""` keeps a jq failure from tripping `set -e`.
FIRST_PROMPT=$(jq -r -s '
    [ .[] | select(.type == "user" and .isMeta != true) | .message.content // empty
      | if type == "string" then .
        elif type == "array" then [ .[] | select(type == "object" and .type == "text") | .text // "" ] | join(" ")
        else tojson end
      | gsub("<local-command-caveat>.*?</local-command-caveat>"; ""; "s")
      | gsub("<system-reminder>.*?</system-reminder>"; ""; "s")
      | gsub("<local-command-std(out|err)>.*?</local-command-std(out|err)>"; ""; "s")
      | gsub("<bash-(input|stdout|stderr)>.*?</bash-(input|stdout|stderr)>"; ""; "s")
      | if test("<command-name>") and (gsub("<command-(name|message)>[^<]*</command-(name|message)>|<command-args>\\s*</command-args>"; "") | test("^\\s*$")) then "" else . end
      | gsub("</?(command-message|command-name|command-args|user-prompt-submit-hook|ide_selection|ide_opened_file)>"; " ")
      | gsub("\\s+"; " ") | sub("^ +"; "") | sub(" +$"; "")
      | select(length > 0) ] | .[0] // ""' \
  "$READ_PATH" 2>/dev/null | cut -c1-200 || echo "")

# Keep the last assistant reply with text, ignoring tool calls.
ENDING_MAX_CHARS="${PALINODE_HOOK_ENDING_MAX_CHARS:-2000}"
case "$ENDING_MAX_CHARS" in
  *[!0-9]*) ENDING_MAX_CHARS=2000 ;;
esac
ENDING=""
if [ "$ENDING_MAX_CHARS" != "0" ]; then
  ENDING=$(jq -r -s --arg cap "$ENDING_MAX_CHARS" '
    [ .[] | select(.type == "assistant")
      | [ .message.content[]? | select(.type == "text") | .text // "" ] | join(" ")
      | gsub("<local-command-caveat>.*?</local-command-caveat>"; ""; "s")
      | gsub("<system-reminder>.*?</system-reminder>"; ""; "s")
      | gsub("<local-command-std(out|err)>.*?</local-command-std(out|err)>"; ""; "s")
      | gsub("<bash-(input|stdout|stderr)>.*?</bash-(input|stdout|stderr)>"; ""; "s")
      | if test("<command-name>") and (gsub("<command-(name|message)>[^<]*</command-(name|message)>|<command-args>\\s*</command-args>"; "") | test("^\\s*$")) then "" else . end
      | gsub("</?(command-message|command-name|command-args|user-prompt-submit-hook|ide_selection|ide_opened_file)>"; " ")
      | gsub("\\s+"; " ") | sub("^ +"; "") | sub(" +$"; "")
      | select(length > 0) ] | .[-1] // ""
      | ($cap | tonumber) as $limit
      | length as $total
      | if $limit == 0 then ""
        elif $total > $limit then .[:$limit] + "\n[Truncated: kept \($limit) of \($total) characters.]"
        else . end
      | gsub("<"; "‹") | gsub(">"; "›")' \
    "$READ_PATH" 2>/dev/null || echo "")
fi

SUMMARY="Auto-captured (${SOURCE_REASON}, ${MSG_COUNT} messages). Topic: ${FIRST_PROMPT}"
if [ -n "$ENDING" ]; then
  SUMMARY="${SUMMARY}
Ending: ${ENDING}"
fi

# The project is the one the preflight resolved; none is sent when it resolved
# none. `cwd` is the directory the session ran in, for the record.
PAYLOAD=$(jq -n \
  --arg summary "$SUMMARY" \
  --arg project "$PROJECT" \
  --arg source "$CLIENT_SOURCE" \
  --arg cwd "$SESSION_CWD" \
  --arg source_path "$TRANSCRIPT_PATH" \
  --arg session_id "$SESSION_ID" \
  --arg git_identity "$GIT_IDENTITY" \
  '{summary: $summary, source: $source, cwd: $cwd,
    source_path: $source_path, session_id: $session_id,
    trigger: "session-end-hook", automatic: true,
    decisions: [], blockers: []}
   + (if $project != "" then {project: $project} else {} end)
   + (if $git_identity == "false" then {git_identity: false} else {} end)')

# Dry-run: print what would be POSTed and write nothing. Lets you verify the
# hook wiring (reasons, triviality gate, payload shape) without touching the
# API or persisting a memory. PALINODE_HOOK_DRYRUN=1 to enable.
if [ "${PALINODE_HOOK_DRYRUN:-0}" = "1" ]; then
  echo "[palinode-session-end DRYRUN] would POST ${PALINODE_API}/session-end"
  echo "$PAYLOAD"
  exit 0
fi

# The API rechecks the persisted policy immediately before its write. Do not
# persist a fallback on failure: a 403 may mean the user paused capture after
# this preflight.
curl -sS -o /dev/null -f \
    -X POST "${PALINODE_API}/session-end" \
    ${AUTH[@]+"${AUTH[@]}"} \
    -H "Content-Type: application/json" \
    -d "$PAYLOAD" \
    --connect-timeout 5 \
    --max-time "${HOOK_TIMEOUT}" 2>/dev/null || true

exit 0
