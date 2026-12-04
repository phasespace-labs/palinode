"""
Palinode API Server

FastAPI application that serves Palinode endpoints over HTTP.
Provides semantic search capabilities (`/search`), saves new memories 
(`/save`), polls system status (`/status`), and handles ingestion tasks (`/ingest`).
"""
from __future__ import annotations

import os
import json
import logging
import re
import subprocess  # noqa: F401 — re-export: tests patch `server.subprocess.run`
from pathlib import Path
from urllib.parse import urlparse

from contextlib import asynccontextmanager


from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from palinode.core import store, git_tools  # noqa: F401 — git_tools re-export: tests patch `server.git_tools.*`
from palinode.core.auth import (
    API_EXEMPT_PATHS as _API_EXEMPT_PATHS,
    BearerAuthMiddleware as _BearerAuthMiddleware,
    allow_unauth_opt_out as _allow_unauth_opt_out,
    is_loopback_host as _is_loopback_host,
    load_api_token as _load_api_token,
    validate_auth_config as _core_validate_auth_config,
    validate_bind_auth as _core_validate_bind_auth,
)
from palinode.core.config import config
from palinode.core.context_prime import InvalidProjectScope
from palinode.core.embedder import EmbeddingInputError, EmbeddingUnavailable
from palinode.core.log_files import LazyDirFileHandler

# Re-exported so the health/status routers can reach the client factory via
# `palinode.api.server.get_ollama_client` (late `_srv.get_ollama_client()`
# lookup — see routers/health.py), which is also the patch seam those liveness
# probes target. The enrichment module imports its own copy for its CHAT calls.
from palinode.core.ollama_client import get_ollama_client  # noqa: F401

# ── Re-exports from the focused _shared.py successor modules ──────────
# routers/_shared.py was resolved into path_safety / rate_limit / memory_write /
# search_helpers / _util. These names are re-exported (not redefined) so existing
# `from palinode.api.server import _X` imports — used widely by tests — keep
# resolving against the server module.
from palinode.api._util import (  # noqa: F401
    _auto_summary_state,
    _project_from_cwd,
    _reindex_lock,
    _reindex_state,
    _retrieval_logger,
    _safe_500,
    _utc_now,
)
from palinode.api.path_safety import (  # noqa: F401
    _memory_base_dir,
    _open_memory_file_text,
    _resolve_memory_path,
)
from palinode.api.rate_limit import (  # noqa: F401
    _MAX_REQUEST_BYTES,
    _RATE_LIMIT_MAX_KEYS,
    _RATE_LIMIT_SEARCH,
    _RATE_LIMIT_WINDOW,
    _RATE_LIMIT_WRITE,
    _check_rate_limit,
    _prune_rate_counters,
    _rate_counters,
)
from palinode.api.memory_write import (  # noqa: F401
    _CATEGORY_TO_ENTITY_PREFIX,
    _MEMORY_CATEGORY_DIRS,
    _SAFE_SLUG_RE,
    _TYPE_TO_CATEGORY,
    _WIKI_FOOTER_MARKER,
    _apply_wiki_footer,
    _is_description_eligible,
    _normalize_entities,
    _resolve_source,
    _safe_wiki_slug,
)
from palinode.api.search_helpers import (  # noqa: F401
    _check_session_end_dedup,
    _compute_effective_date_after,
    _cosine,
    _embedding_candidates,
    _enrich_with_snippets,
    _filter_min_priority,
    _filter_type_deny,
    _filter_types,
    _priority_value,
    _read_memory_body,
    _rerank_with_preprocessing,
    _resolve_snippet_max_chars,
    _windowed_snippet,
)


logger = logging.getLogger("palinode.api")
logger.setLevel(getattr(logging, config.services.api.log_level.upper(), logging.INFO))

# ── Secret redaction (L4) ───────────────────────────────────────────────────
# Memory files routinely contain credentials (API keys, tokens, basic-auth
# URLs) and any error path that calls logger.exception() will surface those in
# tracebacks/locals. The patterns below are scrubbed from log messages and
# exception text before emission. Patterns live in a module constant so an
# operator can audit exactly what's recognised.
_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Anthropic-style sk-ant-... (must come before generic sk- so the longer
    # prefix wins).
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"), "sk-ant-***REDACTED***"),
    # OpenAI / generic sk-...
    (re.compile(r"sk-[A-Za-z0-9_\-]{20,}"), "sk-***REDACTED***"),
    # Slack bot/user/app tokens
    (re.compile(r"xox[baprs]-[A-Za-z0-9\-]{10,}"), "xox*-***REDACTED***"),
    # GitHub personal-access tokens
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"), "gh*_***REDACTED***"),
    # AWS access key id
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AKIA***REDACTED***"),
    # Basic-auth credentials embedded in URLs: scheme://user:password@host
    (
        re.compile(r"(\b[a-zA-Z][a-zA-Z0-9+.\-]*://)([^/\s:@]+):([^/\s:@]+)@"),
        r"\1\2:***REDACTED***@",
    ),
    # Generic 32+ char hex/base64 tokens preceded by a header-name keyword.
    # Covers `api_key=...`, `token: ...`, `Authorization: Bearer ...`,
    # `Bearer ...` (common bare prefix in HTTP traces), etc.
    (
        re.compile(
            r"((?:api[_\-]?key|bearer|authorization|token)"
            r"(?:\s*[:=]\s*(?:bearer\s+)?|\s+)[\"']?)"
            r"([A-Za-z0-9_\-=+/.]{32,})",
            re.IGNORECASE,
        ),
        r"\1***REDACTED***",
    ),
)


def _redact_secrets(text: str) -> str:
    """Apply ``_SECRET_PATTERNS`` to *text*.  Returns text unchanged on no match."""
    if not text:
        return text
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class SecretRedactingFilter(logging.Filter):
    """Strip credentials from log messages and traceback text before emission.

    Mutates ``record.msg`` (after expansion) so that downstream formatters and
    handlers see scrubbed content. ``exc_text`` is rebuilt lazily by the
    formatter; we redact it here too if it has been pre-rendered, and we
    pre-render-and-redact when ``exc_info`` is present so the cached value
    handlers later rely on (``record.exc_text``) is already safe.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        # Render the formatted message once, then re-flow it as a literal so
        # downstream %-style formatting does not re-expand any redacted args.
        try:
            rendered = record.getMessage()
        except Exception:  # noqa: BLE001 — never let a logging filter raise
            rendered = str(record.msg)
        scrubbed = _redact_secrets(rendered)
        if scrubbed != rendered or record.args:
            record.msg = scrubbed
            record.args = None

        # Render and scrub the traceback up front so handlers see the
        # redacted version (Formatter caches via record.exc_text).
        if record.exc_info and not record.exc_text:
            record.exc_text = _redact_secrets(
                logging.Formatter().formatException(record.exc_info)
            )
        elif record.exc_text:
            record.exc_text = _redact_secrets(record.exc_text)

        return True


class JsonlFormatter(logging.Formatter):
    """Logging Formatter dictating a JSONL chronological schema format."""
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps({
            "timestamp": _utc_now().isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "name": record.name,
            "message": record.getMessage()
        })


# Attach handlers to the "palinode" parent logger so all palinode.* modules
# (palinode.api, palinode.write_time, palinode.consolidation, etc.) share them.
# This ensures unified observability across background workers and request
# handlers without each module configuring its own handlers.
_parent_logger = logging.getLogger("palinode")
_parent_logger.setLevel(getattr(logging, config.services.api.log_level.upper(), logging.INFO))

# Install the secret-redaction filter at the parent so every palinode.* logger
# inherits it (logging filters on a logger are applied in addition to handler
# filters; placing it on the parent and on the root catches both stack traces
# routed through palinode loggers and any third-party logger that happens to
# log a secret-bearing string).
_secret_filter = SecretRedactingFilter()
_parent_logger.addFilter(_secret_filter)
logging.getLogger().addFilter(_secret_filter)

sh = logging.StreamHandler()
sh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
sh.addFilter(_secret_filter)
_parent_logger.addHandler(sh)

# Directory and file are created on the first record, not at import (see
# palinode.core.log_files).
fh = LazyDirFileHandler(
    os.path.join(config.palinode_dir, config.logging.operations_log),
    max_bytes=config.logging.operations_max_bytes,
    backup_count=config.logging.operations_backup_count,
)
fh.setFormatter(JsonlFormatter())
fh.addFilter(_secret_filter)
_parent_logger.addHandler(fh)

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize database and background workers on startup."""
    _startup_logger = logging.getLogger("palinode.config")

    # Validate resolved paths and surface misconfigurations before first DB touch
    _startup_logger.info(
        "palinode.config: memory_dir=%s db_path=%s",
        config.memory_dir,
        config.db_path,
    )
    path_warnings = config.validate_paths()
    for warning in path_warnings:
        _startup_logger.warning(warning)

    # Logged at startup rather than at import: importing this module must not
    # write the operations log (``fh`` above opens it on the first record).
    # (``logger`` is rebound locally further down, so name the API logger here.)
    _api_logger = logging.getLogger("palinode.api")
    _api_logger.info("CORS origins: %s", ", ".join(_cors_origins))
    if _api_token is not None:
        _api_logger.info("API bearer-token auth: enabled")
    else:
        _api_logger.info("API bearer-token auth: disabled (no PALINODE_API_TOKEN)")

    # when auto_commit is enabled but memory_dir is not a git
    # repository, every /save's `git add` + `git commit` silently no-ops
    # (subprocess prints "fatal: not a git repository" but check=False
    # eats the exit code). Saves keep landing on disk, history vanishes,
    # the operator never knows. Warn-once at startup with the exact
    # `git init` command to fix it. Warn-once, not per-save, since
    # repeated failures get noisy at scale.
    if config.git.auto_commit and not (Path(config.memory_dir) / ".git").exists():
        _startup_logger.warning(
            "PALINODE_DIR %s is not a git repository — config.git.auto_commit "
            "is enabled but every save's git commit will silently no-op. "
            "Run `git init %s` to enable version-controlled saves, or set "
            "config.git.auto_commit=false to suppress this warning.",
            config.memory_dir,
            config.memory_dir,
        )

    # Refuse to start if the db_path parent doesn't exist — sqlite3.connect()
    # would silently auto-create the DB in a non-existent directory (raising an
    # OperationalError on first write), producing silent 500s.
    _db_parent = Path(config.db_path).parent
    if not _db_parent.exists():
        raise RuntimeError(
            f"Cannot start: db_path parent directory does not exist: {_db_parent}. "
            f"Create the directory or update db_path in palinode.config.yaml."
        )

    try:
        store.init_db()
    except RuntimeError as exc:
        # misconfiguration guard in store._ensure_db — DB missing but
        # memory_dir has .md files. Log CRITICAL so the operator sees it in
        # journalctl before the process exits.
        logging.getLogger("palinode.api").critical(
            "Database misconfiguration detected — refusing to start: %s", exc
        )
        raise

    # Tier 2a (ADR-004): write-time contradiction check worker
    if config.consolidation.write_time.enabled:
        try:
            from palinode.consolidation import write_time
            await write_time.start_worker(app.state)
        except Exception as e:  # noqa: BLE001
            # Worker startup failures must never prevent the API from running
            logger = logging.getLogger("palinode.api")
            logger.error(f"write-time worker failed to start: {e}")

    yield

    # Shutdown: cancel worker task if it was started
    if config.consolidation.write_time.enabled:
        try:
            from palinode.consolidation import write_time
            await write_time.stop_worker(app.state)
        except Exception as e:  # noqa: BLE001
            logger = logging.getLogger("palinode.api")
            logger.error(f"write-time worker failed to stop cleanly: {e}")

app = FastAPI(title="Palinode API", lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def _controls_validation_error(request: Request, exc: RequestValidationError):
    """Keep invalid controls payloads from reflecting sensitive caller input."""
    if request.url.path in {"/controls", "/controls/check"}:
        return JSONResponse(status_code=422, content={"detail": "Invalid controls request"})
    # Preserve FastAPI's established validation shape for every other route.
    from fastapi.exception_handlers import request_validation_exception_handler

    return await request_validation_exception_handler(request, exc)


@app.exception_handler(EmbeddingUnavailable)
async def _embedding_unavailable_handler(
    request: Request, exc: EmbeddingUnavailable
) -> JSONResponse:
    """Map an embedder outage to a typed 503 — the single mechanism for it.

    The exception message already carries backend, model, text length, cause
    and the ``palinode doctor`` recovery hint, and never raw content, so it is
    safe to hand to the client verbatim. One WARNING line, no traceback: the
    embedder logged the underlying cause at the boundary. Routes that wrap
    their body in ``except Exception -> _safe_500`` re-raise this class first
    so it reaches here instead of collapsing into a generic 500.
    """
    logger.warning(
        "embedding unavailable op=%s outcome=embedding_unavailable",
        request.url.path,
    )
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(EmbeddingInputError)
async def _embedding_input_error_handler(
    request: Request, exc: EmbeddingInputError
) -> JSONResponse:
    """Map a per-input embed rejection to a typed 422, not a 503 or 500.

    The backend is healthy — only this input deterministically fails to embed
    (e.g. a bge-m3 NaN vector). 503 would misreport an outage and 500 would
    bury the typed diagnostics; 422 tells the caller the input, not the
    service, is the problem. ``/search`` catches this class before it gets
    here and degrades to the keyword arm; endpoints without a keyword
    fallback land in this handler. The message carries model and text length,
    never raw content.
    """
    logger.warning(
        "embedding rejected input op=%s outcome=embedding_input_error",
        request.url.path,
    )
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(InvalidProjectScope)
async def _invalid_project_scope_handler(
    request: Request, exc: InvalidProjectScope
) -> JSONResponse:
    """Map an unusable project value to a 400 — on every endpoint, not one.

    A pinned ``PALINODE_PROJECT`` (or a caller's ``project`` argument) that
    cannot name a project is a configuration error the caller has to see: it
    reaches here from prime, search and session-end alike rather than being
    dropped back to git inference, which would scope the whole session to a
    project nobody asked for. The message names the source and never echoes
    the value.
    """
    logger.warning(
        "invalid project scope op=%s source=%s", request.url.path, exc.source
    )
    return JSONResponse(status_code=400, content={"detail": str(exc)})


# Reindex concurrency guard and auto_summary observability state
# live in palinode/api/_util.py so the handlers that read them — now in
# routers/maintenance.py and routers/health.py — share one source of truth.
# Re-exported at the top of this module for compatibility.

# ── Security middleware ──────────────────────────────────────────────────────

# CORS: restrict to configured origins (default: localhost only).
# I3: validate the env var so a wildcard or malformed value cannot silently
# disable origin checks. Wildcards are rejected outright; each entry must
# parse with an http/https scheme and a non-empty netloc.


def _parse_cors_origins(raw: str) -> list[str]:
    """Validate and normalize PALINODE_CORS_ORIGINS.

    - Reject literal '*' (with or without surrounding whitespace, anywhere
      in the comma-separated list) — silent wildcard CORS is the failure
      mode the marketplace flagged.
    - Strip whitespace and skip empty entries.
    - Each origin must parse as http(s)://host[:port][/path]; missing
      scheme or netloc raises ValueError.
    """
    origins: list[str] = []
    for raw_origin in raw.split(","):
        origin = raw_origin.strip()
        if not origin:
            continue
        if origin == "*":
            raise ValueError(
                "refusing to start with CORS wildcard — set "
                "PALINODE_CORS_ORIGINS to specific origins"
            )
        parsed = urlparse(origin)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(
                f"invalid CORS origin {origin!r}: must be a full http(s) URL"
            )
        origins.append(origin)
    if not origins:
        raise ValueError(
            "PALINODE_CORS_ORIGINS resolved to an empty list — set at least "
            "one valid origin or unset the variable to use the default"
        )
    return origins


_cors_origins = _parse_cors_origins(
    os.environ.get(
        "PALINODE_CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000",
    )
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# Bind host and intent flags: resolved before _validate_auth_config below
# can reference them. The matching unsafe-bind warning still lives further
# down the file; these assignments are the single source of truth and the
# warning block reuses the values.
_api_host = os.environ.get("PALINODE_API_HOST", config.services.api.host)
_bind_intent_public = os.environ.get("PALINODE_API_BIND_INTENT", "").lower() == "public"
_allow_unauth = _allow_unauth_opt_out()

# ── Bearer token auth (Tier A finding — closes the last "high" from the
# marketplace security scan). Default-off to preserve zero-friction local
# dev: when no token is configured, the middleware is a no-op pass-through.
# When a token IS configured (PALINODE_API_TOKEN or PALINODE_API_TOKEN_FILE),
# every request except the health endpoints must carry a matching
# `Authorization: Bearer <token>` header. The startup gate further refuses
# to launch when the resolved bind host is non-loopback and no token is set
# — unless PALINODE_API_ALLOW_UNAUTH=1 opts out explicitly — and
# when PALINODE_API_BIND_INTENT=public is set without a token, so operators
# can't accidentally expose an unauthenticated API to the network.
#
# _BearerAuthMiddleware, _load_api_token, and the core gate logic live in
# palinode.core.auth and are imported above; the MCP HTTP server reuses them.

_api_token: str | None = _load_api_token()


def _validate_auth_config(token: str | None) -> None:
    """Refuse to start when binding beyond loopback without a token.

    Fires at MODULE IMPORT (see call site below the function), so the
    SystemExit propagates out of any startup path — including ``uvicorn``
    invoked directly with ``palinode.api.server:app`` (the canonical
    systemd ExecStart pattern), which never calls ``main()``. A second
    call in ``main()`` is kept for defence in depth.

    Two gates from ``palinode.core.auth``: the bind gate keys on the
    resolved ``PALINODE_API_HOST`` (non-loopback + no token → refuse unless
    ``PALINODE_API_ALLOW_UNAUTH=1``), and the intent gate keeps
    ``PALINODE_API_BIND_INTENT=public`` meaning "token required".
    """
    _core_validate_bind_auth(_api_host, token, allow_unauth=_allow_unauth)
    _core_validate_auth_config(_bind_intent_public, token)


# Fire the gate at import time so it triggers under any startup path
# (CLI entry point ``palinode-api`` AND ``uvicorn palinode.api.server:app``).
# The canonical systemd ExecStart pattern uses uvicorn directly, which
# imports the module to read the ``app`` attribute but never calls
# ``main()``. Module-scope invocation ensures the SystemExit propagates
# regardless of how the server is brought up.
_validate_auth_config(_api_token)

# Registered after CORS so CORS-applied origin headers wrap auth failures,
# and before _BodySizeLimitMiddleware so unauthenticated callers can't
# spend bandwidth streaming a body that will be rejected anyway. The
# middleware is a cheap no-op when _api_token is None.
app.add_middleware(_BearerAuthMiddleware, token=_api_token, exempt_paths=_API_EXEMPT_PATHS)

class _BodySizeLimitMiddleware:
    """ASGI middleware enforcing _MAX_REQUEST_BYTES on the *streamed* body.

    Tied to the marketplace security review (Tier B finding #3). The previous
    implementation only inspected the ``Content-Length`` header, which an
    attacker can omit entirely (HTTP/1.1 chunked encoding) or under-report
    relative to the actual streamed body. This wraps the ASGI ``receive``
    callable and tallies bytes as the body chunks arrive; once the running
    total exceeds the limit we short-circuit with 413 Payload Too Large and
    stop reading from the client.

    Because the downstream framework (Starlette) catches the receive-time
    abort and would otherwise surface its own 400 "error parsing the body",
    ``send`` is wrapped to override that with the correct 413 end-to-end.

    Header-based fast-path is preserved so well-behaved clients with an
    accurate ``Content-Length`` get rejected before any body is buffered.
    """

    def __init__(self, app, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Header fast-path: if the client supplied a Content-Length we trust
        # it as a tripwire (reject early) but still verify during streaming
        # in case the header lies.
        for name, value in scope.get("headers", ()):
            if name == b"content-length":
                try:
                    declared = int(value.decode("latin-1"))
                except (UnicodeDecodeError, ValueError):
                    await self._send_413(send)
                    return
                if declared > self.max_bytes:
                    await self._send_413(send)
                    return
                break

        received = 0
        over_limit = False
        sent_413 = False

        async def limited_receive():
            nonlocal received, over_limit
            message = await receive()
            if message["type"] == "http.request":
                body = message.get("body", b"") or b""
                received += len(body)
                if received > self.max_bytes:
                    # Short-circuit: raise so the receive loop unwinds. The
                    # downstream app should never see this oversized body.
                    over_limit = True
                    raise _BodyTooLargeError()
            return message

        async def guarded_send(message):
            # Once the limit is tripped, the downstream framework (Starlette)
            # catches the receive() exception and tries to surface its OWN
            # response — a 400 "error parsing the body". Override that with the
            # correct 413 Payload Too Large and swallow everything else it
            # emits, so the client sees 413 end-to-end (not just when the
            # exception happens to propagate uncaught).
            nonlocal sent_413
            if over_limit:
                if not sent_413:
                    sent_413 = True
                    await self._send_413(send)
                return
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except _BodyTooLargeError:
            # Reached when the downstream app does NOT catch the receive error
            # (e.g. a raw ASGI app that never started a response).
            if not sent_413:
                await self._send_413(send)

    @staticmethod
    async def _send_413(send) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"connection", b"close"),
                ],
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": b'{"detail":"Request body too large"}',
            }
        )


class _BodyTooLargeError(Exception):
    """Internal sentinel for the body-size middleware."""


app.add_middleware(_BodySizeLimitMiddleware, max_bytes=_MAX_REQUEST_BYTES)


class _CapturePauseMiddleware:
    """Stop paused API capture/recall routes before their request body is read.

    Path and project exclusions remain handler/preflight concerns because they
    need scoped inputs, but a store-wide pause must also stop explicit MCP/API
    calls and every alternate read route.  This is intentionally a short,
    closed list: it is audited beside the router registration rather than a
    speculative settings platform.
    """

    # `/corrections/apply` and `/corrections/undo` are here because they are
    # explicit, user-initiated *writes* to memory, and the policy's rule for
    # those is already settled: an exclusion never blocks an explicit save, but
    # a store-wide pause does — it stops explicit MCP/API calls too. Their
    # previews and `/corrections/dismiss` are deliberately absent: a preview
    # writes nothing, and a dismissal marks an operational queue row rather
    # than capturing anything into memory. `/handoff/import/apply` writes
    # someone else's records into this store, so a pause stops it too; the
    # import preview writes nothing.
    _CAPTURE_PATHS = {
        "/save", "/session-end", "/ingest", "/ingest-url",
        "/corrections/apply", "/corrections/undo", "/handoff/import/apply",
    }
    _RECALL_PATHS = {
        "/search", "/search-associative", "/dedup-suggest", "/orphan-repair",
        "/cluster-neighbors", "/topic-coverage", "/read", "/list", "/resolve",
        "/context/prime", "/check-triggers", "/entities",
    }

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        action = "capture" if path in self._CAPTURE_PATHS else (
            "recall" if path in self._RECALL_PATHS or path.startswith("/entities/") else None
        )
        if action is not None:
            from palinode.core.capture_policy import evaluate_capture_policy
            decision = evaluate_capture_policy(action, automatic=False)
            if not decision.allowed:
                body = json.dumps({"detail": decision.reason}).encode("utf-8")
                await send({
                    "type": "http.response.start", "status": 403,
                    "headers": [(b"content-type", b"application/json")],
                })
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


# Added last so a pause is evaluated before body buffering, parsing, logging,
# embedding, retrieval, or a write-side effect.
app.add_middleware(_CapturePauseMiddleware)

# Startup log for a non-loopback bind. The hard refusal (non-loopback + no
# token, no PALINODE_API_ALLOW_UNAUTH=1) already fired in
# _validate_auth_config above, so reaching here token-less means the
# operator opted out explicitly — warn loudly on every start regardless.
# (_api_host, _bind_intent_public and _api_token are resolved earlier so
# the startup gate can reference them; this block reuses the same values.)
if not _is_loopback_host(_api_host):
    if _api_token is None:
        logger.warning(
            "API binding to %s — accessible from any network. "
            "No authentication is configured (PALINODE_API_ALLOW_UNAUTH=1 set). "
            "Set PALINODE_API_HOST=127.0.0.1 for local-only access, or set "
            "PALINODE_API_TOKEN to require bearer auth.",
            _api_host,
        )
    elif _bind_intent_public:
        logger.debug(
            "API binding to %s — PALINODE_API_BIND_INTENT=public set with "
            "PALINODE_API_TOKEN; bearer auth required.",
            _api_host,
        )
    else:
        logger.info(
            "API binding to %s with PALINODE_API_TOKEN configured — bearer auth required.",
            _api_host,
        )

# ── Enrichment re-exports ─────────────────────────────────────────────
# Auto-summary/description logic lives in palinode/api/enrichment.py. Re-exported
# here (not redefined) so `patch("palinode.api.server._generate_description")` in
# tests rebinds the name routers/memory.py looks up via `_srv.<name>`, and so the
# _DESCRIPTION_DEFERRED sentinel + _fallback_state dict stay shared by reference.
from palinode.api.enrichment import (  # noqa: E402,F401
    _DESCRIPTION_DEFERRED,
    _LLM_PREAMBLE_RE,
    _chat_fallback_oneliner,
    _chat_primary_oneliner,
    _clean_llm_oneliner,
    _extract_first_line,
    _fallback_state,
    _generate_description,
    _generate_summary,
    _inject_description,
    _inject_summary,
    _wrap_user_content_for_llm,
)

# ── Register sub-routers (routes moved from this module) ─────────────────────
from palinode.api.routers.aliases import router as _aliases_router  # noqa: E402
from palinode.api.routers.handoff import router as _handoff_router  # noqa: E402
from palinode.api.routers.consolidation import router as _consolidation_router  # noqa: E402
from palinode.api.routers.controls import router as _controls_router  # noqa: E402
from palinode.api.routers.context import router as _context_router  # noqa: E402
from palinode.api.routers.explain import router as _explain_router  # noqa: E402
from palinode.api.routers.git_history import router as _git_history_router  # noqa: E402
from palinode.api.routers.health import router as _health_router  # noqa: E402
from palinode.api.routers.maintenance import router as _maintenance_router  # noqa: E402
from palinode.api.routers.memory import router as _memory_router  # noqa: E402
from palinode.api.routers.project import router as _project_router  # noqa: E402
from palinode.api.routers.resolve import router as _resolve_router  # noqa: E402
from palinode.api.routers.search import router as _search_router  # noqa: E402
from palinode.api.routers.session import router as _session_router  # noqa: E402
from palinode.api.routers.triggers import router as _triggers_router  # noqa: E402
app.include_router(_triggers_router)
app.include_router(_consolidation_router)
app.include_router(_controls_router)
app.include_router(_git_history_router)
app.include_router(_memory_router)
app.include_router(_search_router)
app.include_router(_resolve_router)
app.include_router(_health_router)
app.include_router(_maintenance_router)
app.include_router(_session_router)
app.include_router(_context_router)
app.include_router(_explain_router)
app.include_router(_aliases_router)
app.include_router(_handoff_router)
app.include_router(_project_router)

# ── Local read-only provenance UI (Phase 0) ─────────────────────────────────
# Server-rendered HTML under /ui — no new service, loopback-only, read-only.
# Mounted after the API routers so the JSON API surface is unchanged; the UI
# is a pure client of existing capabilities (status/lint/read/git lineage).
from palinode.api.ui.router import (  # noqa: E402
    router as _ui_router,
    mount_static as _ui_mount_static,
)
app.include_router(_ui_router)
_ui_mount_static(app)

# Re-exports so existing `from palinode.api.server import X` imports still work.
from palinode.api.routers.memory import (  # noqa: E402,F401
    SaveRequest, list_api, save_api, read_api,
    generate_summaries_api,
)
from palinode.api.routers.search import (  # noqa: E402,F401
    SearchRequest, SearchAssociativeRequest, DedupSuggestRequest,
    OrphanRepairRequest, ClusterNeighborsRequest, TopicCoverageRequest,
    search_api, search_associative_api, dedup_suggest_api,
    orphan_repair_api, cluster_neighbors_api, topic_coverage_api,
)
from palinode.api.routers.triggers import (  # noqa: E402,F401
    TriggerRequest, CheckTriggersRequest, create_trigger_api,
    list_triggers_api, delete_trigger_api, check_triggers_api,
)
from palinode.api.routers.consolidation import (  # noqa: E402,F401
    ConsolidateRequest, ArchiveExpiredRequest, ArchiveRequest, consolidate_api,
    archive_expired_api, archive_api, split_layers_api, bootstrap_fact_ids_api,
    RestoreRequest, UnretractRequest, ForgetWithdrawRequest,
    restore_api, unretract_api, forget_withdraw_api,
)
from palinode.api.routers.controls import (  # noqa: E402,F401
    ControlsCheckRequest, ControlsUpdateRequest, controls_check_api,
    controls_status_api, controls_update_api,
)
from palinode.api.routers.git_history import (  # noqa: E402,F401
    history_api, diff_api, blame_api, rollback_api,
    push_api, git_stats_api,
)
from palinode.api.routers.health import (  # noqa: E402,F401
    status_api, health_api, watcher_health_api,
    auto_summary_health_api, doctor_api,
)
from palinode.api.routers.maintenance import (  # noqa: E402,F401
    MigrateOpenClawRequest, ingest_api, ingest_url_api,
    rebuild_fts_api, reindex_api, entity_api, entities_list_api,
    lint_api, migrate_openclaw_api, depends_unblocked_api,
    depends_api,
)
from palinode.api.routers.session import (  # noqa: E402,F401
    SessionEndRequest, session_end_api, list_prompts_api,
    get_prompt_api, activate_prompt_api,
)
from palinode.api.routers.explain import explain_api  # noqa: E402,F401


def main() -> None:
    """Invokes Uvicorn CLI runner."""
    # Refuse to start on a non-loopback bind (or PALINODE_API_BIND_INTENT=
    # public) without a bearer token. This is the loud-fail counterpart to
    # the bearer-auth middleware's silent-no-op behaviour for local dev.
    _validate_auth_config(_api_token)
    import uvicorn
    uvicorn.run("palinode.api.server:app", host=config.services.api.host, port=config.services.api.port)


if __name__ == "__main__":
    main()
