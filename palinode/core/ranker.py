"""Pure hybrid-search ranking pipeline.

Extracted from ``store.search_hybrid`` so the scoring stages — per-arm
relevance floor, RRF fusion, demand-decay re-rank, the human-priority nudge,
ambient-context boost, daily penalty, per-file dedup and cap, and the date
window — live behind one small interface, separable from the I/O around them.
``store.search_hybrid`` stays the orchestrator: it does the two retrievals,
resolves ``context_files`` from the entity index, and records recall +
freshness on the ranked output. This module touches **no** database,
filesystem, or network itself — every input is passed in, so each scoring stage
is testable on plain dicts. The one exception is a caller-supplied ``visible``
callback for the relative floors, which may read frontmatter; the module only
calls it.

Knobs that already live in ``config`` (decay band, context boost, daily penalty,
dedup gap) are read from ``config`` here, matching the rest of the codebase and
the existing tests that monkeypatch it. The two inputs that aren't config —
``priority_weight`` (kept on ``store`` so ``patch.object(store, ...)`` still
tunes it) and ``context_files`` (resolved from the DB by the orchestrator) — are
passed explicitly.

``threshold`` is a PER-ARM relevance floor, not a fused-score cutoff. See
:func:`rank_hybrid`'s docstring for the measurement behind this: the
post-RRF score is a function of rank within the ``k=60`` formula, not of
relevance, so filtering on it after fusion silently selects a rank cutoff
that is nearly invariant to the query and to the caller's requested
``top_k`` — a hybrid-search result count that silently saturates well below
whatever ``top_k`` was requested. The fix moves ``threshold`` to where
relevance genuinely lives: each candidate's own arm score (real cosine
similarity for the vector arm, normalized BM25 for the FTS arm), applied
before RRF ever sees the candidates.

The decay/predicate helpers (:func:`effective_importance`,
:func:`_is_daily_file`, :func:`_priority_value`) moved
here with the pipeline; ``store`` re-exports them so ``store.effective_importance``
and friends keep resolving for existing callers and tests.
"""

from __future__ import annotations

import math
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any, Callable

from palinode.core.config import config


def _is_date_only(text: str) -> bool:
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def parse_iso_utc(value: Any, *, end_of_day: bool = False) -> datetime | None:
    """Parse an ISO-8601 date or timestamp into an aware UTC datetime.

    Search date bounds and ``last_updated`` stamps come in several shapes: a
    ``Z`` or numeric offset, a ``T`` or space separator, a bare date. Compared
    as strings, ``' '`` sorts before ``'T'`` and offsets are ignored, so the
    date window compares parsed instants instead. A value without an offset is
    read as UTC, as elsewhere in palinode. A bare date is midnight UTC, or the
    last instant of that day when ``end_of_day`` is set, so an inclusive upper
    bound of ``2026-10-12`` keeps records from that day. That holds for every
    date-only spelling ISO accepts, such as ``20261012`` and ``2026-W42-1``.

    Returns None for an empty value, a non-ISO value, or one whose UTC reading
    falls outside years 1 to 9999.
    """
    if value is None:
        return None
    try:
        text = str(value).strip()
        if not text:
            return None
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if end_of_day and _is_date_only(text):
            dt += timedelta(days=1, microseconds=-1)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)
    except (ValueError, OverflowError, TypeError):
        return None


#: Frontmatter stamps a date window compares, in order: the record's last
#: update, else its creation. A record with neither readable is *undated*.
DATE_WINDOW_FIELDS: tuple[str, ...] = ("last_updated", "created_at")


def window_stamp(metadata: Any, fallback: Any = None) -> Any:
    """The stamp a date window compares for one record, or ``None`` when undated.

    The first readable :data:`DATE_WINDOW_FIELDS` value, else ``fallback`` (the
    ``chunks.created_at`` column, where the caller has it) when readable. A
    blank or unreadable ``last_updated`` falls through to ``created_at`` rather
    than leaving the record undated.
    """
    meta = metadata if isinstance(metadata, dict) else {}
    for value in (*(meta.get(key) for key in DATE_WINDOW_FIELDS), fallback):
        if parse_iso_utc(value) is not None:
            return value
    return None


def since_days_after(since_days: int | None) -> str | None:
    """The ``date_after`` a ``since_days`` window means: now less N days, UTC.

    ``None`` when the window is off (unset, zero or negative), so search and
    list read the same N as the same cutoff.
    """
    if not since_days or since_days <= 0:
        return None
    threshold = datetime.now(UTC) - timedelta(days=since_days)
    return threshold.isoformat().replace("+00:00", "Z")


def in_date_window(updated: Any, date_after: str | None, date_before: str | None) -> bool:
    """Whether ``updated`` falls inside the inclusive ``date_after``/``date_before`` window.

    A record with no readable timestamp is kept here. The core search drops
    such records after the fetch and counts them
    (:func:`palinode.core.search_rows._filter_undated`), so the count can be
    reported; the ranking stages only compare stamps.
    """
    stamp = parse_iso_utc(updated)
    if stamp is None:
        return True
    after = parse_iso_utc(date_after)
    if after is not None and stamp < after:
        return False
    before = parse_iso_utc(date_before, end_of_day=True)
    return not (before is not None and stamp > before)


def effective_importance(
    importance: float | None,
    last_recalled_date: str | None,
    now: datetime | None = None,
) -> float:
    """Decay-on-read effective importance (ADR-007 §3.3).

    The stored ``importance`` is the *peak*; decay is computed at read time, so
    there is no sweeper and no write on the read path::

        eff = base + (importance − base) · exp(−Δt / τ)
        eff = max(eff, base)        # floors at base — cold is never demoted

    ``Δt`` is days since ``last_recalled``. A NULL/None importance is treated as
    ``base`` (so eff == base). A never-recalled chunk (last_recalled is None)
    has no decay clock and returns its stored importance (already == base for a
    fresh chunk; floored at base regardless).

    Args:
        importance: stored peak importance (None ⇒ base).
        last_recalled_date: ISO-8601 timestamp of last recall (None ⇒ no decay).
        now: injectable clock for tests; defaults to UTC now.

    Returns:
        Effective importance in ``[base, cap]``-ish range, floored at base.
    """
    cfg = config.decay
    base = cfg.importance_base
    imp = base if importance is None else importance
    if not last_recalled_date:
        return max(imp, base)
    try:
        last = datetime.fromisoformat(str(last_recalled_date).replace("Z", "+00:00"))
        if last.tzinfo is None:
            last = last.replace(tzinfo=UTC)
        delta_days = (datetime.now(UTC) if now is None else now).timestamp()
        delta_days = (delta_days - last.timestamp()) / 86400.0
        if delta_days < 0:
            delta_days = 0.0
    except (ValueError, TypeError):
        return max(imp, base)
    tau = cfg.importance_tau_days or 14.0
    eff = base + (imp - base) * math.exp(-delta_days / tau)
    return max(eff, base)


def _is_daily_file(file_path: str) -> bool:
    """Check if a file path belongs to the daily/ directory."""
    return "/daily/" in file_path or file_path.startswith("daily/")


def _priority_value(metadata: Any) -> int:
    if not isinstance(metadata, dict):
        return 3
    try:
        priority = int(metadata.get("priority", 3))
    except (TypeError, ValueError):
        return 3
    return priority if 1 <= priority <= 5 else 3


def _best_visible_score(
    rows: list[dict[str, Any]],
    score: Callable[[dict[str, Any]], float],
    visible: Callable[[dict[str, Any]], bool] | None,
) -> float:
    """The best score among ``rows`` that ``visible`` admits; 0.0 when none does."""
    for r in sorted(rows, key=score, reverse=True):
        if visible is None or visible(r):
            return score(r)
    return 0.0


def _candidate_key(r: dict[str, Any]) -> str:
    """A candidate's identity across both arms: its file and section."""
    return f"{r['file_path']}#{r.get('section_id', 'root')}"


#: A section's own heading line, as the parser writes it at the top of the chunk.
_HEADING_LINE = re.compile(r"\s*#{1,6}[ \t]+([^\n]+?)[ \t#]*(?:\n|$)")


def _section_heading(row: dict[str, Any]) -> str:
    """The heading a folded section is named by: its own heading line, else its id.

    The text before a file's first heading has no heading of its own; the
    parser calls it ``root``, which is named here for a reader.
    """
    match = _HEADING_LINE.match(str(row.get("content") or ""))
    if match:
        return match.group(1)
    section = str(row.get("section_id") or "root")
    return "top of file" if section == "root" else section


def fold_sections(
    rows: list[dict[str, Any]],
    *,
    cap: int | None = None,
    gap: float | None = None,
) -> list[dict[str, Any]]:
    """One hit per file: keep each file's best rows and fold the rest into it.

    ``rows`` are in rank order, best first. Up to ``cap`` rows of one file are
    kept (``config.search.max_chunks_per_file`` when ``None``; ``0`` = no
    cap). With ``gap``, a row scoring more than that below its file's best is
    folded even under the cap. Kept rows stay in their rank order and keep
    their own scores.

    A file's first row records what was folded into it: ``more_sections``,
    how many other sections of the file matched, and
    ``more_section_headings``, their headings in rank order. Both are absent
    when nothing was folded, so a row without them reads as it always did.

    Sections fold only into a row the same callers may see. Visibility is
    decided per file, except in a daily note, where each entry belongs to the
    projects it names (:func:`palinode.core.visibility.daily_entry_projects`);
    so a daily note's entries fold by project, and one project's entry never
    rides on, or is withheld with, another's.
    """
    from palinode.core.visibility import daily_entry_projects

    if cap is None:
        cap = config.search.max_chunks_per_file
    best: dict[tuple[str, tuple[str | None, ...] | None], dict[str, Any]] = {}
    kept_per_file: dict[tuple[str, tuple[str | None, ...] | None], int] = {}
    folded: dict[int, list[str]] = {}
    kept: list[dict[str, Any]] = []
    for row in rows:
        entries = daily_entry_projects(row)
        group = (str(row.get("file_path") or ""), None if entries is None else tuple(entries))
        first = best.get(group)
        if first is not None and (
            (cap > 0 and kept_per_file[group] >= cap)
            or (gap is not None
                and float(first.get("score", 0.0)) - float(row.get("score", 0.0)) > gap)
        ):
            folded.setdefault(id(first), []).append(_section_heading(row))
            continue
        if first is None:
            best[group] = row
        kept_per_file[group] = kept_per_file.get(group, 0) + 1
        kept.append(row)
    for row in kept:
        headings = folded.get(id(row))
        if headings:
            row["more_sections"] = len(headings)
            row["more_section_headings"] = headings
        else:
            row.pop("more_sections", None)
            row.pop("more_section_headings", None)
    return kept


def rank_hybrid(
    vec_results: list[dict[str, Any]],
    fts_results: list[dict[str, Any]],
    *,
    top_k: int,
    threshold: float,
    hybrid_weight: float,
    priority_weight: float,
    context_files: set[str] | None = None,
    include_daily: bool = False,
    date_after: str | None = None,
    date_before: str | None = None,
    fts_threshold: float | None = None,
    vector_relative_floor: float | None = None,
    visible: Callable[[dict[str, Any]], bool] | None = None,
) -> list[dict[str, Any]]:
    """Fuse and re-rank vector + BM25 candidate slates into the final hit list.

    No DB / filesystem / network of its own (a ``visible`` callback, when
    given, may read frontmatter). The orchestrator
    (:func:`store.search_hybrid`) supplies the two candidate lists, the resolved
    ``context_files`` set (from the entity index), and ``priority_weight`` (the
    ``store``-owned tuning knob); everything else is read from ``config``.

    Stages, in order: arm-specific relevance floors (each arm's absolute and
    relative cutoff) → Reciprocal Rank Fusion
    (RRF, k=60) → demand-decay re-rank (ADR-007, when
    ``config.decay.enabled``) → human-priority nudge → ambient context boost
    (ADR-008) → daily-file penalty → date window → one hit per file
    (:func:`fold_sections`, bounded by ``config.search.max_chunks_per_file``,
    so ``top_k`` counts files) → top_k.
    Date window runs BEFORE top_k, not after: filtering the already-truncated
    top-k slice silently under-returns whenever the top-scoring candidates
    skew outside the window.  Returns the merged, ranked result dicts (each
    carrying ``score`` plus its two pre-fusion arm scores, ``raw_score``
    (cosine) and ``keyword_score`` (normalized BM25), either of which is
    ``None`` when that arm never retrieved the row, and ``more_sections`` /
    ``more_section_headings`` when other sections of its file were folded
    into it); recall + freshness are recorded by the caller on this output.

    ``threshold`` filters ``vec_results`` by their real cosine score, and
    ``vector_relative_floor`` (``config.search.vector_relative_floor`` when
    ``None``) then filters what survives relative to the best cosine in that
    same candidate set — the vector arm's counterpart to ``fts_threshold``,
    because an absolute floor says only whether a candidate is plausible at
    all, never whether it is plausible beside the match this query found. A
    caller whose top hit is by construction a record it must discard passes
    ``0.0``: a floor measured against that hit would cut the candidates it is
    looking for (see ``consolidation.forget``).
    ``fts_threshold`` independently filters ``fts_results`` relative to the
    best normalized BM25 score in the same slate — a ratio, so it reads the
    same whatever constant that score is divided by (see
    :func:`palinode.core.store.bm25_query_scale`). Both arms' floors run BEFORE
    fusion, so a candidate needs only one arm to admit it. Both relative
    floors measure against the best candidate in their own arm, so the top
    match always survives: they bound a slate, they never empty one. With
    ``visible`` given, "best" is the best candidate it admits, so a record the
    caller may not see never sets a floor; such rows still flow through, for
    the caller's own gate to withhold and count. The one exemption:
    an FTS candidate carrying ``has_vector=False`` (the store's mark for a
    chunk with no ``chunks_vec`` row) is kept regardless of its BM25 score,
    because the keyword arm is its only retrieval path. ``threshold`` is
    deliberately **not** applied to the
    fused/boosted score: a production
    measurement found that score to be a function of RRF rank, not
    relevance — two semantically unrelated queries against the same store
    produced byte-identical post-RRF sequences (``1.0, 0.4919, 0.4841,
    0.4766, …``, confirmed by ``tests/test_ranker.py``'s characterisation
    tests). A cutoff against that sequence is a rank cutoff wearing a
    relevance costume, and because the sequence decays slowly and
    predictably it lands at very nearly the same rank regardless of
    ``top_k`` — measured in production as a hybrid-search result count that
    silently plateaued well below the requested limit. Same lesson the
    forget resolver learned from the demand side
    (``palinode/consolidation/forget.py``): never threshold
    a post-RRF score.
    """
    # Arm-specific relevance floors — see the docstring above. Apply them before
    # RRF so each retrieval method is judged only on its own score scale.
    def _cosine(r: dict[str, Any]) -> float:
        raw = r.get("raw_score")
        return float(raw if raw is not None else r.get("score", 0.0))

    if threshold > 0.0:
        vec_results = [r for r in vec_results if _cosine(r) >= threshold]
    # The vector arm's own relative floor, on top of the absolute one: a
    # candidate is delivered only when its cosine is within
    # ``vector_relative_floor`` of the best cosine in the same candidate set.
    # The absolute floor answers "is this plausible at all"; it cannot answer
    # "is this plausible next to what this query actually found", so without
    # this the arm hands fusion every candidate it retrieved above the floor
    # and weak neighbours fill the slate. Relative to the best match, so the
    # top candidate always clears it — this bounds the slate, it never
    # abstains. ``None`` = the configured default; ``0.0`` = no relative floor.
    vec_frac = (
        config.search.vector_relative_floor
        if vector_relative_floor is None
        else vector_relative_floor
    )
    if vec_frac > 0.0 and vec_results:
        top_vec = _best_visible_score(vec_results, _cosine, visible)
        if top_vec > 0.0:
            vec_results = [r for r in vec_results if _cosine(r) >= vec_frac * top_vec]
    # The FTS arm has its own floor, relative to its best candidate: normalized
    # BM25 is not on the cosine scale, so an absolute floor at the cosine
    # threshold discarded correct keyword hits. See
    # ``SearchConfig.fts_threshold`` for the measurement. ``None`` = the
    # configured default; ``0.0`` = no FTS floor.
    fts_frac = config.search.fts_threshold if fts_threshold is None else fts_threshold
    if fts_frac > 0.0 and fts_results:
        top_fts = _best_visible_score(fts_results, lambda r: r.get("score", 0.0), visible)
        # A candidate the store marked ``has_vector=False`` (an FTS-only row:
        # per-input embed rejection, deferred embed) is exempt — the vector arm
        # can never vouch for it, so the keyword arm is its only route in.
        fts_results = [
            r for r in fts_results
            if r.get("score", 0.0) >= fts_frac * top_fts or r.get("has_vector") is False
        ]

    # Reciprocal Rank Fusion (RRF)
    # Score = sum( 1 / (k + rank) ) for each result across both lists
    # k=60 is the standard RRF constant (dampens high-rank dominance)
    K = 60
    rrf_scores: dict[str, float] = {}
    result_map: dict[str, dict] = {}
    # Track raw cosine similarity from vector search before RRF normalization
    raw_cosine: dict[str, float] = {}
    # Same, for the keyword arm: normalized BM25 as ``search_fts`` scored it,
    # captured here because the fused score overwrites ``score`` on the very
    # dicts an FTS-only candidate is carried in. Both survive onto the merged
    # rows so a caller can read each arm on its own scale
    # (:mod:`palinode.core.confidence`) instead of on the rank the fusion
    # leaves behind.
    raw_keyword: dict[str, float] = {}
    # And what chance would make of the terms that row holds together
    # (:func:`palinode.core.store.keyword_chance`), which the keyword arm's
    # verdict needs beside its score.
    keyword_chance: dict[str, float | None] = {}
    # And which of the query's units it holds, for the subject-coverage check.
    keyword_units: dict[str, list[str]] = {}

    # Score vector results
    vec_weight = 1.0 - hybrid_weight
    for rank, r in enumerate(vec_results):
        key = _candidate_key(r)
        rrf_scores[key] = rrf_scores.get(key, 0) + vec_weight * (1.0 / (K + rank + 1))
        result_map[key] = r
        raw_cosine[key] = r.get("raw_score") or r.get("score", 0.0)

    # Score BM25 results
    bm25_weight = hybrid_weight
    for rank, r in enumerate(fts_results):
        key = _candidate_key(r)
        rrf_scores[key] = rrf_scores.get(key, 0) + bm25_weight * (1.0 / (K + rank + 1))
        raw_keyword[key] = r.get("score", 0.0)
        keyword_chance[key] = r.get("keyword_chance")
        keyword_units[key] = r.get("keyword_units")
        if key not in result_map:
            result_map[key] = r

    # Sort by RRF score descending, normalize to 0.0-1.0
    sorted_keys = sorted(rrf_scores.keys(), key=lambda k: rrf_scores[k], reverse=True)
    max_score = next(
        (rrf_scores[key] for key in sorted_keys
         if visible is None or visible(result_map[key])),
        1.0,
    )

    if config.decay.enabled:
        # ADR-007 §3.4: demand-decay enters as a *bounded re-rank term*, not the
        # lead signal. Semantic relevance (normalized RRF) leads; effective
        # importance (decay-on-read, §3.3) modulates within a clamped band so a
        # hot memory gets a modest boost and a cold one is NEVER suppressed below
        # its relevance (eff floors at base ⇒ boost floors at 1.0). This is the
        # brake: a just-read memory does not snowball (the nudge is
        # session-deduplicated and eff decays on read).
        cfg = config.decay
        base = cfg.importance_base
        cap = cfg.importance_cap
        # Width of the re-rank band: hot (eff→cap) gets at most +`band` relative
        # boost; neutral (eff==base) is unchanged. Bounded so importance can
        # nudge ordering among similarly-relevant hits without overriding it.
        band = 0.25
        denom = (cap - base) or 1.0
        for key in sorted_keys:
            r = result_map[key]
            norm_score = rrf_scores[key] / max_score
            eff = effective_importance(r.get("importance"), r.get("last_recalled"))
            # eff ∈ [base, cap] ⇒ boost ∈ [1.0, 1.0 + band]; never < 1.0.
            boost = 1.0 + band * (eff - base) / denom
            r["score"] = min(norm_score * boost, 1.0)
            r["effective_importance"] = eff

        # Re-sort after applying the bounded re-rank term.
        sorted_keys = sorted(rrf_scores.keys(), key=lambda k: result_map[k].get("score", 0.0), reverse=True)
    else:
        for key in sorted_keys:
            result_map[key]["score"] = rrf_scores[key] / max_score

    for key in sorted_keys:
        r = result_map[key]
        priority = _priority_value(r.get("metadata", {}))
        r["score"] = min(max(r.get("score", 0.0) + priority_weight * (priority - 3), 0.0), 1.0)
    sorted_keys = sorted(
        sorted_keys, key=lambda k: result_map[k].get("score", 0.0), reverse=True
    )

    # Ambient context boost (ADR-008): boost results matching caller's project context
    if context_files and config.context.enabled and config.context.boost != 1.0:
        for key in sorted_keys:
            r = result_map[key]
            if r["file_path"] in context_files:
                r["score"] = r.get("score", 0) * config.context.boost
        # Re-sort after context boost
        sorted_keys = sorted(
            sorted_keys, key=lambda k: result_map[k].get("score", 0.0), reverse=True
        )

    # Issue Penalize daily/ files to prevent session notes from dominating results
    penalty = config.search.daily_penalty
    if not include_daily and penalty != 1.0:
        needs_resort = False
        for key in sorted_keys:
            r = result_map[key]
            if _is_daily_file(r["file_path"]):
                r["score"] = r.get("score", 0) * penalty
                needs_resort = True
        if needs_resort:
            sorted_keys = sorted(
                sorted_keys, key=lambda k: result_map[k].get("score", 0.0), reverse=True
            )

    # Date window first, over the full candidate list and BEFORE the top_k
    # slice: filtering an already-truncated slice silently under-returns
    # whenever the top-scoring candidates skew outside the window. It runs
    # before the per-file stage too, so a section is only ever folded into a
    # hit when it is itself in the window.
    if date_after or date_before:
        def _in_window(key: str) -> bool:
            # The candidate rows carry no ``created_at`` column, so the stamp
            # comes from frontmatter: reading ``last_updated`` alone let every
            # record without one through, however old its ``created_at``.
            r = result_map[key]
            updated = window_stamp(r.get("metadata"), r.get("created_at"))
            return in_date_window(updated, date_after, date_before)

        sorted_keys = [key for key in sorted_keys if _in_window(key)]

    # One hit per file. ``max_chunks_per_file`` (default 1) is how many
    # sections of one file may be delivered; the file's other matching
    # sections are *folded* into its best one (:func:`fold_sections`), which
    # keeps its own score and says how many more matched. They used to be
    # deferred and backfilled into a slate that would otherwise come back
    # short, which put the same file in the result list several times — each
    # copy costing the reader tokens and telling them nothing new — and
    # counted it once per section against ``top_k``. Now ``top_k`` counts
    # files. ``dedup_score_gap`` still bounds a raised cap: a section far below
    # its file's best is folded rather than delivered even under the cap.
    kept = fold_sections(
        [result_map[key] for key in sorted_keys], gap=config.search.dedup_score_gap,
    )

    # top_k is the sole cardinality control past this point — no post-fusion
    # score cutoff (see the ``threshold`` paragraph on the docstring above).
    selected = kept[:top_k]

    merged = []
    for result in selected:
        key = _candidate_key(result)
        # Attach each arm's own pre-fusion score. A result the other arm never
        # retrieved gets None there — no similarity to report, which is not the
        # same as a zero one (see ``scoring.describe_match``).
        result["raw_score"] = raw_cosine.get(key)
        result["keyword_score"] = raw_keyword.get(key)
        result["keyword_chance"] = keyword_chance.get(key)
        result["keyword_units"] = keyword_units.get(key)
        merged.append(result)

    return merged
