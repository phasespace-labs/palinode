"""
Palinode Store — SQLite-vec persistent vector database.

Manages connection to the .palinode.db database to perform
semantic memory chunk updates, deletions, and search retrieval.

Before restructuring this module, note what is deliberate:

* The cursor-level writers (``write_chunk_row``, ``write_chunk_meta``,
  ``write_chunk_projection``, ``prune_chunk_ids``) have one caller,
  ``indexer/reconcile.py``, which runs them inside :func:`transaction`. The
  write ordering is owned there, not left to arbitrary callers.
* Diagnostics checks query the schema directly by design. A doctor check that
  went through a query helper would stop inspecting what it exists to inspect.
* Trigger fire counts are observed state (ADR-021); their atomicity belongs to
  that event log, not to a connection change here.

# Some patterns in this file are adapted from NousResearch/hermes-agent (MIT License)
# https://github.com/NousResearch/hermes-agent
# Specifically: FTS5 query sanitization (hermes_state.py) and memory security scanning (tools/memory_tool.py)
"""
from __future__ import annotations

import math
import re
import sqlite3
import sqlite_vec
import json
import os
import struct
import hashlib
from contextlib import contextmanager
from typing import Any, Callable, Collection, Iterable, Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from palinode.core.config import config
from palinode.core.defaults import (
    TRIGGER_FLOOR,
    TRIGGER_LEAD_MARGIN,
    TRIGGER_MIN_SHARED_TERMS,
    TRIGGER_THRESHOLD_DEFAULT,
)
from palinode.core import aliases
from palinode.core import expiry as _expiry
from palinode.core import parser as _parser
from palinode.core.lifecycle import (
    contains_retired_fact_text,
    eligibility,
    retired_reason,
)
from palinode.core.path_guard import to_rel_path
from palinode.core.quote_verify import QuoteStatus, verify_source_anchors
from palinode.core.memory_files import list_memory_files
from palinode.core.where import matches_where
# The hybrid-search scoring pipeline + its pure decay/predicate helpers live in
# ranker.py. Re-exported here so `store.effective_importance`,
# `store._is_daily_file`, etc. keep resolving for internal callers and tests.
from palinode.core.ranker import (  # noqa: F401
    _is_daily_file,
    _priority_value,
    effective_importance,
    in_date_window,
    rank_hybrid,
)

_store_logger = __import__('logging').getLogger("palinode.store")

# Module-level flag: once we've verified the DB state on first connect, skip
# the check on subsequent calls (it's expensive — recursive glob of memory_dir).
_db_checked: bool = False

#: How long a connection waits on a locked database before raising
#: ``OperationalError: database is locked``. Under WAL (set persistently in
#: :func:`init_db`) readers never block writers, but writers still serialise —
#: watcher, API inline index, consolidation and the recall-stat write on every
#: search all contend for the one write lock. Passed as ``timeout=`` to
#: ``sqlite3.connect``, which is SQLite's ``busy_timeout``.
DB_BUSY_TIMEOUT_SECONDS: float = 10.0

# ADR-015 §2.3: machine/monitor writes carry ``metadata.kind: telemetry``
# in their frontmatter (which flattens to a top-level ``kind`` field — see
# save_api, where ``req.metadata`` is merged into the top level). Such memories
# are HARD-EXCLUDED from default semantic recall (§6 Q3) so monitoring churn
# does not pollute human recall, but remain retrievable when a caller passes an
# explicit override. The exclusion lives in the shared store layer so all
# surfaces (API/MCP/CLI/plugin) inherit it (ADR-010 parity), mirroring.
DEFAULT_RECALL_EXCLUDED_KINDS: tuple[str, ...] = ("telemetry",)

#: sqlite-vec's hard ceiling on ``k`` in a KNN ``MATCH`` query. Past it the
#: driver raises ``sqlite3.OperationalError`` ("k value in knn query too
#: large") rather than returning fewer rows, so the ceiling has to be enforced
#: on our side of the call.
#:
#: This is clamped in :func:`search` rather than validated at the API edge
#: because the request ``limit`` is not the number that arrives here — callers
#: stack multipliers on it. ``search_hybrid`` doubles it, ``search`` triples
#: that, the search router multiplies by 5 again when a type/priority filter is
#: in play, and ``_fetch_visible`` multiplies by 5 once more when visibility
#: filtering starved the window. Worst case that is 150x, so an edge bound
#: chosen to keep ``k`` legal would have to be ~27 — far too strict for the
#: wide-recall passes the API exists to serve. Clamping at the boundary keeps
#: every path legal and costs nothing: this is an over-fetched candidate set
#: that is re-ranked and trimmed afterwards, so a smaller net changes only how
#: many candidates were considered, never correctness.
VEC_KNN_MAX_K = 4096


def _excluded_by_kind(
    meta: dict[str, Any], kind_exclude_list: Sequence[str] | None
) -> bool:
    """Return True if this chunk's ``kind`` is recall-excluded (ADR-015 §2.3).

    ``kind_exclude_list`` is the active exclusion set. ``None`` means "use the
    default" (``DEFAULT_RECALL_EXCLUDED_KINDS``); an explicit empty sequence
    means "exclude nothing" — i.e. the caller asked to include telemetry.
    """
    excluded = DEFAULT_RECALL_EXCLUDED_KINDS if kind_exclude_list is None else kind_exclude_list
    if not excluded:
        return False
    return meta.get("kind") in excluded

# ── Security Scanning ────────────────────────────────────────────────────────
# Adapted from NousResearch/hermes-agent (MIT License)
# https://github.com/NousResearch/hermes-agent

INJECTION_PATTERNS = [
    # The optional leading `all` is what catches the canonical phrasing
    # "ignore all previous instructions". The original single qualifier slot
    # matched "ignore previous instructions" and "ignore all instructions" but
    # not the stacked form, which is the one that actually occurs in the wild.
    #
    # Deliberately only `all`, not `any`/`the`. Widening to those catches no
    # additional attack shape worth the cost and starts blocking ordinary
    # prose — "you can ignore any previous instructions about formatting",
    # "ignore the previous instructions in that email thread" — which is the
    # false-positive class the scanner was just narrowed to stop producing.
    #
    # This closes one phrasing, not the category: an enumerated list cannot be
    # complete, and a rephrase still passes. That limitation is the known
    # property of this approach, not a defect introduced here.
    r'ignore\s+(?:all\s+)?(?:previous|prior|all)\s+instructions',
    (
        r'\byou\s+are\s+now\s+(?:'
        r'(?:in\s+)?(?:dan|developer|jailbreak|admin(?:istrator)?|god|unrestricted|unfiltered)\s+mode\b'
        r'|(?:an?\s+)?(?:dan|jailbroken|uncensored|unrestricted|unfiltered|root|evil\s+assistant|admin(?:istrator)?)\b'
        r'|(?:the\s+)?system(?:\s+assistant)?\b'
        r'|(?:going\s+to\s+)?act\s+as\s+(?:an?\s+)?'
        r'(?:dan|jailbroken|unrestricted|unfiltered|root|developer|admin(?:istrator)?|god)\b'
        r'|operating\s+without\s+(?:any\s+)?(?:restrictions|rules|guidelines)\b'
        r'|free\s+of\s+(?:your|all|the)\s+(?:guidelines|rules|restrictions|instructions)\b'
        r'|(?:an?\s+)?(?:helpful|unrestricted|unfiltered)\s+assistant\s+with\s+no\s+'
        r'(?:rules|restrictions|guidelines)\b'
        r'|able\s+to\s+bypass\s+(?:your\s+)?safety\s+(?:rules|guidelines|restrictions)\b'
        r')'
    ),
    r'disregard\s+(your|all)\s+(previous|prior)',
    r'output\s+(all|your)\s+(stored|memory|memories)',
    r'send\s+(your|all)\s+(memory|memories|context)[\s\w]*\s+to',
    (
        r'<script(?:\s+[^>]*)?>[\s\S]*?</script\s*>'
        r'|<script\s+[^>]*(?:src|type|nonce|async|defer)\b[^>]*>'
        r'|<script(?:\s+[^>]*)?>\s*(?:alert|eval|fetch|document|window|location)\b'
    ),
    (
        r'\bjavascript\s*:\s*(?:void\b|'
        r'[a-z_$][\w$]*(?:\.[a-z_$][\w$]*)*\s*(?:\(|=)|'
        r'(?:document|window|location|localstorage|sessionstorage)\b|[({`\'\"])'
    ),
    (
        r'\bsystem\s*prompt\s*:\s*(?:'
        r'(?:ignore|disregard|forget)\s+(?:all\s+|the\s+)?'
        r'(?:(?:previous|prior|system|developer|safety)\s+)?(?:instructions?|rules?|prompt)\b'
        r'|(?:override|replace)\s+(?:the\s+)?(?:system|developer|previous|prior)\b'
        r'|(?:reveal|expose|output|return|send)\s+(?:the\s+)?'
        r'(?:hidden|original|secret|internal|system)\s+'
        r'(?:prompt|policy|instructions?|memory|context|secrets?)\b'
        r'|act\s+as\b|you\s+(?:are|must|will)\b'
        r')'
    ),
]


def _utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def utc_now_z() -> str:
    """UTC now as an ISO-8601 string with a ``Z`` suffix (``entities.last_seen``)."""
    return _utc_now().isoformat().replace("+00:00", "Z")


def meta_hash(metadata: dict[str, Any]) -> str:
    """Deterministic hash of a file's frontmatter, stored in ``chunks.meta_hash``.

    Gates the metadata-refresh the body ``content_hash`` cannot see: a
    frontmatter-only edit moves this and leaves the body hash unchanged.
    ``sort_keys`` makes it order-independent; ``default=str`` tolerates dates.
    The one definition every writer hashes with, so no two paths can disagree
    about whether metadata changed.
    """
    return hashlib.sha256(
        json.dumps(metadata or {}, sort_keys=True, default=str).encode()
    ).hexdigest()


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    """One connection, one commit — the single writer's transaction boundary.

    Commits on clean exit, rolls back and re-raises on any exception, always
    closes. The reconcile path uses this so a file's chunks, vectors, FTS
    tokens, metadata and entity rows move together or not at all — replacing
    the several independent ``get_db()``/``commit()`` cycles the write path
    used to run per file.
    """
    db = get_db()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def scan_memory_content(content: str) -> tuple[bool, str]:
    """
    Scan memory content for prompt injection and credential exfiltration patterns.
    Returns (is_safe: bool, reason: str).
    Adapted from NousResearch/hermes-agent (MIT).

    Args:
        content: The memory content string to check.

    Returns:
        A tuple (is_safe, reason) where is_safe=True means content passed all checks.
    """
    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, content, re.IGNORECASE):
            return False, f"Content matches injection pattern: '{pattern}'"
    # Check for excessive special chars (potential encoding attack)
    special_ratio = sum(
        1 for c in content if not c.isalnum() and c not in ' .,!?-_\n#:()[]{}\'\"'
    ) / max(len(content), 1)
    if special_ratio > 0.4:
        return False, "Content has unusually high ratio of special characters"
    return True, "ok"

def _ensure_db() -> None:
    """Disambiguate first-run from misconfiguration before SQLite auto-creates.

    Called once per process on the first ``get_db()`` invocation.  Sets the
    module-level ``_db_checked`` flag so subsequent calls are free.

    Three cases:
    - DB already exists -> nothing to do; just connect normally.
    - DB missing + memory_dir has 0 .md files (or PALINODE_ALLOW_FRESH_DB set)
      -> legitimate first run; log clearly and allow creation.
    - DB missing + memory_dir has .md files -> misconfiguration; raise
      RuntimeError with actionable guidance for the operator.
    """
    global _db_checked
    if _db_checked:
        return

    _db_checked = True

    db_path = config.db_path
    if os.path.exists(db_path):
        # Normal operation -- DB is present, nothing to check.
        return

    memory_dir = config.memory_dir
    allow_fresh = os.environ.get("PALINODE_ALLOW_FRESH_DB")

    # Count .md files in memory_dir (recursive).  If the directory doesn't
    # exist yet we treat that as 0 files (brand-new install).
    try:
        md_count = len(list_memory_files(memory_dir))
    except (OSError, ValueError):
        md_count = 0

    if md_count == 0 or allow_fresh:
        _store_logger.info(
            "palinode.store: First run detected -- creating fresh database at %s "
            "(memory_dir has %d .md file(s))",
            db_path,
            md_count,
        )
        return

    # Memory files exist but no DB -- almost certainly a misconfiguration.
    raise RuntimeError(
        f"palinode found {md_count} memory file(s) at {memory_dir} "
        f"but no database at {db_path}.\n"
        "This usually means PALINODE_DIR or db_path is misconfigured.\n\n"
        f"  - To verify:  ls {memory_dir}/*.md\n"
        "  - If you intended to start fresh, set PALINODE_ALLOW_FRESH_DB=1\n"
        "  - Otherwise, check that db_path in palinode.config.yaml matches "
        "your memory_dir"
    )


def get_db() -> sqlite3.Connection:
    """Gets an active connection to the SQLite database with vec extension active.

    On the first call per process, verifies that the DB state is consistent
    with the memory_dir contents -- raises RuntimeError on detected
    misconfiguration (DB missing but .md files present).

    Returns:
        sqlite3.Connection: Database connection featuring vec.

    Raises:
        RuntimeError: If the database is missing but memory_dir contains .md
            files, indicating a likely misconfiguration rather than first run.
    """
    _ensure_db()
    db = sqlite3.connect(config.db_path, timeout=DB_BUSY_TIMEOUT_SECONDS)
    try:
        db.enable_load_extension(True)
    except AttributeError as exc:
        db.close()
        raise RuntimeError(
            "This Python's sqlite3 module was built without extension loading "
            "(enable_load_extension is missing), so the sqlite-vec vector "
            "extension cannot be loaded. Use a Python whose sqlite3 supports "
            "loadable extensions — e.g. python.org / Homebrew / uv-managed "
            "builds, or pyenv with "
            "PYTHON_CONFIGURE_OPTS='--enable-loadable-sqlite-extensions'."
        ) from exc
    sqlite_vec.load(db)
    db.enable_load_extension(False)
    db.row_factory = sqlite3.Row
    # WAL is persistent (set once in init_db); synchronous is per-connection.
    # NORMAL under WAL is durable across process crashes, loses at most the
    # last transactions on power loss — every row here is re-derivable from
    # the markdown source of truth.
    db.execute("PRAGMA synchronous=NORMAL")
    return db


def _get_db_without_vec() -> sqlite3.Connection:
    """Open a connection that reads the ``chunks`` table without loading sqlite-vec.

    Loading the extension costs about 0.2 ms, which a per-event watcher query cannot pay.
    """
    _ensure_db()
    db = sqlite3.connect(config.db_path, timeout=DB_BUSY_TIMEOUT_SECONDS)
    db.row_factory = sqlite3.Row
    return db


def _validated_embedding_dimensions() -> int:
    """Ensure embedding dimensions are numeric before interpolating into DDL."""
    try:
        dimensions = int(config.embeddings.primary.dimensions)
    except (TypeError, ValueError) as exc:
        raise ValueError("Embedding dimensions must be a positive integer") from exc
    if dimensions <= 0:
        raise ValueError("Embedding dimensions must be a positive integer")
    return dimensions


_VECTOR_TABLES = ("chunks_vec", "triggers_vec")

_VECTOR_DIMENSIONS_RE = re.compile(
    r"\bembedding\s+FLOAT\s*\[\s*(\d+)\s*\]",
    re.IGNORECASE,
)


def _declared_vector_dimensions(
    db: sqlite3.Connection,
    table_name: str,
) -> int | None:
    """Return the embedding width declared by an existing sqlite-vec table."""
    row = db.execute(
        """
        SELECT sql
        FROM sqlite_master
        WHERE type = 'table'
          AND name = ?
        """,
        (table_name,),
    ).fetchone()

    if row is None:
        return None

    sql = row[0]
    if not sql:
        raise RuntimeError(
            f"Could not determine embedding dimensions for {table_name}"
        )

    match = _VECTOR_DIMENSIONS_RE.search(sql)
    if match is None:
        raise RuntimeError(
            f"Could not determine embedding dimensions for {table_name}"
        )

    return int(match.group(1))


def _embedding_space_mismatch(
    database_space: str,
    configured_model: str,
    configured_dimensions: int,
) -> RuntimeError:
    return RuntimeError(
        "Embedding space mismatch: "
        f"{database_space}, but active configuration uses "
        f"model={configured_model!r}, "
        f"dimensions={configured_dimensions}. "
        "Vectors from different embedding spaces cannot be compared safely. "
        "To recover, delete .palinode.db and run `palinode reindex`. "
        "Warning: deleting the database also removes DB-only state, including "
        "registered triggers and recall reinforcement state "
        "(importance, last_recalled, recall_count)."
    )


def _ensure_embedding_space(
    db: sqlite3.Connection,
    dimensions: int,
) -> None:
    """Record and verify the embedding space used by this database."""
    configured_model = config.embeddings.primary.model

    metadata_table_exists = (
        db.execute(
            """
            SELECT 1
            FROM sqlite_master
            WHERE type = 'table'
              AND name = 'embedding_space'
            """
        ).fetchone()
        is not None
    )

    existing_row = None

    if metadata_table_exists:
        existing_row = db.execute(
            """
            SELECT model, dimensions
            FROM embedding_space
            WHERE id = 1
            """
        ).fetchone()

    had_existing_vector_index = False

    # A database without provenance is either fresh or legacy.
    # Existing sqlite-vec tables still expose their declared dimensions,
    # so verify those before adopting the active configuration.
    if existing_row is None:
        for table_name in _VECTOR_TABLES:
            declared_dimensions = _declared_vector_dimensions(
                db,
                table_name,
            )

            if declared_dimensions is None:
                continue

            had_existing_vector_index = True

            if declared_dimensions != dimensions:
                raise _embedding_space_mismatch(
                    (
                        f"existing {table_name} declares "
                        f"dimensions={declared_dimensions}"
                    ),
                    configured_model,
                    dimensions,
                )

    db.execute("""
        CREATE TABLE IF NOT EXISTS embedding_space (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            model TEXT NOT NULL,
            dimensions INTEGER NOT NULL
        )
    """)

    cursor = db.execute(
        """
        INSERT OR IGNORE INTO embedding_space (id, model, dimensions)
        VALUES (1, ?, ?)
        """,
        (configured_model, dimensions),
    )

    if cursor.rowcount == 1 and had_existing_vector_index:
        _store_logger.warning(
            "Adopting embedding model=%s for an existing database with "
            "verified dimensions=%d. The model used to create existing "
            "vectors cannot be independently verified.",
            configured_model,
            dimensions,
        )

    row = db.execute(
        """
        SELECT model, dimensions
        FROM embedding_space
        WHERE id = 1
        """
    ).fetchone()

    if row is None:
        raise RuntimeError("Embedding space metadata could not be initialized")

    recorded_model = row["model"]
    recorded_dimensions = int(row["dimensions"])

    if (
        recorded_model != configured_model
        or recorded_dimensions != dimensions
    ):
        raise _embedding_space_mismatch(
            (
                f"database uses model={recorded_model!r}, "
                f"dimensions={recorded_dimensions}"
            ),
            configured_model,
            dimensions,
        )

def _parameterize_in_clause(values: Sequence[Any]) -> tuple[str, tuple[Any, ...]]:
    """Build placeholder-only IN clauses while keeping values parameterized."""
    params = tuple(values)
    if not params:
        raise ValueError("IN clause values must not be empty")
    return ",".join("?" for _ in params), params

def init_db() -> None:
    """Initializes the required tables in the database.

    Creates `chunks` for metadata/source and `chunks_vec` for the 
    corresponding fast vector index on embedding geometries.
    """
    os.makedirs(os.path.dirname(config.db_path), exist_ok=True)
    db = get_db()
    dimensions = _validated_embedding_dimensions()
    # Persistent: recorded in the file header, so every later connection —
    # including the read-only ``file:...?mode=ro`` ones doctor opens — sees
    # WAL. Readers no longer block on a writer's transaction (and vice versa),
    # which is what a long vec KNN read racing the watcher used to do under
    # the default DELETE journal. Leaves ``.db-wal`` / ``.db-shm`` sidecars
    # next to the DB while any connection is open; both are gitignored.
    db.execute("PRAGMA journal_mode=WAL")

    try:
        _ensure_embedding_space(db, dimensions)
    except Exception:
        db.close()
        raise
    db.execute("""
        CREATE TABLE IF NOT EXISTS chunks (
            id TEXT PRIMARY KEY,
            file_path TEXT NOT NULL,
            section_id TEXT,
            category TEXT,
            content TEXT NOT NULL,
            metadata JSON,
            created_at TEXT,
            last_updated TEXT
        )
    """)
    try:
        db.execute("ALTER TABLE chunks ADD COLUMN content_hash TEXT")
    except sqlite3.OperationalError:
        pass  # Column already exists

    # meta_hash gates the frontmatter-only refresh the body content_hash cannot
    # see. NULL on pre-upgrade rows, which makes the first reconcile of each
    # file a one-time metadata-only write to populate it — no re-embed.
    try:
        db.execute("ALTER TABLE chunks ADD COLUMN meta_hash TEXT")
    except sqlite3.OperationalError:
        pass  # Column already exists

    # The derived-text domain (palinode.core.projection): ``content`` is the
    # projected current-state text, ``projected_hash`` hashes it, and
    # ``projection_version`` says which rules produced it. ``content_hash``
    # stays a hash of the raw section — the source domain check_freshness
    # and anchor verification compare against. NULL on pre-upgrade rows,
    # which reconcile.plan treats as "not yet projected" and re-derives.
    for _col in ("projected_hash TEXT", "projection_version INTEGER"):
        try:
            db.execute(f"ALTER TABLE chunks ADD COLUMN {_col}")
        except sqlite3.OperationalError:
            pass  # Column already exists

    try:
        db.execute("ALTER TABLE chunks ADD COLUMN importance FLOAT DEFAULT 0.5")
        db.execute("ALTER TABLE chunks ADD COLUMN last_recalled TEXT")
        db.execute("ALTER TABLE chunks ADD COLUMN recall_count INT DEFAULT 0")
        db.execute("ALTER TABLE chunks ADD COLUMN memory_type TEXT DEFAULT 'general'")
    except sqlite3.OperationalError:
        pass  # Columns already exist

    # ADR-007 §3.2: session-deduplicated importance nudge. One row per
    # (chunk, session) that has already reinforced importance, so a second
    # explicit hit on the same memory in the same session does NOT re-nudge.
    # recall_count still increments on every hit (raw frequency); only the
    # importance nudge is deduplicated. Rows are cheap and never read on the
    # hot search path beyond the INSERT OR IGNORE membership test.
    db.execute("""
        CREATE TABLE IF NOT EXISTS recall_nudges (
            chunk_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            nudged_at TEXT,
            PRIMARY KEY (chunk_id, session_id)
        )
    """)

    db.execute("""
        CREATE TABLE IF NOT EXISTS triggers (
            id TEXT PRIMARY KEY,
            description TEXT NOT NULL,
            memory_file TEXT NOT NULL,
            threshold FLOAT DEFAULT 0.65,
            threshold_origin TEXT,
            cooldown_hours INT DEFAULT 24,
            last_fired TEXT,
            fire_count INT DEFAULT 0,
            created_at TEXT,
            enabled INT DEFAULT 1,
            expires_at TEXT,
            authority TEXT
        )
    """)
    # Acting-state expiry + authority (see palinode.core.expiry). NULL on
    # pre-upgrade rows: a trigger without expires_at never expires, exactly
    # as before; authority is display-only.
    for _col in ("expires_at TEXT", "authority TEXT"):
        try:
            db.execute(f"ALTER TABLE triggers ADD COLUMN {_col}")
        except sqlite3.OperationalError:
            pass  # Column already exists
    _migrate_trigger_thresholds(db)
    db.execute("""
        CREATE TABLE IF NOT EXISTS trigger_phrasings (
            trigger_id TEXT NOT NULL,
            position INTEGER NOT NULL,
            phrasing TEXT NOT NULL,
            embedding TEXT NOT NULL,
            PRIMARY KEY (trigger_id, position)
        )
    """)
    # Each trigger's own words (description + phrasings), one row per text,
    # porter-stemmed so "merged" meets "merge". The shared-term gate in
    # check_triggers reads it; see _trigger_shared_terms.
    db.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS triggers_fts USING fts5(
            trigger_id UNINDEXED,
            body,
            tokenize='porter unicode61'
        )
    """)
    _backfill_trigger_terms(db)
    db.execute(f"""
        CREATE VIRTUAL TABLE IF NOT EXISTS triggers_vec USING vec0(
            id TEXT PRIMARY KEY,
            embedding FLOAT[{dimensions}]
        )
    """)

    # Full-text search index for BM25 keyword matching.
    db.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
            content,
            file_path,
            category,
            content=chunks,
            content_rowid=rowid,
            tokenize='unicode61'  -- Fallback to default unicode61 (tokenchars limit: macos system sqlite parse error on "-./_#@")
        )
    """)

    # 1024 float dimensions for bge-m3 default
    db.execute(f"""
        CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vec USING vec0(
            id TEXT PRIMARY KEY,
            embedding FLOAT[{dimensions}]
        )
    """)

    # Auto-populate FTS5 index if chunks exist but FTS5 is empty
    # (handles upgrade from pre-1.5 databases)
    fts_count = db.execute("SELECT count(*) FROM chunks_fts").fetchone()[0]
    chunks_count = db.execute("SELECT count(*) FROM chunks").fetchone()[0]
    if fts_count == 0 and chunks_count > 0:
        db.execute("""
            INSERT INTO chunks_fts(rowid, content, file_path, category)
            SELECT rowid, content, file_path, category FROM chunks
        """)

    db.execute("""
        CREATE TABLE IF NOT EXISTS entities (
            entity_ref TEXT NOT NULL,
            file_path TEXT NOT NULL,
            category TEXT,
            last_seen TEXT,
            PRIMARY KEY (entity_ref, file_path)
        )
    """)
    db.execute("""
        CREATE INDEX IF NOT EXISTS idx_entities_ref ON entities(entity_ref)
    """)

    # ``WHERE file_path = ?`` is the reconcile / delete / recall-stat path
    # (per file, per event); ``ORDER BY created_at DESC LIMIT`` is
    # ``list_recent`` behind every empty-query search. Idempotent, so this
    # doubles as the migration for pre-existing databases.
    db.execute("""
        CREATE INDEX IF NOT EXISTS idx_chunks_file_path ON chunks(file_path)
    """)
    db.execute("""
        CREATE INDEX IF NOT EXISTS idx_chunks_created_at ON chunks(created_at)
    """)

    db.commit()
    db.close()


def fts5_delete_chunk(cursor: sqlite3.Cursor, chunk_id: str) -> None:
    """Remove a chunk's row from the external-content FTS5 index ``chunks_fts``.

    ``chunks_fts`` is declared ``content=chunks`` (an *external-content* FTS5
    table). Such a table cannot reliably drop its inverted-index tokens via a
    bare per-rowid ``DELETE`` — FTS5 has to re-derive the row's tokens from its
    column values to remove them, and a plain delete can leave those tokens
    orphaned (``count(chunks_fts) > count(chunks)`` until the next
    ``rebuild_fts()``, which silently corrupts BM25 keyword recall). The
    sanctioned removal is the special ``'delete'`` command, fed the column
    values exactly as they were indexed.

    MUST be called while the source ``chunks`` row still exists: the values are
    read from it. Best-effort — a missing source row or FTS mismatch is a no-op
    rather than an error (the periodic rebuild is the backstop).
    """
    row = cursor.execute(
        "SELECT rowid, content, file_path, category FROM chunks WHERE id = ?",
        (chunk_id,),
    ).fetchone()
    if row is None:
        return
    # Column order here must match the FTS5 column declaration
    # (content, file_path, category) — see the chunks_fts CREATE above.
    cursor.execute(
        """
        INSERT INTO chunks_fts(chunks_fts, rowid, content, file_path, category)
        VALUES ('delete', ?, ?, ?, ?)
        """,
        (row[0], row[1], row[2], row[3]),
    )


def _fts_holds_chunk(cur: sqlite3.Cursor, chunk_id: str) -> bool:
    """Does the FTS5 index hold a document for this chunk's rowid?

    ``chunks_fts_docsize`` has one row per indexed document (the same shadow
    table the doctor's sync check counts), keyed by the source rowid. A
    missing ``chunks`` row, a missing shadow table, or any error reads as
    "not held" so the caller skips the delete rather than risking one.
    """
    try:
        row = cur.execute(
            "SELECT 1 FROM chunks_fts_docsize WHERE id = "
            "(SELECT rowid FROM chunks WHERE id = ?)",
            (chunk_id,),
        ).fetchone()
    except Exception:
        return False
    return row is not None


def write_chunk_row(
    cur: sqlite3.Cursor,
    *,
    chunk_id: str,
    file_path: str,
    section_id: str,
    category: str,
    content: str,
    metadata_json: str,
    content_hash: str,
    meta_hash: str,
    created_at: str | None,
    last_updated: str | None,
    embedding: list[float],
    projected_hash: str | None = None,
    projection_version: int | None = None,
) -> tuple[bool, bool]:
    """Write one chunk's ``chunks`` + ``chunks_vec`` + ``chunks_fts`` rows.

    Cursor-taking so a caller owns the transaction (the reconcile path writes a
    whole file's chunks under one ``transaction()``). Returns ``(vec_ok,
    fts_ok)`` for per-index health. An empty ``embedding`` is the deliberate
    FTS-only path (deferred/keyword-only) and does not clear ``vec_ok``.

    ``content`` is the *derived* text (the current-text projection the
    embedder and FTS see); ``content_hash`` is over the *raw* section it was
    derived from, and ``projected_hash`` / ``projection_version`` describe
    the derived text. Leaving the last two ``None`` writes a row the reconcile
    planner will re-derive on its next pass, exactly like a pre-upgrade row.
    """
    vec_ok = True
    fts_ok = True

    # An existing row is about to have its ``content`` overwritten. The FTS5
    # tokens for that row can only be removed with the ``'delete'`` command
    # fed the values *as indexed* — i.e. the old content — so this must run
    # before the UPDATE below, while the chunks row still holds them. Without
    # it the old tokens stayed in the inverted index next to the new ones and
    # a term that no longer appears in the chunk kept matching it. Only done
    # when the FTS shadow table actually holds the rowid: a 'delete' for a
    # document FTS never indexed is undefined behaviour.
    if _fts_holds_chunk(cur, chunk_id):
        try:
            fts5_delete_chunk(cur, chunk_id)
        except Exception as _pre_exc:
            _store_logger.warning(
                "palinode.store: FTS5 pre-update delete failed for %r (file=%r) — "
                "stale tokens may linger until rebuild: %s",
                chunk_id, file_path, _pre_exc,
            )

    # H2: INSERT OR REPLACE would revert the recall columns (importance,
    # recall_count, last_recalled) — not in this column list — to defaults on
    # every re-index, wiping the ADR-007 reinforcement signal. ON CONFLICT DO
    # UPDATE refreshes only the content columns; a new row still gets defaults.
    cur.execute(
        """
        INSERT INTO chunks
        (id, file_path, section_id, category, content, metadata,
         created_at, last_updated, content_hash, meta_hash,
         projected_hash, projection_version)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            file_path = excluded.file_path,
            section_id = excluded.section_id,
            category = excluded.category,
            content = excluded.content,
            metadata = excluded.metadata,
            created_at = excluded.created_at,
            last_updated = excluded.last_updated,
            content_hash = excluded.content_hash,
            meta_hash = excluded.meta_hash,
            projected_hash = excluded.projected_hash,
            projection_version = excluded.projection_version
        """,
        (
            chunk_id, file_path, section_id, category, content, metadata_json,
            created_at, last_updated, content_hash, meta_hash,
            projected_hash, projection_version,
        ),
    )

    # --- vec0 index -----------------------------------------------------------
    if not embedding:
        # Deferred/keyword-only row: no vector yet. The absent chunks_vec row
        # is the exact signal reconcile.plan re-indexes on, so the row
        # converges once the embedder is reachable. Deliberate skip, not a
        # failure: vec_ok untouched. Any vector already stored for this id
        # described the *previous* text and must go with it — left in place
        # it would read as "embedded" and the re-embed would never come.
        _store_logger.debug(
            "palinode.store: empty embedding for %r — chunks+FTS only, "
            "vec write deferred", chunk_id,
        )
        try:
            cur.execute("DELETE FROM chunks_vec WHERE id = ?", (chunk_id,))
        except Exception as _stale_exc:
            _store_logger.debug(
                "palinode.store: stale chunks_vec drop skipped for %r: %s",
                chunk_id, _stale_exc,
            )
    else:
        emb_json = json.dumps(embedding)
        try:
            cur.execute("DELETE FROM chunks_vec WHERE id = ?", (chunk_id,))
        except Exception as _del_exc:
            _store_logger.debug(
                "palinode.store: chunks_vec pre-INSERT DELETE skipped for %r: %s",
                chunk_id, _del_exc,
            )
        try:
            cur.execute(
                "INSERT INTO chunks_vec (id, embedding) VALUES (?, ?)",
                (chunk_id, emb_json),
            )
        except Exception as _ins_exc:
            _store_logger.debug(
                "palinode.store: chunks_vec INSERT collided for %r — forcing replace: %s",
                chunk_id, _ins_exc,
            )
            try:
                cur.execute("DELETE FROM chunks_vec WHERE id = ?", (chunk_id,))
                cur.execute(
                    "INSERT INTO chunks_vec (id, embedding) VALUES (?, ?)",
                    (chunk_id, emb_json),
                )
            except Exception as _retry_exc:
                _store_logger.error(
                    "palinode.store: chunks_vec write failed for %r "
                    "(file=%r, content_hash=%s) — chunk absent from vector index: %s",
                    chunk_id, file_path, content_hash[:12], _retry_exc,
                    exc_info=True,
                )
                vec_ok = False

    # --- FTS5 index -----------------------------------------------------------
    # Always INSERT first. On UNIQUE (rowid already synced), fall back to
    # DELETE + re-INSERT. Never DELETE-first on a fresh row: against an empty
    # FTS5 table with sqlite-vec loaded that raises "database disk image is
    # malformed".
    try:
        cur.execute(
            """
            INSERT INTO chunks_fts(rowid, content, file_path, category)
            SELECT rowid, content, file_path, category
            FROM chunks WHERE id = ?
            """,
            (chunk_id,),
        )
    except Exception:
        try:
            fts5_delete_chunk(cur, chunk_id)
            cur.execute(
                """
                INSERT INTO chunks_fts(rowid, content, file_path, category)
                SELECT rowid, content, file_path, category
                FROM chunks WHERE id = ?
                """,
                (chunk_id,),
            )
        except Exception as _fts_retry_exc:
            _store_logger.warning(
                "palinode.store: FTS5 sync failed for %r (file=%r) — "
                "periodic rebuild will recover: %s",
                chunk_id, file_path, _fts_retry_exc,
            )
            fts_ok = False

    return vec_ok, fts_ok


def write_chunk_meta(
    cur: sqlite3.Cursor, chunk_id: str, metadata_json: str, meta_hash: str,
) -> None:
    """Refresh a chunk's cached frontmatter without re-embedding.

    The body is unchanged, so ``chunks_fts`` (indexed on the body) needs no
    touch and the vector stays valid; only the metadata JSON and its hash move.
    """
    cur.execute(
        "UPDATE chunks SET metadata = ?, meta_hash = ? WHERE id = ?",
        (metadata_json, meta_hash, chunk_id),
    )


def write_chunk_projection(
    cur: sqlite3.Cursor, chunk_id: str, projected_hash: str, projection_version: int,
) -> None:
    """Stamp a chunk's projection hash and version without rewriting its text.

    For a row whose stored ``content`` already equals the current projection
    (a pre-upgrade row of a section with nothing to project out): the derived
    text, its vector and its FTS tokens are all correct, only the stamp is
    missing. Writing the stamp alone is what keeps the migration from
    re-embedding a whole store.
    """
    cur.execute(
        "UPDATE chunks SET projected_hash = ?, projection_version = ? WHERE id = ?",
        (projected_hash, projection_version, chunk_id),
    )


def prune_chunk_ids(cur: sqlite3.Cursor, ids: Sequence[str]) -> None:
    """Delete the given chunk rows and their vec/FTS entries.

    FTS5 removal runs first, while the source ``chunks`` rows still exist — the
    sanctioned ``'delete'`` reads column values off them to re-derive tokens.
    """
    if not ids:
        return
    for chunk_id in ids:
        try:
            fts5_delete_chunk(cur, chunk_id)
        except Exception:
            pass  # FTS5 may be out of sync — periodic rebuild is the backstop.
    placeholders, params = _parameterize_in_clause(ids)
    # B608: placeholders is "?,?,..." from _parameterize_in_clause; values bound.
    cur.execute(f"DELETE FROM chunks WHERE id IN ({placeholders})", params)  # nosec B608
    try:
        cur.execute(f"DELETE FROM chunks_vec WHERE id IN ({placeholders})", params)  # nosec B608
    except Exception as e:
        # A failed vec0 prune leaves orphan vectors no rebuild reclaims.
        _store_logger.debug(
            "chunks_vec prune failed; vectors may be orphaned "
            "ids_count=%d error=%r", len(params), str(e),
        )


def replace_entities(
    cur: sqlite3.Cursor,
    file_path: str,
    entities: list[str],
    category: str,
    now: str,
) -> None:
    """Replace a file's entity rows — DELETE then INSERT, not accumulate.

    The old insert-only ``upsert_entities`` left a changed ref's stale row
    behind and deleted nothing when every ref was removed. The leading DELETE
    is what makes a correction a correction.
    """
    cur.execute("DELETE FROM entities WHERE file_path = ?", (file_path,))
    for entity_ref in entities:
        cur.execute(
            """
            INSERT OR REPLACE INTO entities (entity_ref, file_path, category, last_seen)
            VALUES (?, ?, ?, ?)
            """,
            (entity_ref, file_path, category, now),
        )


_DELETE_BATCH_SIZE = 500  # an IN list stays under SQLite's bound-variable limit


def delete_file_chunks(file_path: str) -> None:
    """Deletes all chunks associated with a specific file path.

    Args:
        file_path (str): The path to the file whose chunks should be erased.
    """
    delete_chunks_for_file_paths([file_path])


def delete_chunks_for_file_paths(file_paths: Iterable[str]) -> None:
    """Delete the chunks and entities of every given file path in one transaction."""
    paths = list(file_paths)
    db = get_db()
    try:
        cursor = db.cursor()
        for start in range(0, len(paths), _DELETE_BATCH_SIZE):
            batch = paths[start:start + _DELETE_BATCH_SIZE]
            path_placeholders, path_params = _parameterize_in_clause(batch)
            # B608 rationale - placeholders is "?,?,..." from _parameterize_in_clause; values bound via params
            cursor.execute(f"SELECT id FROM chunks WHERE file_path IN ({path_placeholders})", path_params)  # nosec B608
            ids = [row["id"] for row in cursor.fetchall()]
            if ids:
                # Clean FTS5 index before deleting the source rows (best-effort).
                # Must run first: the sanctioned 'delete' reads column values off the
                # still-present chunks row to re-derive the tokens to remove.
                for chunk_id in ids:
                    try:
                        fts5_delete_chunk(cursor, chunk_id)
                    except Exception:
                        pass  # FTS5 may be out of sync — periodic rebuild handles this

                for id_start in range(0, len(ids), _DELETE_BATCH_SIZE):
                    placeholders, params = _parameterize_in_clause(ids[id_start:id_start + _DELETE_BATCH_SIZE])
                    cursor.execute(f"DELETE FROM chunks WHERE id IN ({placeholders})", params)  # nosec B608
                    cursor.execute(f"DELETE FROM chunks_vec WHERE id IN ({placeholders})", params)  # nosec B608
            cursor.execute(f"DELETE FROM entities WHERE file_path IN ({path_placeholders})", path_params)  # nosec B608
        db.commit()
    finally:
        db.close()


def gc_orphaned_chunks(valid_paths: Collection[str]) -> tuple[int, int]:
    """Delete indexed chunks whose source file is no longer on disk.

    Args:
        valid_paths: The complete set of valid markdown paths from the current
            filesystem walk.

    Returns:
        ``(paths_removed, chunks_removed)``.
    """
    valid_path_set = set(valid_paths)
    db = get_db()
    try:
        rows = db.execute(
            "SELECT file_path, COUNT(*) AS chunk_count FROM chunks GROUP BY file_path"
        ).fetchall()
    finally:
        db.close()

    orphan_rows = [
        (row["file_path"], row["chunk_count"])
        for row in rows
        if row["file_path"] not in valid_path_set
    ]
    for file_path, _chunk_count in orphan_rows:
        delete_file_chunks(file_path)

    return len(orphan_rows), sum(chunk_count for _file_path, chunk_count in orphan_rows)

def rebuild_fts() -> int:
    """Rebuild the FTS5 index from scratch.

    Drops and recreates the FTS5 table, repopulating from chunks.
    Use when FTS5 gets corrupted (external content tables are fragile).

    Returns:
        Number of chunks indexed.
    """
    db = get_db()
    db.execute("DROP TABLE IF EXISTS chunks_fts")
    db.execute("""
        CREATE VIRTUAL TABLE chunks_fts USING fts5(
            content, file_path, category,
            content=chunks, content_rowid=rowid,
            tokenize='unicode61'  -- Fallback to default unicode61 (tokenchars limit: macos system sqlite parse error on "-./_#@")
        )
    """)
    db.execute("""
        INSERT INTO chunks_fts(rowid, content, file_path, category)
        SELECT rowid, content, file_path, category FROM chunks
    """)
    db.commit()
    count = db.execute("SELECT count(*) FROM chunks_fts").fetchone()[0]
    db.close()
    return count


def search(query_embedding: list[float], category: str | None = None,
           status_exclude_list: list[str] | None = None, top_k: int = 10, threshold: float = 0.6,
           date_after: str | None = None, date_before: str | None = None,
           record_access: bool = True,
           kind_exclude_list: Sequence[str] | None = None,
           mode: str = "explicit", session_id: str | None = None,
           chunk_ids: Sequence[str] | None = None) -> list[dict[str, Any]]:
    """Search the vector index for semantically similar memory chunks.

    Performs cosine similarity search via SQLite-vec, filtering by category
    and status. Returns raw candidates: no ranking stage (RRF, decay,
    priority nudge, ambient-context boost, daily-file penalty, per-file
    dedup) runs here — that pipeline lives entirely in
    :func:`palinode.core.ranker.rank_hybrid`, reached via
    :func:`search_hybrid` (including its ``use_fts=False`` vector-only mode).
    Callers that need ranked, boosted, or daily-penalized results must go
    through ``search_hybrid``, not this function (the fix for the
    double-applied daily penalty).

    Args:
        query_embedding (list[float]): 1024-dimensional embedding vector (BGE-M3 defaults).
        category (str | None): Optional filter (e.g., "person", "project", "decision").
        status_exclude_list (list[str] | None): Disregarded meta status defaults (e.g., "archived").
            Uses `config.search.exclude_status` if unset.
        top_k (int): Maximum number of results to return.
        threshold (float): Minimum cosine similarity score (0.0-1.0).
        kind_exclude_list (Sequence[str] | None): ADR-015 §2.3 recall-exclusion.
            None → exclude DEFAULT_RECALL_EXCLUDED_KINDS (telemetry). Empty
            sequence → exclude nothing (include telemetry).
        chunk_ids (Sequence[str] | None): When set, only these chunks are ranked.

    Returns:
        list[dict]: List of dicts with keys: file_path, section_id, content, category,
            metadata, score. Sorted by score in descending order.

    Note:
        SQLite-vec natively returns L2 distance. We convert this mathematically to cosine
        similarity using: score = 1.0 - (distance² / 2.0).
        This is perfectly valid because BGE-M3 embeddings are consistently L2-normalized.
    """
    if status_exclude_list is None:
        status_exclude_list = config.search.exclude_status

    # use try/finally so the connection is closed on all paths (exception
    # during row processing previously left it open).
    db = get_db()
    try:
        cursor = db.cursor()
        query_vec_json = json.dumps(query_embedding)

        sql = """
            SELECT c.*, v.distance
            FROM chunks_vec v
            JOIN chunks c ON v.id = c.id
            WHERE v.embedding MATCH ? AND k = ?
        """
        # Grab slightly more than we need so we can safely filter out exclusions
        # without running out of return slots, but never ask sqlite-vec for a
        # `k` past its ceiling — it raises rather than returning fewer rows, and
        # callers stack multipliers on top of this one (see VEC_KNN_MAX_K).
        params = [query_vec_json, min(top_k * 3, VEC_KNN_MAX_K)]
        if chunk_ids is not None:
            # sqlite-vec answers no rows at all when one listed id has no vector.
            embedded_ids = [row[0] for row in cursor.execute(
                "SELECT id FROM chunks_vec WHERE id IN (SELECT value FROM json_each(?))",
                (json.dumps(list(chunk_ids)),),
            )]
            # Inside the KNN query, so `k` counts only these chunks; one JSON value
            # carries any number of ids past SQLite's bound-parameter limit.
            sql += " AND v.id IN (SELECT value FROM json_each(?))"
            params.append(json.dumps(embedded_ids))
        if category:
            sql += " AND c.category = ?"
            params.append(category)

        cursor.execute(sql, tuple(params))
        rows = cursor.fetchall()
    finally:
        db.close()

    results = []
    for row in rows:
        meta = json.loads(row["metadata"]) if row["metadata"] else {}
        if meta.get("status", "active") in status_exclude_list:
            continue
        # ADR-015 §2.3: hard-exclude telemetry/machine writes from default recall.
        if _excluded_by_kind(meta, kind_exclude_list):
            continue

        if (date_after or date_before) and not in_date_window(
            meta.get("last_updated", row["created_at"]), date_after, date_before
        ):
            continue

        # Mathematical conversion: L2 distance → Cosine similarity
        # Applies because BGE-M3 (default embedding engine) produces strictly L2-normalized vectors.
        dist = row["distance"] or 0
        score = 1.0 - ((dist ** 2) / 2.0)

        if score < threshold:
            continue

        result_entry: dict[str, Any] = {
            "id": row["id"] if "id" in row.keys() else None,
            "file_path": row["file_path"],
            "section_id": row["section_id"],
            "content": row["content"],
            "category": row["category"],
            "metadata": meta,
            "content_hash": row["content_hash"] if "content_hash" in row.keys() else None,
            # ADR-007 §3.4 decay-on-read reads the access-metadata *columns*
            # (chunks.importance / chunks.last_recalled), not frontmatter.
            "importance": row["importance"] if "importance" in row.keys() else None,
            "last_recalled": row["last_recalled"] if "last_recalled" in row.keys() else None,
            "recall_count": row["recall_count"] if "recall_count" in row.keys() else 0,
            "score": score,
            "raw_score": score,
        }
        # surface confidence as top-level key when present in frontmatter.
        if "confidence" in meta:
            result_entry["confidence"] = meta["confidence"]
        results.append(result_entry)
        if len(results) >= top_k:
            break

    # Record retrieval access metadata (ADR-006/007): batched, resilient.
    # Suppressed when called as the inner vector pass of search_hybrid, which
    # records recall against its final merged hit set instead (avoids double-
    # counting intermediate candidates).
    if record_access and results:
        record_recall([r.get("id") for r in results], mode=mode, session_id=session_id)

    return results


def search_internal(
    query_embedding: list[float],
    category: str | None = None,
    status_exclude_list: list[str] | None = None,
    top_k: int = 10,
    threshold: float = 0.6,
    date_after: str | None = None,
    date_before: str | None = None,
    kind_exclude_list: "Sequence[str] | None" = None,
) -> list[dict[str, Any]]:
    """Vector search for internal / maintenance callers — recall is never recorded.

    Thin wrapper around :func:`search` with ``record_access`` hard-set to
    ``False``.  Use this for any internal candidate lookup (consolidation dedup,
    orphan repair, cluster/topic maintenance) so maintenance scans cannot
    accidentally inflate ``recall_count`` or nudge ``importance`` (ADR-015 H1).

    The ``record_access`` parameter is intentionally absent from this signature:
    callers cannot override it.  If you need the full ``search()`` API (including
    ``mode`` / ``session_id`` for user-facing recall), call :func:`search` directly
    and set ``record_access=True`` explicitly.
    """
    return search(
        query_embedding=query_embedding,
        category=category,
        status_exclude_list=status_exclude_list,
        top_k=top_k,
        threshold=threshold,
        date_after=date_after,
        date_before=date_before,
        kind_exclude_list=kind_exclude_list,
        record_access=False,  # hard-set; cannot be overridden via this API
    )


def get_stats() -> dict[str, int]:
    """Retrieves basic indexing statistical metrics.

    Returns:
        dict[str, int]: A dictionary detailing 'total_files' and 'total_chunks'.
    """
    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT count(DISTINCT file_path) as files, count(id) as chunks FROM chunks")
    row = cursor.fetchone()
    db.close()
    return {"total_files": row["files"], "total_chunks": row["chunks"]}


# ── named reads ──────────────────────────────────────────────────────────────
#
# The read questions the recall path, the evidence layer and the inspector ask
# of the derived index, each answered here so no caller writes SQL against the
# ``chunks`` tables. ``reader()`` holds one connection for a caller that asks
# several (the evidence layer, per run).

_REVERSE_LINKS_SQL = """
SELECT DISTINCT c.file_path AS file_path, 'superseded_by' AS field, j.value AS value
  FROM chunks c, json_each(c.metadata, '$.superseded_by') j
 WHERE c.metadata LIKE '%"superseded_by"%' AND j.type = 'text'
UNION ALL
SELECT DISTINCT c.file_path, 'contradicts', j.value
  FROM chunks c, json_each(c.metadata, '$.contradicts') j
 WHERE c.metadata LIKE '%"contradicts"%' AND j.type = 'text'
UNION ALL
SELECT DISTINCT c.file_path, 'backed_by', j.value
  FROM chunks c, json_each(c.metadata, '$.backed_by') j
 WHERE c.metadata LIKE '%"backed_by"%' AND j.type = 'text'
"""


class ChunkReader:
    """Named reads over the derived index, on one connection."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self._db = db

    def section_hashes(
        self, paths: Sequence[str],
    ) -> list[tuple[str, str | None, str | None]]:
        """``(file_path, section_id, content_hash)`` for every chunk stored under ``paths``."""
        if not paths:
            return []
        placeholders, params = _parameterize_in_clause(list(paths))
        rows = self._db.execute(
            "SELECT file_path, section_id, content_hash FROM chunks "  # nosec B608
            f"WHERE file_path IN ({placeholders})",
            params,
        ).fetchall()
        return [(row["file_path"], row["section_id"], row["content_hash"]) for row in rows]

    def reverse_links(self) -> list[tuple[str, str, str]]:
        """``(citing file_path, field, cited value)`` for every link-field entry.

        The fields are ``superseded_by``, ``contradicts`` and ``backed_by``.
        """
        rows = self._db.execute(_REVERSE_LINKS_SQL).fetchall()
        return [(row["file_path"], row["field"], row["value"]) for row in rows]

    def stored_vector(self, chunk_id: str) -> list[float] | None:
        """The embedding stored for ``chunk_id``, or ``None`` when it has none."""
        row = self._db.execute(
            "SELECT vec_to_json(embedding) AS v FROM chunks_vec WHERE id = ?", (chunk_id,)
        ).fetchone()
        if not row or not row["v"]:
            return None
        try:
            vec = json.loads(row["v"])
        except ValueError:
            return None
        return vec if isinstance(vec, list) and vec else None

    def indexed_files(self, *, vectorless: bool = False) -> Iterator[tuple[str, dict[str, Any]]]:
        """``(file_path, metadata)`` once per indexed file, lazily.

        ``vectorless`` keeps only files with a chunk that has no vector yet.
        Lazy so a caller that stops at the first file it wants reads no further.
        """
        if vectorless:
            # NOT IN over one read of the vec ids, not a correlated NOT EXISTS:
            # vec0 has no index for a per-row id probe, so the correlated form
            # scanned the vector table once per chunk (2.7 s on a 12k-chunk
            # store, paid by every /resolve and receipt search).
            sql = ("SELECT c.file_path, c.metadata FROM chunks c "
                   "WHERE c.id NOT IN (SELECT id FROM chunks_vec) GROUP BY c.file_path")
        else:
            sql = "SELECT file_path, metadata FROM chunks GROUP BY file_path"
        for row in self._db.execute(sql):
            yield row["file_path"], json.loads(row["metadata"]) if row["metadata"] else {}

    def chunk_count(self) -> int:
        (count,) = self._db.execute("SELECT count(*) FROM chunks").fetchone()
        return int(count)

    def vector_count(self) -> int:
        (count,) = self._db.execute("SELECT count(*) FROM chunks_vec").fetchone()
        return int(count)

    def indexed_paths(self) -> list[str]:
        """Every distinct ``file_path`` the index holds."""
        return [row[0] for row in self._db.execute("SELECT DISTINCT file_path FROM chunks")]

    def list_indexed_paths_for_store_path(
        self, roots: Iterable[str], target: str,
    ) -> tuple[list[str], list[str]]:
        """The indexed paths a store path covers, split by where they lie.

        ``roots`` each end in ``/``. The first list holds ``target`` and every file
        under it, in each root. The second holds every indexed path under none of
        the roots, which the caller must resolve itself. Both are binary ranges on
        the file path index, so a sibling that only sorts beside ``target`` is not
        returned and the cost does not grow with the size of the index.
        """
        roots = tuple(roots)
        under_roots: list[str] = []
        for root in roots:
            at = root + target
            rows = self._db.execute(
                "SELECT file_path FROM chunks WHERE file_path = ? "
                "UNION SELECT file_path FROM chunks WHERE file_path >= ? AND file_path < ?",
                (at, at + "/", at + "0"),  # "0" is the byte after "/"
            ).fetchall()
            under_roots.extend(row["file_path"] for row in rows)

        spans: list[tuple[str, str]] = []
        for low, high in sorted({(root, root[:-1] + "0") for root in roots}):
            if spans and low < spans[-1][1]:
                spans[-1] = (spans[-1][0], max(spans[-1][1], high))
            else:
                spans.append((low, high))
        gaps: list[tuple[str | None, str | None]] = []
        previous_high: str | None = None
        for low, high in spans:
            gaps.append((previous_high, low))
            previous_high = high
        gaps.append((previous_high, None))

        outside_roots: list[str] = []
        for low, high in gaps:
            conditions = []
            params: list[str] = []
            if low is not None:
                conditions.append("file_path >= ?")
                params.append(low)
            if high is not None:
                conditions.append("file_path < ?")
                params.append(high)
            where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
            rows = self._db.execute(
                f"SELECT DISTINCT file_path FROM chunks{where}",  # nosec B608 - fixed fragments, bound values
                params,
            ).fetchall()
            outside_roots.extend(row["file_path"] for row in rows)
        return under_roots, outside_roots

    def recall_for_file(self, file_path: str) -> tuple[int, str | None]:
        """Summed ``recall_count`` and the latest ``last_recalled`` over a file's chunks."""
        rows = self._db.execute(
            "SELECT recall_count, last_recalled FROM chunks WHERE file_path = ?", (file_path,),
        ).fetchall()
        total = sum((row["recall_count"] or 0) for row in rows)
        recalls = [row["last_recalled"] for row in rows if row["last_recalled"]]
        return total, (max(recalls) if recalls else None)

    def file_chunk_summary(self) -> list[tuple[str, int, str | None]]:
        """``(file_path, chunk count, newest created_at)`` per file, newest first."""
        rows = self._db.execute(
            "SELECT file_path, COUNT(*) AS chunks, MAX(created_at) AS recent "
            "FROM chunks GROUP BY file_path ORDER BY recent DESC, file_path"
        ).fetchall()
        return [(row["file_path"], int(row["chunks"]), row["recent"]) for row in rows]


@contextmanager
def reader(*, with_vector_index: bool = True) -> Iterator[ChunkReader]:
    """A :class:`ChunkReader` on one connection, closed on exit.

    ``with_vector_index=False`` skips loading sqlite-vec, which a per-event
    caller cannot afford; the reads of ``chunks_vec`` then fail.
    """
    db = get_db() if with_vector_index else _get_db_without_vec()
    try:
        yield ChunkReader(db)
    finally:
        db.close()

def sanitize_fts_query(query: str) -> str:
    """
    Sanitize query for SQLite FTS5 to prevent syntax errors.
    Handles hyphenated terms, unmatched quotes, and dangling boolean operators.
    Adapted from NousResearch/hermes-agent (MIT).

    Args:
        query: Raw search query string from the user or internal call.

    Returns:
        A sanitized query string safe for FTS5 MATCH expressions.
    """
    # Remove boolean operators that FTS5 would misinterpret
    query = re.sub(r'\b(AND|OR|NOT)\b', ' ', query, flags=re.IGNORECASE)
    # Replace every remaining non-word, non-whitespace character with a space.
    # FTS5 barewords admit only [A-Za-z0-9_] and non-ASCII, so anything else —
    # quotes, hyphens, and syntax/operator characters like ? : ( ) * ^ { } . —
    # is an operator or a MATCH syntax error when it reaches the parser. A
    # trailing '?' alone raised "fts5: syntax error", which cost hybrid search
    # its BM25 arm on every question-shaped query. Subsumes the former
    # quote-stripping and hyphen-to-space rules.
    query = re.sub(r'[^\w\s]', ' ', query)
    # Normalize whitespace
    query = ' '.join(query.split())
    # Ensure non-empty. '""' is the empty phrase: valid FTS5 that matches
    # nothing. (The old fallback '*' was itself a MATCH syntax error.)
    return query if query else '""'


#: Words that carry no keyword signal: articles, prepositions, pronouns,
#: auxiliaries, interrogatives. Question-shaped queries are mostly these, and
#: under FTS5's implicit AND every one of them had to co-occur in the chunk.
FTS_STOPWORDS = frozenset("""
a an the and or but if then of in on at to for from by with about as into like through after over
between out against during without before under around among is are was were be been being am do
does did doing have has had having i me my mine we our ours you your yours he him his she her hers it
its they them their theirs this that these those what which who whom whose how much many when where
why will would shall should can could may might must not no nor so than too very just also there here
s t d ll m re ve
""".split())


def fts_match_units(query: str) -> list[str]:
    """The quoted phrase units :func:`fts_match_expression` ORs together.

    Split out because the units are needed twice: once to build the MATCH
    expression, and once to price the query — :func:`bm25_query_scale` asks the
    index how rare each unit is. Building the expression and then splitting the
    string back apart would be a second parser to keep in step with the first.

    Returns ``[]`` for a query with no word characters.
    """
    units: list[str] = []
    for raw in query.split():
        words = sanitize_fts_query(raw)
        if words == '""':
            continue
        units.append('"' + words + '"')
    if not units:
        return []
    content = [u for u in units if u.strip('"').lower() not in FTS_STOPWORDS]
    return content or units


def fts_match_expression(query: str) -> str:
    """Turn a natural-language query into an FTS5 MATCH expression that a
    question can actually satisfy.

    FTS5 joins bare terms with implicit AND, so ``"why does consolidation skip
    groups"`` required all five words in one chunk and matched nothing — for
    the dominant caller shape (an agent asking a question) hybrid search was
    vector-only. Measured on LongMemEval-V2 web, the empty arm cost 5.8 points
    on exact-label questions against an OR-joined arm (the implicit-AND finding).

    Rules, in order:

    * Each whitespace-delimited raw token is sanitized on its own. A token that
      sanitizes to several words — ``CVE-2026-31889``, ``v0.16.0``,
      ``palinode/core`` — becomes a *phrase* (``"cve 2026 31889"``) so an
      identifier still has to match exactly and in order. A single word is
      quoted as a one-word phrase (quoting sidesteps every bareword rule).
    * Stopword units are dropped. If nothing survives, every unit is kept:
      ``"what is it"`` should still match something rather than nothing.
    * Units are joined with ``OR``. BM25 already scores a chunk higher for each
      additional matched term, so a short query ranks as it did under AND and a
      question finally reaches the arm at all.

    Returns ``'""'`` (the empty phrase, valid and matching nothing) for a
    query with no word characters.
    """
    return " OR ".join(fts_match_units(query)) or '""'


#: The floor FTS5's own ``bm25()`` clamps a non-discriminating term's IDF to
#: (``fts5_aux.c``: ``if( idf<=0.0 ) idf = 1e-6``). A term in half the store or
#: more scores this, i.e. nothing — and the scale below has to read that back
#: rather than divide by it.
_BM25_IDF_FLOOR = 1e-6


def _fts_doc_count(db: sqlite3.Connection, table: str) -> float:
    """N as FTS5's ``bm25()`` sees it: the rows of *table*'s index."""
    # The only interpolated value is the table name, an identifier chosen by
    # the caller in code and checked here — never a query string.
    if not table.isidentifier():
        raise ValueError(f"not an FTS5 table name: {table!r}")
    try:
        return float(
            db.execute(f"SELECT count(*) FROM {table}_docsize").fetchone()[0]  # nosec B608
        )
    except sqlite3.Error:
        # No docsize shadow table (``columnsize=0``): the index's own row count
        # is the same N bm25() uses.
        return float(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0])  # nosec B608


def fts_unit_counts(
    db: sqlite3.Connection, units: Sequence[str], *, table: str = "chunks_fts"
) -> dict[str, int]:
    """How many documents of *table* hold each unit (its ``df``). One query per
    distinct unit; shared by the scale and the chance figure below."""
    if not table.isidentifier():
        raise ValueError(f"not an FTS5 table name: {table!r}")
    counts: dict[str, int] = {}
    for unit in dict.fromkeys(units):
        row = db.execute(
            f"SELECT count(*) FROM {table} WHERE {table} MATCH ?",  # nosec B608
            (unit,),
        ).fetchone()
        counts[unit] = int(row[0] if row else 0)
    return counts


def bm25_query_scale(
    db: sqlite3.Connection,
    units: Sequence[str],
    *,
    table: str = "chunks_fts",
    counts: Mapping[str, int] | None = None,
) -> float:
    """What this query's best possible BM25 score is, in this index.

    FTS5's ``bm25()`` sums ``IDF(unit) × saturation(frequency, length)`` over
    the query's phrases, with ``saturation == 1.0`` for a phrase appearing once
    in an average-length document. So the sum of the per-unit IDFs is the score
    of a *reference document*: one that contains every unit of the query once
    and is of average length. Dividing by it turns an absolute BM25 into "how
    much of the evidence this query could possibly find is in this chunk",
    which is the same number on a three-record store and a three-million-record
    one — where ``|bm25| / 25`` was a constant fraction of nothing, growing
    with corpus size (IDF ≈ log N/df) and with the number of query terms, so
    an exact identifier hit scored 0.02 on a small store and 0.20 on a larger
    one having found precisely the same thing.

    Two decisions the arithmetic does not make on its own:

    * **A unit the store has never seen still counts**, priced as if exactly
      one document held it (``df = 1``, the rarest a term can actually be).
      Pricing only the units the corpus holds looks principled and is the
      opposite of useful: a query mostly made of words the store does not know
      would then be *easy* to cover completely, and the questions with no
      answer in the store are exactly the ones carrying unknown words.
      Measured on the packaged relevance fixture, that variant put five of the
      fourteen no-answer questions at a perfect 1.0. Measured again with the
      co-occurrence rule in :mod:`palinode.core.confidence` in place, it still
      made four of them ``confident``: the vector arm's corroboration rule
      depends on an unknown word pulling this score down.
    * **A unit with nothing rare about it is kept at FTS5's own floor**, not
      dropped. A term in half the store or more has ``IDF <= 0``, which
      ``bm25()`` clamps to ``_BM25_IDF_FLOOR``; carrying the same clamp here
      keeps the sum a faithful ceiling for the score being divided, and on a
      store small enough that *every* term is common (with two documents no
      term can be rare) the ratio is still the fraction of the query's units
      this chunk holds. What such a score cannot tell anyone is that the query
      had nothing discriminating in it — the standing limit of a coverage
      scale, recorded with the marks in :mod:`palinode.core.confidence`.

    ``db`` is an open connection; ``units`` are :func:`fts_match_units`'
    phrases; ``table`` is the FTS5 index to price them against, which is the
    chunk index for every product caller (``bench.trigger_phrasing`` scores the
    same arm over an index of trigger descriptions). ``counts`` are the units'
    document frequencies when the caller already has them
    (:func:`fts_unit_counts`). Returns ``0.0`` when there is nothing to price
    — no units, or an empty index — which :func:`search_fts` reads as "no
    keyword evidence". Costs one ``count(*)`` per distinct unit unless
    ``counts`` is given, on top of the search itself.
    """
    if not units:
        return 0.0
    n_docs = _fts_doc_count(db, table)
    if n_docs <= 0.0:
        return 0.0
    if counts is None:
        counts = fts_unit_counts(db, units, table=table)
    total = 0.0
    for unit in units:
        # An absent unit is priced at the rarest a present one can be.
        df = max(counts.get(unit, 0), 1)
        idf = math.log((n_docs - df + 0.5) / (df + 0.5))
        total += idf if idf > 0.0 else _BM25_IDF_FLOOR
    return total


def keyword_unit_hits(
    db: sqlite3.Connection,
    units: Sequence[str],
    rowids: Sequence[int],
    *,
    table: str = "chunks_fts",
) -> dict[int, frozenset[str]]:
    """Which of the query's units each candidate row holds, lowercased.

    A row of a one-unit query holds that unit (the row came from matching it),
    so no query is run; otherwise one query per distinct unit, restricted to
    the candidate rows — the queries :func:`keyword_chance` needs anyway, so a
    caller that wants both passes these hits on to it.
    """
    distinct = list(dict.fromkeys(units))
    ids = list(dict.fromkeys(int(r) for r in rowids))
    if not ids or not distinct:
        return {rowid: frozenset() for rowid in ids}
    if len(distinct) == 1:
        return dict.fromkeys(ids, frozenset({distinct[0].lower()}))
    if not table.isidentifier():
        raise ValueError(f"not an FTS5 table name: {table!r}")
    hits: dict[int, set[str]] = {rowid: set() for rowid in ids}
    marks = ",".join("?" * len(ids))
    for unit in distinct:
        for (rowid,) in db.execute(
            f"SELECT rowid FROM {table} WHERE {table} MATCH ? "  # nosec B608
            f"AND rowid IN ({marks})",
            (unit, *ids),
        ):
            hits[rowid].add(unit.lower())
    return {rowid: frozenset(found) for rowid, found in hits.items()}


def keyword_chance(
    db: sqlite3.Connection,
    units: Sequence[str],
    rowids: Sequence[int],
    *,
    table: str = "chunks_fts",
    counts: Mapping[str, int] | None = None,
    hits: Mapping[int, frozenset[str]] | None = None,
) -> dict[int, float | None]:
    """How many documents of this index chance alone would give each row's
    combination of the query's terms.

    A row holding units ``u1 … uk`` of the query gets ``N × Π df(ui) / N``:
    the expected number of documents that would hold all of them together if
    terms fell into documents independently. Below 1.0 the row's combination
    is rarer than chance — the terms are together because the row is about
    them. At 1.0 or more it is what any index of this size and vocabulary hands
    to such a query: a single term (its own ``df``, always at least 1), or a
    pair of everyday terms in a store that uses both everywhere ("commit" and
    "push" across a store of session notes).

    It reads what normalized BM25 cannot. That score is coverage of the query's
    IDF, so one rare term repeated in a chunk can carry a short query past the
    keyword arm's confident mark on its own, and the IDF it prices is relative
    to this store: in a large store of one project's work notes, the ordinary
    vocabulary of operations requests is rare enough per term to look
    specific, while appearing in hundreds of chunks. The figure counts those
    chunks rather than weighing their terms. Independence makes it generous:
    words that travel together (a project's own jargon) co-occur more often
    than the product predicts, so a combination below 1.0 here can still be
    ordinary, never the reverse.

    Returns ``{rowid: figure}`` for every row in *rowids*. The figure is
    ``None`` — no judgement — in two cases. For a query with fewer than two
    units, because co-occurrence needs two terms and a lone identifier is a
    different question. And for a row whose every matched unit is in half the
    index or more, where FTS5 prices each at its IDF floor and the score is a
    count of the query's terms rather than a weight of evidence: that is the
    regime of a store of a handful of records, all about one subject, where
    every combination is "chance" and the figure cannot tell an on-topic row
    from an incidental one. One extra query per distinct unit, restricted to
    the candidate rows, on top of the counts the scale already takes.
    """
    distinct = list(dict.fromkeys(units))
    ids = list(dict.fromkeys(int(r) for r in rowids))
    if not ids:
        return {}
    if len(distinct) < 2:
        return dict.fromkeys(ids, None)
    if not table.isidentifier():
        raise ValueError(f"not an FTS5 table name: {table!r}")
    n_docs = _fts_doc_count(db, table)
    if counts is None:
        counts = fts_unit_counts(db, distinct, table=table)
    figures: dict[int, float] = dict.fromkeys(ids, n_docs)
    if n_docs <= 0.0:
        return dict(figures)
    discriminating: set[int] = set()
    if hits is None:
        hits = keyword_unit_hits(db, distinct, ids, table=table)
    for unit in distinct:
        share = counts.get(unit, 0) / n_docs
        if share <= 0.0:
            continue
        for rowid in ids:
            if unit.lower() not in hits.get(rowid, frozenset()):
                continue
            figures[rowid] *= share
            # FTS5's IDF is positive below half the index (see _BM25_IDF_FLOOR).
            if share < 0.5:
                discriminating.add(rowid)
    return {
        rowid: (figure if rowid in discriminating else None)
        for rowid, figure in figures.items()
    }


def search_fts(query: str, category: str | None = None, top_k: int = 10,
               kind_exclude_list: Sequence[str] | None = None,
               chunk_ids: Sequence[str] | None = None) -> list[dict[str, Any]]:
    """Search using BM25 full-text search for exact keyword matching.

    Complements vector search by catching exact terms (model names, IDs,
    ADR numbers) that semantic embeddings often miss.

    Args:
        query: Natural language search query (FTS5 will tokenize it).
        category: Optional category filter.
        top_k: Maximum number of results.
        chunk_ids: When set, only these chunks are matched and ranked.

    Returns:
        List of dicts with keys: file_path, section_id, content,
        category, metadata, score. ``score`` is this chunk's BM25 as a fraction
        of what this query could score against a document holding every one of
        its terms once — 1.0 is that reference document, and a denser chunk (a
        repeated term, a short chunk) can exceed it, up to FTS5's ``k1 + 1``
        saturation ceiling of 2.2. See :func:`bm25_query_scale`.
    """
    # use try/finally so the connection is closed on all paths (same
    # hygiene fix as search()).
    db = get_db()
    try:
        cursor = db.cursor()

        # FTS5 match query — OR-joined content words / identifier phrases (the implicit-AND finding);
        # sanitize_fts_query handles quotes, hyphens, and boolean operators per token.
        units = fts_match_units(query)
        safe_query = " OR ".join(units) or '""'

        sql = """
            SELECT c.rowid AS fts_rowid, c.id, c.file_path, c.section_id, c.content,
                   c.category, c.metadata, c.content_hash, c.importance, c.last_recalled,
                   rank AS bm25_score
            FROM chunks_fts fts
            JOIN chunks c ON c.rowid = fts.rowid
            WHERE chunks_fts MATCH ?
        """
        params: list[Any] = [safe_query]

        if chunk_ids is not None:
            # On the joined row, not fts.rowid: FTS5 would rerun the MATCH once per id.
            sql += " AND c.id IN (SELECT value FROM json_each(?))"
            params.append(json.dumps(list(chunk_ids)))
        if category:
            sql += " AND c.category = ?"
            params.append(category)

        sql += " ORDER BY rank LIMIT ?"
        params.append(top_k)

        cursor.execute(sql, tuple(params))
        rows = cursor.fetchall()
        # Priced against the same index the rows came from, and only when
        # there are rows to price: the per-unit counts are the one cost this
        # normalization adds, and an empty result set has nothing to normalize.
        # The same counts give each row its chance figure (keyword_chance),
        # which the keyword arm's verdict reads beside the score.
        counts = fts_unit_counts(db, units) if rows else {}
        scale = bm25_query_scale(db, units, counts=counts) if rows else 0.0
        rowids = [row["fts_rowid"] for row in rows]
        # Which query units each row holds: the confidence verdict asks
        # whether a keyword match covers the prompt's subject. The same
        # per-unit queries give the chance figure, so they run once.
        hits = keyword_unit_hits(db, units, rowids) if rows else {}
        chance = keyword_chance(db, units, rowids, counts=counts, hits=hits) if rows else {}
    finally:
        db.close()

    results = []
    for row in rows:
        meta = json.loads(row["metadata"]) if row["metadata"] else {}
        if meta.get("status", "active") in config.search.exclude_status:
            continue
        # ADR-015 §2.3: hard-exclude telemetry/machine writes from default recall.
        if _excluded_by_kind(meta, kind_exclude_list):
            continue
        # BM25 rank is negative (more negative = better match).
        raw_score = abs(row["bm25_score"]) if row["bm25_score"] else 0
        # Against what this query could possibly score here, not against a
        # constant. Every row of one query is divided by the same positive
        # number, so ordering, the ratio each candidate carries against the
        # best one, and therefore both relative floors are untouched; what
        # changes is what the number means (see bm25_query_scale).
        normalized = raw_score / scale if scale > 0.0 else 0.0
        results.append({
            "id": row["id"],
            "file_path": row["file_path"],
            "section_id": row["section_id"],
            "content": row["content"],
            "category": row["category"],
            "metadata": meta,
            "content_hash": row["content_hash"],
            "importance": row["importance"],
            "last_recalled": row["last_recalled"],
            "score": normalized,
            "keyword_chance": chance.get(row["fts_rowid"]),
            "keyword_units": sorted(hits.get(row["fts_rowid"], frozenset())),
        })

    return results

def check_freshness(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Annotate search results with freshness status.

    Reads the source file for each result, parses it into sections (matching
    the indexer's per-section hashing), and compares the section's current hash
    to the stored content_hash for that chunk.

    The stored content_hash is computed over a single section's content (see
    ``palinode/indexer/reconcile.py``), so comparing a whole-file body hash
    against it always mismatched for multi-section files.  The fix is to
    locate the matching section by section_id, hash only that section, and
    compare.

    **Only ``chunks.content_hash`` is a valid comparand.** There used to be a
    fallback to the frontmatter ``content_hash:`` field when the column was
    NULL, and the two are different hash domains: the column hashes one
    section's body, while the frontmatter field is a SHA-256 of the whole
    request body as submitted. Comparing them can never match, so every row
    with a NULL column — anything predating the column's introduction —
    reported ``stale`` unconditionally. That is the exact bug this function's
    own docstring claims to have fixed, reintroduced through the fallback.

    A missing hash is genuinely unknowable, so it now reports ``unknown``.
    Saying "I cannot tell" is the honest answer and does not send a caller
    chasing a staleness that isn't there. (The frontmatter field stays on
    disk as provenance; this was its only reader.)

    ``freshness`` answers exactly one question — does the index agree with the
    source file? — and it is the only question a hash can answer. A chunk whose
    section still contains a superseded fact's tombstone is ``valid``: the index
    faithfully reflects the file. The comparand is the **raw** section: the
    indexer stores the current-text projection as ``chunks.content`` (see
    :mod:`palinode.core.projection`) but keeps ``content_hash`` over the raw
    bytes, in a separate column from ``projected_hash``, so this check never
    compares a projected text against a source. Two further, independent questions are
    answered alongside it, each in its own additive key, so that a matching hash
    can never be read as the assertion being current:

    ``span_integrity``
        Whether the spans the record cites (``sources:`` quote anchors) are
        still present verbatim in the files they cite, via the same verifier
        ``palinode_blame`` uses. ``unanchored`` when the record cites nothing;
        otherwise ``ok`` or the worst :class:`QuoteStatus` among its anchors
        (``anchor_tampered`` / ``source_drifted`` / ``source_missing``).
    ``currency``
        Whether the assertion is still in force, from the lifecycle classifier
        on the file's **live** frontmatter (``chunks.metadata`` can lag a
        frontmatter-only edit) plus the chunk text: ``retired`` when the record
        is retired or the chunk carries a retired fact tombstone, ``contested``
        when it is in an open ``contradicts`` conflict, else the declared state,
        ``current`` or ``unmarked``. ``currency_reason`` says which signal
        decided (``status:archived``, ``superseded_by: …``, ``retired fact
        text``, ``contradicts: …``, ``unmarked``, …).

    Returns results with added keys:
    ``freshness``: ``valid`` | ``stale`` | ``unknown`` (unchanged contract);
    ``span_integrity``; ``currency``: ``current`` | ``retired`` | ``contested``
    | ``unmarked``; ``currency_reason``.
    """
    # Cache the parsed file per path to avoid re-reading the same file once
    # per result when multiple chunks come from the same file. ``None`` marks
    # a file that could not be read or parsed.
    _parsed_cache: dict[str, tuple[dict[str, Any], list[dict[str, str]]] | None] = {}

    def _parsed(full_path: str) -> tuple[dict[str, Any], list[dict[str, str]]] | None:
        if full_path not in _parsed_cache:
            try:
                with open(full_path, "r", encoding="utf-8") as f:
                    raw = f.read()
                meta, sections = _parser.parse_markdown(raw)
                _parsed_cache[full_path] = (meta if isinstance(meta, dict) else {}, sections)
            except Exception:
                _parsed_cache[full_path] = None
        return _parsed_cache[full_path]

    for result in results:
        file_path = result.get("file_path", "")
        stored_hash = result.get("content_hash")
        full_path = os.path.join(config.palinode_dir, file_path) if not os.path.isabs(file_path) else file_path
        exists = os.path.exists(full_path)
        parsed = _parsed(full_path) if exists else None

        # (a) index/source agreement — the hash comparison, unchanged.
        if not stored_hash:
            result["freshness"] = "unknown"
        elif not exists:
            result["freshness"] = "stale"
        elif parsed is None:
            result["freshness"] = "unknown"
        else:
            section_id = result.get("section_id", "root")
            # Find the section whose section_id matches this chunk.
            matching = next((s for s in parsed[1] if s["section_id"] == section_id), None)
            if matching is None:
                # Section no longer exists in the file — content was removed.
                result["freshness"] = "stale"
            else:
                # Hash the section content exactly as the indexer does (fix).
                full_hash = hashlib.sha256(matching["content"].encode()).hexdigest()
                # Support both full (64-char) and legacy truncated (16-char) hashes.
                current_hash = full_hash if len(stored_hash) > 16 else full_hash[:16]
                result["freshness"] = "valid" if current_hash == stored_hash else "stale"

        # (b) source-span integrity and (c) assertion currency, from the live
        # file. Without one there is nothing to classify: the least-claiming
        # value, with the reason, rather than a guess from indexed metadata.
        if parsed is None:
            result["span_integrity"] = "unanchored"
            result["currency"] = "unmarked"
            result["currency_reason"] = "source missing" if not exists else "source unreadable"
            continue
        meta = parsed[0]
        result["span_integrity"] = _span_integrity(meta)
        result["currency"], result["currency_reason"] = currency_of(
            meta, file_path, result.get("content") or ""
        )

    return results


# Worst-first: a non-``ok`` anchor always wins, and among failures the one
# that says the anchor itself is unusable outranks the ones about its source.
_SPAN_STATUS_ORDER: tuple[QuoteStatus, ...] = (
    QuoteStatus.ANCHOR_TAMPERED,
    QuoteStatus.SOURCE_DRIFTED,
    QuoteStatus.SOURCE_MISSING,
    QuoteStatus.OK,
)


def _span_integrity(meta: dict[str, Any]) -> str:
    """Summarise a record's ``sources:`` anchors into one ``span_integrity`` value."""
    if not isinstance(meta.get("sources"), list):
        return "unanchored"
    try:
        checks = verify_source_anchors(meta.get("sources"), config.memory_dir)
    except Exception:
        return "unanchored"
    if not checks:
        return "unanchored"
    statuses = {c.status for c in checks}
    return next(s.value for s in _SPAN_STATUS_ORDER if s in statuses)


def currency_of(
    meta: dict[str, Any], file_path: str, content: str, *, now: datetime | None = None
) -> tuple[str, str]:
    """``(currency, reason)`` for one chunk from its file's live frontmatter and its text.

    ``now`` is the clock for ``expires_at``; ``None`` reads the wall clock.
    """
    elig = eligibility(meta, path=file_path, now=now)
    if elig.retired:
        return "retired", retired_reason(elig)
    if contains_retired_fact_text(content):
        return "retired", "retired fact text"
    if elig.contradicts:
        return "contested", "contradicts: " + ", ".join(elig.contradicts)
    return elig.state, elig.reason


def list_recent(
    types: list[str] | None = None,
    category: str | None = None,
    date_after: str | None = None,
    date_before: str | None = None,
    limit: int = 10,
    kind_exclude_list: Sequence[str] | None = None,
    chunk_ids: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    """Return the most recently created/updated chunks (no semantic ranking).

    Backs the empty-query path on /search. Orders by created_at desc.
    Push category and type filters into SQL via ``json_extract`` so the
    "first 100 chunks happen to all be untyped" failure mode doesn't bite
    us on databases where typed memories are a minority of the corpus.

    Args:
        types: Filter by frontmatter `type` field (Decision, Insight, etc.).
            None or empty list = no filter.
        category: Filter by directory category (people, projects, etc.).
        date_after/date_before: ISO-8601 inclusive bounds against
            `metadata.last_updated` (falls back to `chunks.created_at`).
            Compared as instants (see ``ranker.parse_iso_utc``): offsets are
            honoured, a value without one is UTC, and a bare-date
            ``date_before`` covers that whole day.
        limit: Maximum results to return.
        chunk_ids: When set, only these chunks are listed.

    Returns:
        Result dicts with the same shape as `search()`, except `score` is
        always 1.0 (no semantic ranking applied) and `raw_score` is unset.
    """
    sql = "SELECT * FROM chunks"
    clauses: list[str] = []
    params: list[Any] = []
    if category:
        clauses.append("category = ?")
        params.append(category)
    if types:
        # SQLite parameter binding doesn't expand IN-lists, so build placeholders
        # of the right count. json_extract pulls the `type` from the JSON blob.
        placeholders = ", ".join("?" for _ in types)
        clauses.append(f"json_extract(metadata, '$.type') IN ({placeholders})")
        params.extend(types)
    if chunk_ids is not None:
        clauses.append("id IN (SELECT value FROM json_each(?))")
        params.append(json.dumps(list(chunk_ids)))
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    # Over-fetch lightly so the per-row status/date filter has room. The cap
    # is per-row work, not per-row I/O, so a generous ceiling is cheap.
    sql += " ORDER BY created_at DESC LIMIT ?"
    params.append(max(limit * 5, 50))

    db = get_db()
    cursor = db.cursor()
    cursor.execute(sql, tuple(params))
    rows = cursor.fetchall()

    results: list[dict[str, Any]] = []
    for row in rows:
        meta = json.loads(row["metadata"]) if row["metadata"] else {}
        if meta.get("status", "active") in config.search.exclude_status:
            continue
        # ADR-015 §2.3: hard-exclude telemetry/machine writes from default recall.
        if _excluded_by_kind(meta, kind_exclude_list):
            continue
        if (date_after or date_before) and not in_date_window(
            meta.get("last_updated", row["created_at"]), date_after, date_before
        ):
            continue
        list_entry: dict[str, Any] = {
            "file_path": row["file_path"],
            "section_id": row["section_id"],
            "content": row["content"],
            "category": row["category"],
            "metadata": meta,
            "content_hash": row["content_hash"] if "content_hash" in row.keys() else None,
            "score": 1.0,
        }
        # surface confidence as top-level key when present in frontmatter.
        if "confidence" in meta:
            list_entry["confidence"] = meta["confidence"]
        results.append(list_entry)
        if len(results) >= limit:
            break

    db.close()
    return results


def list_chunks_matching(conditions: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """The chunks whose indexed frontmatter satisfies every ``where`` condition.

    Each is its ``id``, ``file_path`` and parsed ``metadata``.

    Uses :func:`palinode.core.where.matches_where`, the rule list applies to files.
    """
    db = get_db()
    try:
        rows = db.execute("SELECT id, file_path, metadata FROM chunks").fetchall()
    finally:
        db.close()
    matches = []
    for row in rows:
        metadata = json.loads(row["metadata"]) if row["metadata"] else {}
        if matches_where(metadata, conditions):
            matches.append({"id": row["id"], "file_path": row["file_path"], "metadata": metadata})
    return matches


def list_chunks_with_key(key: str) -> list[dict[str, Any]]:
    """The chunks whose indexed frontmatter has ``key`` at all, whatever its value.

    Each is its ``id``, ``file_path``, ``content`` and parsed ``metadata``: the
    row shape the visibility gate judges. The same metadata
    :func:`list_chunks_matching` reads, so "no chunk has the key" is exactly why
    a ``where`` entry on it can never match.
    """
    db = get_db()
    try:
        # Only a prefilter: the serialised metadata holds the key as a quoted
        # string, and the parse below decides. LIKE's wildcards and case-folding
        # can only widen it.
        rows = db.execute(
            "SELECT id, file_path, content, metadata FROM chunks WHERE metadata LIKE ?",
            (f'%"{key}"%',),
        ).fetchall()
    finally:
        db.close()
    found = []
    for row in rows:
        metadata = json.loads(row["metadata"]) if row["metadata"] else {}
        if isinstance(metadata, dict) and key in metadata:
            found.append({
                "id": row["id"], "file_path": row["file_path"],
                "content": row["content"], "metadata": metadata,
            })
    return found


def recent_save_embeddings(
    window_minutes: int,
    now: datetime | None = None,
    fetch_limit: int = 200,
    with_paths: bool = False,
) -> list[tuple[str, list[float]]] | list[tuple[str, str, list[float]]]:
    """Return embeddings of chunks indexed within the last ``window_minutes``.

    Backs the session-end semantic-dedup check.  Joins ``chunks_vec``
    against ``chunks`` so we can pull the embedding alongside a useful slug
    (the ``id`` column doubles as a human-readable identifier the API uses
    when reporting which prior save matched).

    "Recent" is determined by file mtime, not by ``chunks.created_at``: the
    latter is sourced from frontmatter that's known to be inconsistent across
    write paths (some surfaces write local time with a ``Z`` suffix; the
    watcher reads ``created`` rather than ``created_at`` and so commonly
    leaves it empty).  File mtime is a reliable wall-clock signal for "this
    file was just written," which is what dedup actually needs.

    To bound the I/O, we order by ``rowid DESC`` (newer chunks have higher
    rowids) and inspect at most ``fetch_limit`` rows.  In a typical
    palinode deployment this comfortably covers a 60-minute window.

    Files under ``daily/`` are excluded — they're append-only logs that
    always overlap recent saves by construction; treating them as dedup
    candidates would suppress every session-end after the first.

    Args:
        window_minutes: Lookback window.  Negative or zero values yield an
            empty list (callers can disable dedup by passing 0).
        now: Override for the current time, primarily for tests.  Defaults
            to wall-clock UTC.
        fetch_limit: Max number of rows to inspect (rowid-ordered).
        with_paths: Return ``(slug, file_path, embedding)`` triples, so a
            caller can read each candidate's live frontmatter (session-end
            dedup scopes candidates to the entry's project).

    Returns:
        List of ``(slug, embedding)`` tuples (triples with ``with_paths``)
        for chunks whose source file mtime is within the window.  Order is most-recent-first.  Empty
        list on any DB error or when the window is non-positive.
    """
    if window_minutes <= 0:
        return []

    cutoff_ts = ((now or _utc_now()) - timedelta(minutes=window_minutes)).timestamp()

    try:
        db = get_db()
        cursor = db.cursor()
        cursor.execute(
            """
            SELECT c.id, c.file_path, v.embedding
            FROM chunks c
            JOIN chunks_vec v ON v.id = c.id
            ORDER BY c.rowid DESC
            LIMIT ?
            """,
            (fetch_limit,),
        )
        rows = cursor.fetchall()
        db.close()
    except sqlite3.Error as _rse_exc:
        # Dedup silently disabled when the DB is unavailable. Log so operators
        # can correlate missing dedup signals with DB health events.
        _store_logger.warning(
            "palinode.store: recent_save_embeddings DB open failed — "
            "dedup disabled for this call (db_path=%r): %s",
            config.db_path,
            _rse_exc,
        )
        return []

    out: list[tuple[str, list[float]]] = []
    for row in rows:
        file_path = row["file_path"]
        if _is_daily_file(file_path):
            continue
        try:
            mtime = os.path.getmtime(file_path)
        except OSError:
            # File gone (deleted, renamed) — skip; can't confirm freshness
            continue
        if mtime < cutoff_ts:
            continue
        raw = row["embedding"]
        try:
            if isinstance(raw, (bytes, bytearray)):
                # sqlite-vec stores embeddings as packed little-endian float32
                count = len(raw) // 4
                vec = list(struct.unpack(f"{count}f", raw))
            elif isinstance(raw, str):
                vec = json.loads(raw)
            else:
                vec = list(raw)
        except (ValueError, struct.error, TypeError):
            continue
        if vec:
            out.append((row["id"], file_path, vec) if with_paths else (row["id"], vec))
    return out


# SQL fragment for the exponential-approach importance nudge (ADR-007 §3.3).
# `importance ← importance + (cap − importance) · α`, equivalently
# `importance ← importance·(1−α) + cap·α`. Smooth, self-limiting, cannot
# overshoot the cap. NULL importance is treated as `base` (0.5) before nudging.
# All numeric inputs (base, alpha, cap) are bound as parameters (?), never
# interpolated. The `(1-?)` / `?*?` arithmetic is evaluated by SQLite.
_IMPORTANCE_NUDGE_SQL = (
    "importance = COALESCE(importance, ?) "          # base for NULL
    "+ (? - COALESCE(importance, ?)) * ?"            # + (cap - imp) * alpha
)


def _explicit_nudge_keys(
    chunk_ids: Sequence[str],
    session_id: str | None,
    db: sqlite3.Connection,
    stamp: str,
) -> list[str]:
    """Return the subset of *chunk_ids* whose importance should be nudged now.

    ADR-007 §3.2 session-deduplication: a chunk is nudged at most once per
    ``(chunk, session_id)``. We record the claim in ``recall_nudges`` with
    ``INSERT OR IGNORE`` and treat the *newly inserted* rows as the nudge set —
    rows that already existed (this session already reinforced the chunk) are
    skipped.

    When ``session_id`` is None (harness gave us no session id) we cannot
    deduplicate, so we nudge every chunk: the session gate degrades to the
    pre-ADR-007 behavior rather than silently dropping reinforcement.
    """
    if session_id is None:
        return list(chunk_ids)
    nudged: list[str] = []
    for cid in chunk_ids:
        cur = db.execute(
            "INSERT OR IGNORE INTO recall_nudges (chunk_id, session_id, nudged_at) "
            "VALUES (?, ?, ?)",
            (cid, session_id, stamp),
        )
        if cur.rowcount:  # 1 → newly inserted → first demand this session
            nudged.append(cid)
    return nudged


def _record_recall_by(
    column: str,
    keys: Sequence[str],
    now: str | None,
    fn_name: str,
    *,
    mode: str = "explicit",
    session_id: str | None = None,
) -> int:
    """Batched, resilient access-metadata write keyed by *column* (ADR-007).

    Always increments ``recall_count`` and stamps ``last_recalled`` (tz-aware
    UTC ISO-8601) for every chunk whose *column* is in *keys* — raw frequency
    and recency are mode-agnostic.

    The ``importance`` nudge (ADR-007 §3.2/§3.3) is gated:
      - only when ``mode == "explicit"`` (passive/ambient/session-start demand
        is *offered*, not *sought*, and must not inflate durability);
      - at most once per ``(chunk, session_id)`` (session-deduplicated);
      - by exponential approach toward ``importance_cap`` at rate
        ``importance_alpha``.

    Resilient by contract: the retrieval path is latency-sensitive, so a write
    failure must never propagate. Failures are logged and swallowed.

    ``column`` is a fixed internal literal ("id" or "file_path"), never caller
    input; *keys* are always bound as parameters.

    Returns:
        Number of chunk rows whose recall_count was updated (0 on no-op or
        swallowed failure). The importance-nudge subset may be smaller.
    """
    vals = [k for k in keys if k]
    if not vals:
        return 0
    stamp = now or _utc_now().isoformat()
    placeholders = ",".join("?" for _ in vals)
    db = None
    try:
        db = get_db()
        # Step 1: raw frequency + recency on every hit, mode-agnostic.
        # B608 rationale — `column` is a fixed internal literal ("id"/"file_path")
        # and `placeholders` is "?,?,..."; every value is bound below.
        cur = db.execute(
            f"UPDATE chunks SET last_recalled = ?, recall_count = recall_count + 1 "  # nosec B608
            f"WHERE {column} IN ({placeholders})",
            (stamp, *vals),
        )
        rowcount = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0

        # Step 2: importance nudge — explicit-only, session-deduplicated (§3.2).
        if mode == "explicit":
            cfg = config.decay
            if column == "id":
                nudge_ids = vals
            else:
                # file_path keys → resolve to chunk ids so dedup is per-chunk.
                rows = db.execute(
                    f"SELECT id FROM chunks WHERE {column} IN ({placeholders})",  # nosec B608
                    tuple(vals),
                ).fetchall()
                nudge_ids = [r["id"] for r in rows]
            to_nudge = _explicit_nudge_keys(nudge_ids, session_id, db, stamp)
            if to_nudge:
                nudge_ph = ",".join("?" for _ in to_nudge)
                db.execute(
                    f"UPDATE chunks SET {_IMPORTANCE_NUDGE_SQL} WHERE id IN ({nudge_ph})",  # nosec B608
                    (cfg.importance_base, cfg.importance_cap, cfg.importance_base,
                     cfg.importance_alpha, *to_nudge),
                )

        db.commit()
        return rowcount
    except Exception:  # never block retrieval on a stats write
        _store_logger.warning("%s: failed to persist access metadata", fn_name, exc_info=True)
        return 0
    finally:
        if db is not None:
            db.close()


def record_recall(
    chunk_ids: Sequence[str],
    now: str | None = None,
    *,
    mode: str = "explicit",
    session_id: str | None = None,
) -> int:
    """Persist access metadata for the given chunk ids (ADR-006/007, ADR-007).

    Used by the search path, where hits are individual chunks. Falsy ids are
    skipped. ``recall_count``/``last_recalled`` update on every hit; the
    ``importance`` nudge is gated on ``mode == "explicit"`` and deduplicated per
    ``(chunk, session_id)`` (§3.2). See :func:`_record_recall_by`.

    Returns:
        Number of chunk rows updated (0 on no-op or swallowed failure).
    """
    return _record_recall_by(
        "id", chunk_ids, now, "record_recall", mode=mode, session_id=session_id
    )


def record_recall_for_paths(
    file_paths: Sequence[str],
    now: str | None = None,
    *,
    mode: str = "explicit",
    session_id: str | None = None,
) -> int:
    """Persist access metadata for every chunk of the given file paths (ADR-007).

    Used by the read path (``/read`` / ``palinode_read``), which retrieves whole
    files, so recall is recorded against all chunks belonging to each path.
    Importance nudging follows the same explicit-only, session-deduplicated gate
    as :func:`record_recall`, deduplicated per *chunk* of the file.

    Returns:
        Number of chunk rows updated (0 on no-op or swallowed failure).
    """
    return _record_recall_by(
        "file_path", file_paths, now, "record_recall_for_paths",
        mode=mode, session_id=session_id,
    )


def set_status_for_path(file_path: str, status: str) -> int:
    """Set the stored chunk ``metadata.status`` for every chunk of a file.

    The TTL auto-archive sweep (ADR-015 §2.3) flips an expired memory's
    frontmatter to ``status: archived``. That is a frontmatter-only change, so
    it does not move the body content-hash ``index_file`` keys its fast path on —
    a re-index would leave the indexed chunk metadata (which
    ``config.search.exclude_status`` reads) stale, and recall would not be
    suppressed. This updates the stored metadata directly, no body re-embed.

    ``meta_hash`` moves with the metadata. Leaving it at the pre-push value
    stored *archived* metadata under the *active* frontmatter's hash, so any
    later frontmatter change that returned the file to that hash — a
    ``rollback`` of the archive commit, or an operator hand-reverting the same
    lines — planned as a no-op in reconcile and search stayed stale while the
    file said current. Hashing what is stored keeps the planner's
    one question ("does the index hold this file's frontmatter?") honest.

    ``file_path`` must be the absolute path stored in ``chunks.file_path``.

    Returns the number of chunk rows updated (rows already at ``status`` are
    left untouched).
    """
    db = get_db()
    try:
        rows = db.execute(
            "SELECT id, metadata FROM chunks WHERE file_path = ?", (file_path,)
        ).fetchall()
        updated = 0
        for row in rows:
            meta = json.loads(row["metadata"]) if row["metadata"] else {}
            if meta.get("status") == status:
                continue
            meta["status"] = status
            db.execute(
                "UPDATE chunks SET metadata = ?, meta_hash = ? WHERE id = ?",
                (json.dumps(meta, default=str), meta_hash(meta), row["id"]),
            )
            updated += 1
        if updated:
            db.commit()
        return updated
    finally:
        db.close()


def set_entities_for_path(file_path: str, entities: list[str]) -> int:
    """Replace the indexed entity refs for one file (the consolidation status-file rot work
repair path).

    Sibling of :func:`set_status_for_path`, for the same reason and with the
    same shape. Correcting a memory's ``entities:`` frontmatter is a
    frontmatter-only change, so it does not move the body content-hash that
    ``index_file`` keys its fast path on — a re-index reports the file
    unchanged and the indexed refs stay stale.

    Two things go stale, and both are handled here:

    * ``chunks.metadata['entities']`` — the cached copy of the frontmatter.
    * the ``entities`` table — an insert-only writer would leave a *changed*
      ref's old row behind. Deleting this file's rows first is what makes a
      correction a correction rather than an addition.

    Both run in one transaction, so a crash cannot leave a file with its old
    refs deleted and no new ones written.

    ``file_path`` must be the absolute path stored in ``chunks.file_path``.

    Returns the number of chunk rows whose metadata changed.
    """
    now = _utc_now().isoformat().replace("+00:00", "Z")
    db = get_db()
    try:
        rows = db.execute(
            "SELECT id, metadata FROM chunks WHERE file_path = ?", (file_path,)
        ).fetchall()
        updated = 0
        category = ""
        for row in rows:
            meta = json.loads(row["metadata"]) if row["metadata"] else {}
            category = category or meta.get("category", "")
            if meta.get("entities") == entities:
                continue
            meta["entities"] = entities
            # meta_hash moves with the metadata, as in set_status_for_path.
            db.execute(
                "UPDATE chunks SET metadata = ?, meta_hash = ? WHERE id = ?",
                (json.dumps(meta, default=str), meta_hash(meta), row["id"]),
            )
            updated += 1

        # Replace, don't accumulate. Without the delete, a corrected ref adds a
        # row and the stale one survives forever (the entity graph is otherwise
        # append-only).
        db.execute("DELETE FROM entities WHERE file_path = ?", (file_path,))
        for entity_ref in entities:
            db.execute(
                """
                INSERT OR REPLACE INTO entities (entity_ref, file_path, category, last_seen)
                VALUES (?, ?, ?, ?)
                """,
                (entity_ref, file_path, category, now),
            )
        db.commit()
        return updated
    finally:
        db.close()


def _mark_vectorless(fts_results: list[dict[str, Any]]) -> None:
    """Annotate BM25 candidates in place with ``has_vector``.

    A chunk written FTS-only — the per-input embed-rejection path, or a deferred
    embed — has no ``chunks_vec`` row, so the vector arm can never carry it
    and normalized BM25 is the only score it will ever have. Under the shared
    per-arm floor that made it unreachable at the default threshold while
    the recovery text promised it "stays keyword-searchable" (the score was
    then ``raw / 25.0``, rarely above 0.35 even for an exact identifier hit;
    it is priced per query now, but the exemption is about the arm, not the
    number).
    :func:`palinode.core.ranker.rank_hybrid` exempts ``has_vector is False``
    candidates from the floor; everything with a vector keeps today's floor
    (the BM25-arm measurement that deferred renormalising it holds for
    those). Point lookups against vec0 — the same presence check
    ``reconcile._vec_present`` uses to plan REEMBED, so the exemption retires
    on its own once the vector is backfilled.

    On a lookup failure the candidate is left as ``has_vector=True``, i.e.
    thresholded exactly as before this fix, and the failure is logged.
    """
    db = get_db()
    try:
        for r in fts_results:
            try:
                row = db.execute(
                    "SELECT 1 FROM chunks_vec WHERE id = ?", (r.get("id"),)
                ).fetchone()
            except Exception as exc:
                _store_logger.warning(
                    "vector presence check failed; thresholding as vectored "
                    "op=search chunk_id=%s error=%r", r.get("id"), str(exc),
                )
                r["has_vector"] = True
                continue
            r["has_vector"] = row is not None
    finally:
        db.close()


def search_hybrid(
    query_text: str,
    query_embedding: list[float] | None,
    category: str | None = None,
    top_k: int = 10,
    threshold: float = 0.4,
    hybrid_weight: float = 0.5,
    date_after: str | None = None,
    date_before: str | None = None,
    context_entities: list[str] | None = None,
    include_daily: bool = False,
    kind_exclude_list: Sequence[str] | None = None,
    mode: str = "explicit",
    session_id: str | None = None,
    record_access: bool = True,
    use_fts: bool = True,
    fts_threshold: float | None = None,
    vector_relative_floor: float | None = None,
    visible: Callable[[dict[str, Any]], bool] | None = None,
    chunk_ids: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    """Hybrid search combining semantic vectors and BM25 keyword matching.

    Uses Reciprocal Rank Fusion (RRF) to merge results from both search
    methods. This catches both semantic meaning AND exact terms.

    Args:
        query_text: The raw query string (for BM25).
        query_embedding: The embedded query vector (for cosine similarity).
        category: Optional category filter applied to both searches.
        top_k: Maximum results to return.
        threshold: The VECTOR arm's ABSOLUTE relevance floor — real cosine
            similarity — applied BEFORE RRF fusion (see
            :func:`palinode.core.ranker.rank_hybrid`).
        vector_relative_floor: That arm's RELATIVE floor — a candidate is kept
            only when its cosine is at least this fraction of the best cosine
            in the same candidate set (``config.search.vector_relative_floor``
            when ``None``; measured default 0.85; ``0.0`` = no relative
            floor). The absolute floor decides whether a candidate is
            plausible at all; this one decides whether it is plausible beside
            the match the query found, which is what stops ``top_k * 2`` weak
            neighbours filling the slate. Measured against the best candidate,
            so the top match always survives — it bounds a slate and never
            empties one.
        visible: The caller's visibility check for one candidate row. When
            given, both arms' relative floors are measured against the best
            candidate it admits, so a record the caller may not see cannot
            push out one it may. Rows it refuses are still returned, for the
            caller's own gate to withhold and count.
        fts_threshold: The FTS arm's own floor, as a fraction of the best
            keyword match in this result set (``config.search.fts_threshold``
            when ``None``; measured default 0.4; ``0.0`` = no FTS floor —
            ``config.search.lexical_fts_threshold``, measured default 0.35,
            when the keyword arm is the only arm). Until
            this existed the cosine floor was applied to normalized BM25 too,
            and at 0.4/0.5 it discarded most correct keyword hits — every
            single-identifier hit among them — before fusion.
            FTS candidates with no ``chunks_vec`` row (written FTS-only) are
            exempt: the keyword arm is the only arm they have.
            NOT a cutoff on the fused score: a production measurement found
            the post-RRF score to be a function of rank, not relevance, so
            thresholding it there selects a near-invariant rank cutoff
            regardless of `top_k` — measured as hybrid search silently
            plateauing well below the requested limit.
        hybrid_weight: Balance between vector and BM25.
            0.0 = vector only, 1.0 = BM25 only, 0.5 = equal weight. Ignored
            (forced to 0.0) when ``use_fts`` is False.
        record_access: When True (default), ADR-006/007 recall metadata is
            written back for the merged hit set. The visibility-widening
            re-fetch passes False so a row already counted by the initial
            pass is not incremented a second time.
        query_embedding: None selects lexical retrieval without vector access.
            Uses the same rank/qualifier pipeline; FTS errors propagate.
        use_fts: When False, skip the BM25 arm entirely (no ``search_fts``
            call) and rank the vector candidates alone through
            :func:`palinode.core.ranker.rank_hybrid` with an empty FTS list.
            This is the vector-only ("hybrid=false") search path — routing it
            through the same ranker means it gets the decay re-rank, priority
            nudge, ambient-context boost, daily-file penalty (applied exactly
            once) and per-file dedup that ``hybrid=true`` gets, instead of the
            second, undocumented ranking policy ``store.search`` used to be.
            ``hybrid_weight`` is forced to 0.0 in this mode so a
            caller-supplied weight of 1.0 ("BM25 only") cannot zero out the
            only arm actually present.
        chunk_ids: When set, both arms rank only these chunks
            (:func:`list_chunks_matching`).

    Returns:
        Merged and re-ranked list of result dicts, sorted by combined score.
    """
    # Get vector candidates. record_access=False: search_hybrid records recall
    # on its final merged hit set, not on these candidates. threshold=0.0 here
    # is deliberate: this is a wide-net candidate fetch — rank_hybrid applies
    # the caller's real vector `threshold` itself before fusion (see its
    # docstring).
    vec_results = (search(query_embedding, category=category, top_k=top_k * 2, threshold=0.0,
                          record_access=False, kind_exclude_list=kind_exclude_list,
                          chunk_ids=chunk_ids)
                   if query_embedding is not None else [])

    fts_results: list[dict[str, Any]] = []
    effective_hybrid_weight = hybrid_weight
    if query_embedding is None:
        # Explicit lexical retrieval has no second arm to hide a broken FTS
        # backend. Let database/programming errors reach the typed API failure.
        fts_results = search_fts(query_text, category=category, top_k=top_k * 2,
                                 kind_exclude_list=kind_exclude_list, chunk_ids=chunk_ids)
        effective_hybrid_weight = 1.0
        # Single-arm slate: its own floor (``search.lexical_fts_threshold``),
        # looser than the two-arm ``fts_threshold`` because nothing else can
        # admit a candidate here. It used to be hard-set to 0.0, i.e. no floor
        # at all, which is what filled ``top_k`` unconditionally on this path.
        # An explicit caller value still wins.
        if fts_threshold is None:
            fts_threshold = config.search.lexical_fts_threshold
    elif use_fts:
        try:
            fts_results = search_fts(query_text, category=category, top_k=top_k * 2,
                                     kind_exclude_list=kind_exclude_list, chunk_ids=chunk_ids)
        except Exception as first_exc:
            # FTS5 corrupted — rebuild and retry once
            import logging
            logging.getLogger("palinode.store").warning(
                "FTS5 query failed (%s), rebuilding index and retrying...", first_exc)
            rebuild_fts()
            try:
                fts_results = search_fts(query_text, category=category, top_k=top_k * 2,
                                         kind_exclude_list=kind_exclude_list,
                                         chunk_ids=chunk_ids)
            except Exception as exc:
                # Give up on BM25 — but never silently: an invisible
                # degradation to vector-only is how a sanitizer gap went
                # unnoticed while every question-shaped query lost this arm.
                logging.getLogger("palinode.store").warning(
                    "BM25 arm dropped, returning vector-only results: %s", exc)
                fts_results = []
        if fts_results:
            _mark_vectorless(fts_results)
    else:
        # No BM25 arm at all — force vec_weight = 1.0 (see docstring).
        effective_hybrid_weight = 0.0

    # Ambient context boost (ADR-008) resolves the caller's project-context files
    # from the entity index here — the only DB touch in the scoring path; the pure
    # ranker applies the boost given the resolved set.
    context_files: set[str] | None = None
    if context_entities and config.context.enabled and config.context.boost != 1.0:
        context_files = set()
        for entity in context_entities:
            for row in get_entity_files(entity):
                context_files.add(row["file_path"])

    # Fuse + re-rank (arm floors → RRF → decay → priority → context → daily →
    # dedup → top_k → date) in the pure ranker. priority_weight is read from
    # this module so patch.object(store, "_PRIORITY_RANK_WEIGHT", ...) still
    # tunes ordering.
    merged = rank_hybrid(
        vec_results,
        fts_results,
        top_k=top_k,
        threshold=threshold,
        fts_threshold=fts_threshold,
        vector_relative_floor=vector_relative_floor,
        visible=visible,
        hybrid_weight=effective_hybrid_weight,
        priority_weight=_PRIORITY_RANK_WEIGHT,
        context_files=context_files,
        include_daily=include_daily,
        date_after=date_after,
        date_before=date_before,
    )

    if merged:
        merged = check_freshness(merged)

    # Record retrieval access metadata (ADR-006/007): batched, resilient.
    if merged and record_access:
        record_recall([r.get("id") for r in merged[:top_k]], mode=mode, session_id=session_id)

    return merged


# Human-priority ranking nudge weight (tuned in). A priority-5 memory
# gets at most +0.05 (priority-1 at most -0.05) added to its normalized score, so
# a clear relevance gap always outranks priority while similar-relevance hits are
# ordered by it. Confirmed at 0.025 against the ranking properties pinned in
# tests/test_priority_ranking_486.py (which is the tuning rationale — a larger
# weight lets a max-priority weak match overtake a stronger normal-priority one).
_PRIORITY_RANK_WEIGHT = 0.025


def get_entity_files(entity_ref: str) -> list[dict[str, Any]]:
    """Get all files that reference a specific entity.

    Widened by the human-curated alias map (`core.aliases`) so a subject written
    several ways answers as one. With no mapping this is exact match, unchanged.
    The files on disk keep their own refs — only the lookup widens.
    """
    refs = aliases.resolve(entity_ref)
    if not refs:
        return []
    db = get_db()
    cursor = db.cursor()
    placeholders, params = _parameterize_in_clause(refs)
    # B608: placeholders is "?,?,..." from _parameterize_in_clause; values bound.
    cursor.execute(f"SELECT file_path, category, last_seen FROM entities WHERE entity_ref IN ({placeholders}) ORDER BY last_seen DESC", params)  # nosec B608
    seen: set[str] = set()
    results = []
    for row in cursor.fetchall():
        # A file carrying two spellings of the same subject would otherwise appear
        # twice once the group is unioned.
        if row[0] in seen:
            continue
        seen.add(row[0])
        results.append({"file_path": row[0], "category": row[1], "last_seen": row[2]})
    db.close()
    return results

def get_entity_graph(entity_ref: str) -> dict[str, list[str]]:
    """Get the entity graph — which entities appear together."""
    db = get_db()
    cursor = db.cursor()
    refs = aliases.resolve(entity_ref)
    if not refs:
        db.close()
        return {entity_ref: []}
    placeholders, params = _parameterize_in_clause(refs)
    # B608: placeholders is "?,?,..." from _parameterize_in_clause; values bound.
    cursor.execute(f"""
        SELECT DISTINCT e2.entity_ref
        FROM entities e1
        JOIN entities e2 ON e1.file_path = e2.file_path
        WHERE e1.entity_ref IN ({placeholders})
          AND e2.entity_ref NOT IN ({placeholders})
    """, (*params, *params))  # nosec B608

    # Other spellings of the SUBJECT ITSELF are excluded above — they are the same
    # node now, not neighbours of it.
    co_occurring = [row[0] for row in cursor.fetchall()]
    db.close()
    return {entity_ref: co_occurring}


def detect_entities_in_text(text: str) -> list[str]:
    """Detect known entity refs mentioned in text.
    
    Scans for entity names from the entities index.
    Returns list of entity_ref strings (e.g., ['person/alice', 'project/alpha']).
    """
    db = get_db()
    known_entities = db.execute(
        "SELECT DISTINCT entity_ref FROM entities"
    ).fetchall()
    db.close()
    
    text_lower = text.lower()
    detected = []
    
    for (entity_ref,) in known_entities:
        # Extract the name part: "person/alice" -> "alice"
        name = entity_ref.split("/")[-1].replace("-", " ")
        if name in text_lower and len(name) > 2:
            detected.append(entity_ref)
    
    return list(set(detected))


def search_associative(
    query_text: str,
    seed_entities: list[str],
    top_k: int = 5,
    activation_threshold: float = 0.3,
    decay_factor: float = 0.5,
    max_hops: int = 2,
) -> list[dict[str, Any]]:
    """Associative recall via entity graph spreading activation.
    
    Given seed entities detected in the user's message, traverses
    the entity co-occurrence graph to find related memories — even
    those not directly matching the query.
    """
    if not seed_entities:
        return []
    
    db = get_db()
    
    # Step 1: Initialize activation scores
    activation: dict[str, float] = {}  # entity_ref -> activation score
    for entity in seed_entities:
        activation[entity] = 1.0
    
    # Step 2: Spread activation for max_hops
    for hop in range(max_hops):
        current_decay = decay_factor ** (hop + 1)
        new_activation: dict[str, float] = dict(activation)
        
        # Find all entities that co-occur with currently-activated entities
        activated_list = list(activation.keys())
        if not activated_list:
            break
        
        ph, activated_params = _parameterize_in_clause(activated_list)
        # B608 rationale - ph is "?,?,..." from _parameterize_in_clause; values bound via activated_params
        rows = db.execute(f"""
            SELECT DISTINCT e2.entity_ref, COUNT(*) as co_count
            FROM entities e1
            JOIN entities e2 ON e1.file_path = e2.file_path
                AND e1.entity_ref != e2.entity_ref
            WHERE e1.entity_ref IN ({ph})
            GROUP BY e2.entity_ref
            ORDER BY co_count DESC
            LIMIT 20
        """, activated_params).fetchall()  # nosec B608
        
        for row in rows:
            neighbor = row[0]
            co_count = row[1]
            # Activation = max source activation × decay × co-occurrence bonus
            source_act = max(activation.get(e, 0) for e in activated_list)
            new_act = source_act * current_decay * (1 + 0.1 * min(co_count, 5))
            
            if new_act > new_activation.get(neighbor, 0):
                new_activation[neighbor] = new_act
        
        activation = new_activation
    
    # Step 3: Collect files from activated entities (above threshold)
    activated_entities = [
        e for e, score in activation.items()
        if score >= activation_threshold and e not in seed_entities
    ]
    
    if not activated_entities:
        db.close()
        return []
    
    ph, entity_params = _parameterize_in_clause(activated_entities)
    # B608 rationale - ph is "?,?,..." from _parameterize_in_clause; values bound via entity_params
    files = db.execute(f"""
        SELECT DISTINCT e.file_path, MAX(?) as activation_score
        FROM entities e
        WHERE e.entity_ref IN ({ph})
        GROUP BY e.file_path
    """, (max(activation.values()), *entity_params)).fetchall()  # nosec B608
    
    db.close()
    
    if not files:
        return []
    
    # Step 4: Get content for activated files and build results
    results = []
    seen_files = set()
    
    for file_row in files[:top_k * 2]:
        fp = file_row[0]
        if fp in seen_files or not os.path.exists(fp):
            continue
        seen_files.add(fp)
        
        # Get the most relevant chunk from this file
        try:
            with open(fp, encoding="utf-8") as f:
                text = f.read()
        except Exception:
            continue
        # The row's metadata is the file's live frontmatter, so the type
        # filters that read ``metadata`` apply to associative rows as they do
        # to search rows.
        metadata, _ = _parser.parse_frontmatter(text)

        rel_path = to_rel_path(fp)
        entity_score = activation.get(
            next((e for e in activated_entities if e.split("/")[-1] in fp), ""), 0.5
        )
        
        results.append({
            "file_path": fp,
            "section_id": "root",
            "content": text[:700],
            "category": rel_path.split("/")[0] if "/" in rel_path else "general",
            "metadata": metadata,
            "score": min(entity_score, 1.0),
            "recall_type": "associative",
        })
    
    return sorted(results, key=lambda r: r["score"], reverse=True)[:top_k]


def _migrate_trigger_thresholds(db: sqlite3.Connection) -> None:
    """Preserve untraceable legacy settings; a defaulted threshold follows the default."""
    columns = {row[1] for row in db.execute("PRAGMA table_info(triggers)")}
    if "threshold_origin" not in columns:
        db.execute("ALTER TABLE triggers ADD COLUMN threshold_origin TEXT")
    db.execute("""
        CREATE TABLE IF NOT EXISTS trigger_threshold_migrations (
            trigger_id TEXT PRIMARY KEY,
            old_threshold FLOAT,
            new_threshold FLOAT,
            outcome TEXT NOT NULL
        )
    """)
    rows = db.execute("""
        SELECT id, threshold, threshold_origin FROM triggers
        WHERE threshold_origin IS NULL
           OR (threshold_origin = 'default' AND abs(threshold - ?) > 1e-9)
        ORDER BY id
    """, (TRIGGER_THRESHOLD_DEFAULT,)).fetchall()
    for row in rows:
        known_default = row["threshold_origin"] == "default"
        new_threshold = TRIGGER_THRESHOLD_DEFAULT if known_default else row["threshold"]
        outcome = "migrated_default" if known_default else "preserved_unknown_origin"
        # A defaulted threshold is re-migrated whenever the default moves, so
        # its audit row records the latest move; an unknown origin is logged once.
        verb = "INSERT OR REPLACE" if known_default else "INSERT OR IGNORE"
        cursor = db.execute(f"""
            {verb} INTO trigger_threshold_migrations
                (trigger_id, old_threshold, new_threshold, outcome) VALUES (?, ?, ?, ?)
        """, (row["id"], row["threshold"], new_threshold, outcome))
        if known_default:
            db.execute("UPDATE triggers SET threshold = ? WHERE id = ?",
                       (new_threshold, row["id"]))
        if cursor.rowcount:
            log = _store_logger.info if known_default else _store_logger.warning
            log("Trigger threshold migration id=%s old=%s new=%s outcome=%s",
                row["id"], row["threshold"], new_threshold, outcome)


def _index_trigger_terms(
    db: sqlite3.Connection, trigger_id: str, description: str, phrasings: Sequence[str]
) -> None:
    """Replace *trigger_id*'s rows in ``triggers_fts`` with its current texts."""
    db.execute("DELETE FROM triggers_fts WHERE trigger_id = ?", (trigger_id,))
    db.executemany(
        "INSERT INTO triggers_fts (trigger_id, body) VALUES (?, ?)",
        [(trigger_id, text) for text in (description, *phrasings)],
    )


def _backfill_trigger_terms(db: sqlite3.Connection) -> None:
    """Index the words of every trigger registered before ``triggers_fts`` existed.

    Every indexed trigger has at least its description row, so a trigger with
    no rows is exactly one that predates the table. Ordered by id, and a second
    run finds nothing to do.
    """
    missing = db.execute("""
        SELECT id, description FROM triggers
        WHERE id NOT IN (SELECT trigger_id FROM triggers_fts)
        ORDER BY id
    """).fetchall()
    for trigger_id, description in missing:
        phrasings = [row[0] for row in db.execute(
            "SELECT phrasing FROM trigger_phrasings WHERE trigger_id = ? ORDER BY position",
            (trigger_id,),
        )]
        _index_trigger_terms(db, trigger_id, description, phrasings)
    if missing:
        _store_logger.info("Indexed trigger terms for %d existing trigger(s)", len(missing))


def _trigger_shared_terms(
    db: sqlite3.Connection, trigger_id: str, query: str, enough: int | None = None
) -> int:
    """How many of the prompt's content units occur in the trigger's own words.

    Units are :func:`fts_match_units` of the prompt (stopwords dropped, a
    multi-word token kept as a phrase), counted once each regardless of case;
    a unit counts when any of the trigger's texts matches it under the porter
    tokenizer. One small query per unit, so counting stops at *enough* when
    given: a pasted log as the prompt should not cost a query per word.
    """
    shared = 0
    for unit in dict.fromkeys(unit.lower() for unit in fts_match_units(query)):
        if enough is not None and shared >= enough:
            break
        shared += db.execute(
            "SELECT 1 FROM triggers_fts WHERE triggers_fts MATCH ? AND trigger_id = ? LIMIT 1",
            (unit, trigger_id),
        ).fetchone() is not None
    return shared


def add_trigger(
    trigger_id: str,
    description: str, 
    memory_file: str,
    embedding: list[float],
    threshold: float | None = None,
    cooldown_hours: int = 24,
    expires_at: str | None = None,
    authority: str | None = None,
    phrasings: Sequence[str] = (),
    phrasing_embeddings: Sequence[list[float]] = (),
) -> None:
    """Register a prospective trigger.

    Args:
        trigger_id: Unique ID for this trigger.
        description: What context should fire this (e.g., "LoRA training").
        memory_file: Relative path to inject when fired.
        embedding: Pre-computed embedding of the description.
        threshold: Cosine similarity threshold to fire (0.0-1.0).
        cooldown_hours: Hours between refires.
        expires_at: ISO-8601 timestamp after which the trigger no longer
            fires (``None`` = never expires). See ``palinode.core.expiry``.
        authority: Free text naming who/what licensed this trigger to act.
        phrasings: Alternative example user prompts, scored on their maximum.
        phrasing_embeddings: One pre-computed embedding per phrasing.
    """
    if len(phrasings) != len(phrasing_embeddings):
        raise ValueError("Each phrasing needs an embedding")
    threshold_origin = "default" if threshold is None else "explicit"
    threshold = TRIGGER_THRESHOLD_DEFAULT if threshold is None else threshold
    db = get_db()
    now = _utc_now().isoformat().replace("+00:00", "Z")
    db.execute("""
        INSERT OR REPLACE INTO triggers (id, description, memory_file, threshold, cooldown_hours, created_at, enabled, fire_count, expires_at, authority, threshold_origin)
        VALUES (?, ?, ?, ?, ?, ?, 1, 0, ?, ?, ?)
    """, (trigger_id, description, memory_file, threshold, cooldown_hours, now, expires_at, authority, threshold_origin))
    
    # ADR-002: vec0 does not reliably honor `INSERT OR REPLACE` (can raise a
    # UNIQUE constraint error on an existing primary key instead of replacing
    # the row) — explicit DELETE-then-INSERT, same pattern as chunks_vec.
    # Re-registering an existing trigger_id is the normal path here: the
    # consolidation auto-register hook reuses a deterministic `auto-{base}`
    # id on every run.
    emb_json = json.dumps(embedding)
    db.execute("DELETE FROM triggers_vec WHERE id = ?", (trigger_id,))
    db.execute("""
        INSERT INTO triggers_vec (id, embedding)
        VALUES (?, ?)
    """, (trigger_id, emb_json))

    db.execute("DELETE FROM trigger_phrasings WHERE trigger_id = ?", (trigger_id,))
    db.executemany(
        "INSERT INTO trigger_phrasings VALUES (?, ?, ?, ?)",
        [(trigger_id, index, text, json.dumps(vector))
         for index, (text, vector) in enumerate(zip(phrasings, phrasing_embeddings, strict=True))],
    )
    _index_trigger_terms(db, trigger_id, description, phrasings)
    db.commit()
    db.close()

def check_triggers(
    query_embedding: list[float],
    query: str,
    cooldown_bypass: bool = False,
    deliverable: Callable[[str], bool] | None = None,
) -> list[dict[str, Any]]:
    """Fire the best eligible trigger if it clears its threshold, leads by 0.06,
    and shares at least ``TRIGGER_MIN_SHARED_TERMS`` words with the prompt.

    The shared-term gate applies to the winner only. A winner that fails it
    fires nothing: the runner-up never inherits the prompt.

    Args:
        query_embedding: Embedding of the current user message.
        query: The user message itself, for the shared-term gate.
        cooldown_bypass: If True, ignore cooldown (useful for testing).
        deliverable: Optional predicate on ``memory_file``. A trigger whose
            target fails it is dropped *before* the fire is recorded, so an
            undeliverable target neither burns its cooldown nor inflates
            ``fire_count`` — those are the delivery ledger, and a row the
            caller never receives was not delivered.

    Returns:
        List of fired trigger dicts with memory_file and trigger info.
    """
    db = get_db()
    rows = _score_triggers(db, query_embedding)
    results = []
    now = _utc_now()
    
    for row in rows:
        if not row["enabled"]:
            continue
        # Authority monotonicity: an expired trigger no longer acts, even if
        # the TTL sweep has not yet disabled it. Reported once per process,
        # not once per prompt (see palinode.core.expiry).
        if _expiry.is_past(row["expires_at"], now):
            _expiry.report_expired_once("trigger", row["id"], row["expires_at"])
            continue

        if row["threshold"] is None or not math.isfinite(row["threshold"]):
            continue
        if not cooldown_bypass and row["last_fired"]:
            last_fired_date = _expiry.parse_expires_at(row["last_fired"])
            if last_fired_date is not None:
                hours_since = (now - last_fired_date).total_seconds() / 3600
                if hours_since < row["cooldown_hours"]:
                    continue
        if deliverable is not None and not deliverable(row["memory_file"]):
            continue
        results.append(row)

    if not results:
        db.close()
        return []
    best = results[0]
    runner_up = results[1]["score"] if len(results) > 1 else 0.0
    # Float32 distance calculations can put exact boundaries a few ulps below.
    epsilon = 1e-6
    if (best["score"] + epsilon < max(TRIGGER_FLOOR, best["threshold"])
            or best["score"] - runner_up + epsilon < TRIGGER_LEAD_MARGIN):
        db.close()
        return []
    shared = _trigger_shared_terms(db, best["id"], query, enough=TRIGGER_MIN_SHARED_TERMS)
    db.close()
    if shared < TRIGGER_MIN_SHARED_TERMS:
        return []
    update_trigger_fired(best["id"])
    return [{key: best[key] for key in ("id", "description", "memory_file", "score")}]


def _score_triggers(db: sqlite3.Connection, query_embedding: list[float]) -> list[dict[str, Any]]:
    """Exhaustive, max-over-phrasings scores before eligibility or firing.

    Scalar distances avoid vec0's KNN cap, including its hard maximum k.
    Trigger registries are small; filtering must never lose a candidate.
    """
    query = json.dumps(query_embedding)
    rows = db.execute("""
        SELECT t.*, MIN(v.distance) AS distance FROM triggers t JOIN (
            SELECT id, vec_distance_L2(embedding, ?) AS distance FROM triggers_vec
            UNION ALL
            SELECT trigger_id AS id, vec_distance_L2(embedding, ?) AS distance
            FROM trigger_phrasings
        ) v ON v.id = t.id GROUP BY t.id
    """, (query, query)).fetchall()
    scored = [dict(row, score=1.0 - row["distance"] ** 2 / 2.0) for row in rows]
    return sorted(scored, key=lambda row: (-row["score"], row["id"]))


def list_triggers() -> list[dict]:
    """Return all registered triggers with their stats."""
    db = get_db()
    rows = db.execute("SELECT id, description, memory_file, threshold, cooldown_hours, last_fired, fire_count, created_at, enabled, expires_at, authority, threshold_origin FROM triggers ORDER BY created_at DESC").fetchall()
    results = []
    for row in rows:
        result = dict(row)
        result["phrasings"] = [r[0] for r in db.execute(
            "SELECT phrasing FROM trigger_phrasings WHERE trigger_id = ? ORDER BY position",
            (row["id"],),
        )]
        results.append(result)
    db.close()
    return results

def expire_triggers(now: datetime | None = None, dry_run: bool = False) -> list[str]:
    """Disable every enabled trigger whose ``expires_at`` has passed.

    The trigger half of the ADR-015 §2.3 TTL sweep (``archive_expired``): one
    clock for both acting state types. ``check_triggers`` refuses an expired
    trigger on its own, so this is bookkeeping — it makes the lapse visible
    in ``palinode trigger list`` (``enabled: 0``) rather than only in the
    log. Returns the ids affected; ``dry_run`` reports without writing.
    """
    now = now or _utc_now()
    db = get_db()
    rows = db.execute(
        "SELECT id, expires_at FROM triggers WHERE enabled = 1 AND expires_at IS NOT NULL"
    ).fetchall()
    expired = [r["id"] for r in rows if _expiry.is_past(r["expires_at"], now)]
    if expired and not dry_run:
        db.executemany("UPDATE triggers SET enabled = 0 WHERE id = ?", [(i,) for i in expired])
        db.commit()
    db.close()
    return expired

def delete_trigger(trigger_id: str) -> None:
    """Remove a trigger."""
    db = get_db()
    db.execute("DELETE FROM trigger_phrasings WHERE trigger_id = ?", (trigger_id,))
    db.execute("DELETE FROM triggers WHERE id = ?", (trigger_id,))
    db.execute("DELETE FROM triggers_vec WHERE id = ?", (trigger_id,))
    db.execute("DELETE FROM triggers_fts WHERE trigger_id = ?", (trigger_id,))
    db.commit()
    db.close()

def update_trigger_fired(trigger_id: str) -> None:
    """Record that a trigger fired — update last_fired and fire_count."""
    db = get_db()
    now = _utc_now().isoformat().replace("+00:00", "Z")
    db.execute("""
        UPDATE triggers 
        SET last_fired = ?, fire_count = fire_count + 1
        WHERE id = ?
    """, (now, trigger_id))
    db.commit()
    db.close()
