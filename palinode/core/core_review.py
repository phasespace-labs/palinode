"""Core memory review: what to do with each ``core: true`` memory. Advisory.

PROGRAM.md § Core Memory Policy asks for a periodic review of the core set. Core
admission (:mod:`palinode.core.save`) checks a memory when it is saved; this
checks the ones already on disk, which admission never saw or which have aged
since. Consolidation cannot do it: it reads ``daily/`` and ``insights/`` within
a lookback window, so a core memory in ``decisions/``, ``people/`` or
``projects/``, or an old insight, is never in front of it.

**Selector.** Every ``core: true`` memory in the store, wherever it lives
(``archive/`` excepted: a record there is retired by location and never
injected). Optionally narrowed to one project's entity.

**Signals.** Per memory: age since ``last_updated``; last access, when the index
recorded one; no ``expires_at``; an ``expires_at`` already past; a body over the
gist limit; a kind admission refuses; retired (superseded, archived, retracted)
while still flagged core; contradicted by a newer record. The size and kind
rules are :mod:`palinode.core.core_admission`'s, shared with the save path, so
the review flags exactly what admission would refuse today.

**Output.** One proposal per memory: ``KEEP``, ``PROPOSE_DEMOTE``,
``PROPOSE_SET_EXPIRY``, ``PROPOSE_TRIM_TO_GIST`` or ``PROPOSE_SUPERSEDE``, each
with its reason and the signals behind it. **Nothing is applied**: the
``PROPOSE_`` prefix marks advice for a person, as in :mod:`palinode.core.review`.

**Projects.** The review also reads the derived active-projects index
(:mod:`palinode.core.active_projects`, the same definition of "active" the
session-start digest uses) and proposes status changes for the records behind
it: ``PROPOSE_PAUSE`` for an active project with no memory written in
``context.project_activity_days`` (60), ``PROPOSE_RETIRE`` for a project a
hand-written index lists as active whose record is retired. When a hand index
exists, the report offers the derived list as a diff against it. Like every
other proposal, nothing is applied: no record and no index is written.

**Delivery.** ``python -m palinode.core.core_review`` (the weekly cron) writes the
report to ``logs/core-review-<date>.md`` in the store, and the session-start
digest carries a one-line pointer to the newest one
(:func:`latest_report_pointer`). The report also lists the memories whose
``expires_at`` had passed in its ``expired`` frontmatter, so the digest's line
about lapsed core memories can name the newest report that lists them
(:func:`latest_lapse_report`). ``logs/`` is a directory that never holds
memory (:data:`palinode.core.skip_dirs.ALWAYS_SKIP`): the report is not indexed,
consolidated, linted or listed, so it can never be core, never take a Recent
snapshots slot, and never be reviewed as a memory itself. It is not committed
either: it is regenerable operational output, like the index, and a store's
``.gitignore`` commonly excludes ``logs/``. ``palinode_read`` reads it.

Deterministic and offline: frontmatter and body reads, plus the index's recall
columns when an index exists. No embedder, no LLM.
"""
from __future__ import annotations

import argparse
import glob
import logging
import os
import re
import sys
from datetime import UTC, datetime
from typing import Any

import frontmatter

from palinode.core.active_projects import (
    PROJECT_OPS,
    diff_lines,
    propose_status_changes,
    scan_store,
)
from palinode.core.active_projects import derive as derive_active_projects
from palinode.core.config import config
from palinode.core.core_admission import (
    default_core_expiry,
    gist_overage,
    inadmissible_kind,
    is_core_flag,
)
from palinode.core.expiry import is_past
from palinode.core.lifecycle import RETIRED_STATUSES, effective_at
from palinode.core.ranker import parse_iso_utc
from palinode.core.revalidation import normalize_ref
from palinode.core.skip_dirs import SKIP_FOR_LINT, is_skipped_path
from palinode.core.typed_links import parse_link_refs

logger = logging.getLogger("palinode.core.core_review")

#: A core memory not updated, and not read, in this many days has gone quiet.
#: The same 90 days lint's stale check uses.
QUIET_AFTER_DAYS = 90

KEEP = "KEEP"
DEMOTE = "PROPOSE_DEMOTE"
SET_EXPIRY = "PROPOSE_SET_EXPIRY"
TRIM_TO_GIST = "PROPOSE_TRIM_TO_GIST"
SUPERSEDE = "PROPOSE_SUPERSEDE"
#: Every op the review can propose, most consequential first: the order a
#: memory's signals are weighed in, and the order the report lists them in.
OPS: tuple[str, ...] = (SUPERSEDE, DEMOTE, TRIM_TO_GIST, SET_EXPIRY, KEEP)

#: Where the weekly report goes, relative to the store.
REPORT_DIR = "logs"
REPORT_PREFIX = "core-review-"
_REPORT_NAME = re.compile(r"^core-review-(\d{4}-\d{2}-\d{2})\.md$")
#: The report's frontmatter marker, so a reader can tell it from a memory.
REPORT_KIND = "core-review"


# ── selection ───────────────────────────────────────────────────────────────


def _scan(base: str) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Every memory file's path, frontmatter and body; and the unreadable ones."""
    files: list[dict[str, Any]] = []
    unreadable: list[dict[str, str]] = []
    for filepath in sorted(glob.glob(os.path.join(base, "**", "*.md"), recursive=True)):
        rel = os.path.relpath(filepath, base).replace(os.sep, "/")
        if is_skipped_path(rel, SKIP_FOR_LINT):
            continue
        try:
            with open(filepath, encoding="utf-8") as handle:
                post = frontmatter.loads(handle.read())
        except Exception as exc:  # noqa: BLE001 — reported, never skipped silently
            unreadable.append({"file": rel, "error": f"{type(exc).__name__}: {exc}"})
            continue
        files.append({"file": rel, "abs": filepath, "meta": post.metadata, "body": post.content})
    return files, unreadable


def _access(core: list[dict[str, Any]]) -> tuple[dict[str, tuple[int, str | None]], str | None]:
    """``recall_count`` and ``last_recalled`` per core file, from the index.

    The index is the only place access is recorded. With no index database
    there is nothing to read, and that is said rather than read as "never
    accessed"; a failed read is reported the same way.
    """
    if not config.db_path or not os.path.exists(config.db_path):
        return {}, "no index database"
    from palinode.core import store

    found: dict[str, tuple[int, str | None]] = {}
    try:
        with store.reader() as reader:
            for m in core:
                # The index keys chunks by absolute path; the watcher may have
                # seen it through a symlinked prefix, so try the real path too.
                stats = reader.recall_for_file(m["abs"])
                if stats == (0, None):
                    stats = reader.recall_for_file(os.path.realpath(m["abs"]))
                found[m["file"]] = stats
    except Exception as exc:  # noqa: BLE001 — reported in the review, not raised
        return {}, f"{type(exc).__name__}: {exc}"
    return found, None


# ── signals ─────────────────────────────────────────────────────────────────


def _days_since(moment: datetime | None, now: datetime) -> int | None:
    return None if moment is None else (now - moment).days


def _retired_by(meta: dict[str, Any]) -> str | None:
    """Why a record is retired other than by expiry, or ``None``."""
    superseded_by = meta.get("superseded_by")
    if superseded_by:
        return f"superseded_by: {superseded_by}"
    for field in ("status", "lifecycle"):
        value = str(meta.get(field) or "").strip().lower()
        if value in RETIRED_STATUSES:
            return f"{field}: {value}"
    return None


def _signals(
    m: dict[str, Any],
    *,
    now: datetime,
    contradicted_by: set[str],
    moments: dict[str, datetime | None],
    access: tuple[int, str | None] | None,
) -> dict[str, Any]:
    """Everything the review knows about one core memory, as named signals."""
    meta = m["meta"]
    signals: dict[str, Any] = {}

    retired = _retired_by(meta)
    if retired:
        signals["retired"] = retired

    own = normalize_ref(m["file"])
    mine = moments.get(own)
    refs = sorted({normalize_ref(r) for r in parse_link_refs(meta, "contradicts")} | contradicted_by)
    if refs:
        newer = [
            r for r in refs
            if moments.get(r) is not None and (mine is None or moments[r] > mine)
        ]
        signals["contradicted"] = {"refs": refs, "newer": newer}

    kind = inadmissible_kind(meta, rel_ref=m["file"])
    if kind:
        signals["inadmissible_kind"] = kind

    expires_at = meta.get("expires_at")
    if not expires_at:
        signals["no_expiry"] = True
    elif is_past(expires_at, now):
        signals["expired"] = str(expires_at)

    over = gist_overage(m["body"])
    if over is not None:
        signals["oversized"] = {"chars": over[0], "limit": over[1]}

    updated = parse_iso_utc(meta.get("last_updated") or meta.get("created_at"))
    age = _days_since(updated, now)
    recall_count, last_recalled = access if access is not None else (None, None)
    read_age = _days_since(parse_iso_utc(last_recalled), now)
    if (
        age is not None and age > QUIET_AFTER_DAYS
        and (read_age is None or read_age > QUIET_AFTER_DAYS)
    ):
        signals["quiet"] = {
            "days_since_update": age,
            "days_since_read": read_age,
            "access_recorded": access is not None,
        }

    return {
        "signals": signals,
        "days_since_update": age,
        "last_recalled": last_recalled,
        "recall_count": recall_count,
    }


# ── proposals ───────────────────────────────────────────────────────────────


def _propose(file: str, found: dict[str, Any], *, now: datetime) -> dict[str, Any]:
    """The one op for this memory, the reason, and the signals it rests on."""
    s = found["signals"]
    names = sorted(s)
    proposal: dict[str, Any] = {"file": file, "signals": names}

    if "retired" in s:
        op, reason = SUPERSEDE, (
            f"Retired ({s['retired']}) but still flagged core. Clear `core`; the "
            "successor carries the claim, and is core only if it should be."
        )
        proposal["by"] = s["retired"]
    elif "contradicted" in s and s["contradicted"]["newer"]:
        newer = s["contradicted"]["newer"]
        op, reason = SUPERSEDE, (
            f"Contradicted by newer [{', '.join(newer)}]. Supersede it with the newer "
            "record, or resolve the contradiction and keep both intentionally. "
            "Never auto-resolved."
        )
        proposal["by"] = newer
    elif "inadmissible_kind" in s:
        op, reason = DEMOTE, (
            f"Admission would refuse it today: {s['inadmissible_kind']}. Set `core: false`."
        )
    elif "expired" in s:
        op, reason = DEMOTE, (
            f"expires_at {s['expired']} has passed, so it is no longer injected. "
            "Set `core: false`, or give it a new expires_at if it still governs."
        )
    elif "quiet" in s:
        q = s["quiet"]
        if not q["access_recorded"]:
            read = "last access not recorded"
        elif q["days_since_read"] is None:
            read = "no recorded read"
        else:
            read = f"last read {q['days_since_read']} days ago"
        op, reason = DEMOTE, (
            f"Gone quiet: not updated in {q['days_since_update']} days, {read}. "
            "Set `core: false`, or refresh it if it still governs."
        )
    elif "oversized" in s:
        o = s["oversized"]
        op, reason = TRIM_TO_GIST, (
            f"Body is {o['chars']} chars, over context.core_gist_max_chars ({o['limit']}). "
            "core = gist + pointer; move detail to the full file."
            + (" Also: no expires_at." if "no_expiry" in s else "")
        )
        proposal.update(o)
    elif "no_expiry" in s:
        stamp = default_core_expiry(now)
        op = SET_EXPIRY
        reason = (
            f"No expires_at, so it acts forever by omission. Proposed: {stamp} "
            "(context.core_default_ttl_days out)."
            if stamp
            else "No expires_at, so it acts forever by omission. Choose one."
        )
        proposal["expires_at"] = stamp
    else:
        op, reason = KEEP, (
            f"Gist-sized, unexpired expires_at, updated within {QUIET_AFTER_DAYS} days "
            "or read recently."
        )

    proposal["op"] = op
    proposal["reason"] = reason
    return proposal


def run_core_review(
    *, project: str | None = None, now: datetime | None = None,
) -> dict[str, Any]:
    """Review every ``core: true`` memory. Read-only: writes nothing.

    Args:
        project: a typed project ref (``project/palinode``); narrows the review
            to core memories tagged with it. ``None`` reviews the whole store.
        now: the clock for ages and expiry; ``None`` reads the wall clock.

    Returns the ``run_review`` report shape (``project``, ``scope_file_count``,
    ``findings``, ``proposed_ops``, ``summary``, ``hints``) with ``core: True``.
    ``findings["core"]`` holds each memory's signals; ``proposed_ops`` holds
    exactly one proposal per memory, in :data:`OPS` order.
    """
    clock = now or datetime.now(UTC)
    base = getattr(config, "memory_dir", config.palinode_dir)
    files, unreadable = _scan(base)

    moments: dict[str, datetime | None] = {}
    contradicted_by: dict[str, set[str]] = {}
    for f in files:
        ref = normalize_ref(f["file"])
        moments[ref] = effective_at(f["meta"])
        for target in parse_link_refs(f["meta"], "contradicts"):
            contradicted_by.setdefault(normalize_ref(target), set()).add(ref)

    core = [f for f in files if is_core_flag(f["meta"].get("core"))]
    if project:
        core = [
            f for f in core
            if isinstance(f["meta"].get("entities"), list)
            and project in [str(e) for e in f["meta"]["entities"]]
        ]
    access, access_error = _access(core)

    findings: list[dict[str, Any]] = []
    proposals: list[dict[str, Any]] = []
    for m in core:
        found = _signals(
            m, now=clock,
            contradicted_by=contradicted_by.get(normalize_ref(m["file"]), set()),
            moments=moments,
            access=access.get(m["file"]),
        )
        found["expires_at"] = str(m["meta"]["expires_at"]) if m["meta"].get("expires_at") else None
        findings.append({"file": m["file"], **found})
        proposals.append(_propose(m["file"], found, now=clock))

    order = {op: i for i, op in enumerate(OPS)}
    proposals.sort(key=lambda p: (order[p["op"]], p["file"]))
    by_op = {op: sum(1 for p in proposals if p["op"] == op) for op in OPS}
    actionable = len(proposals) - by_op[KEEP]

    # The whole store, daily/ and archive/ included: a write counts wherever
    # the file sits now. The digest derives from the same scan shape.
    derived = derive_active_projects(scan_store(base), base=base, now=clock)
    project_proposals = propose_status_changes(derived, clock)
    if project:
        from palinode.core.scope import canonical_project

        target = canonical_project(project)
        project_proposals = [p for p in project_proposals if p["project"] == target]
    project_by_op = {
        op: sum(1 for p in project_proposals if p["op"] == op) for op in PROJECT_OPS
    }

    return {
        "project": project,
        "core": True,
        "generated_at": clock.isoformat(),
        "scope_file_count": len(core),
        "findings": {"core": findings},
        "proposed_ops": proposals,
        "summary": {
            "scope_file_count": len(core),
            "finding_count": actionable,
            "proposed_op_count": actionable,
            "by_op": by_op,
            "project_proposal_count": len(project_proposals),
            "project_by_op": project_by_op,
        },
        "projects": {
            "window_days": derived.window_days,
            "active": [p.to_dict() for p in derived.active],
            "hand_index": derived.hand_index,
            "hand_index_active": list(derived.hand_active),
            "hand_index_listed": dict(derived.hand_listed),
            "index_diff": derived.index_diff(),
        },
        "project_proposals": project_proposals,
        "access_recorded": access_error is None,
        "access_error": access_error,
        "unreadable": unreadable,
        "hints": [
            "Advisory: nothing was applied. Act on a proposal by editing or "
            "re-saving the memory (core: false, a trimmed body, an expires_at), "
            "or a project record's status.",
        ],
    }


# ── the report ──────────────────────────────────────────────────────────────


def _op_counts(by_op: dict[str, int]) -> str:
    parts = [
        f"{by_op[op]} {op.removeprefix('PROPOSE_').lower().replace('_', ' ')}"
        for op in OPS if op != KEEP and by_op.get(op)
    ]
    return ", ".join(parts)


def _project_counts(by_op: dict[str, int]) -> str:
    total = sum(by_op.values())
    noun = "change" if total == 1 else "changes"
    parts = [
        f"{by_op[op]} {op.removeprefix('PROPOSE_').lower()}"
        for op in PROJECT_OPS if by_op.get(op)
    ]
    return f"{total} project status {noun} proposed ({', '.join(parts)})"


def _project_lines(review: dict[str, Any]) -> list[str]:
    """The report's project sections: status proposals, then the index diff."""
    lines: list[str] = []
    proposals = review.get("project_proposals") or []
    for op in PROJECT_OPS:
        rows = [p for p in proposals if p["op"] == op]
        if not rows:
            continue
        lines += [f"## {op} ({len(rows)})", ""]
        lines += [f"- `{p['file']}` ({p['project']}) — {p['reason']}" for p in rows]
        lines.append("")
    projects = review.get("projects") or {}
    diff = projects.get("index_diff")
    if projects.get("hand_index") and diff is not None:
        lines += [
            "## Project index",
            "",
            f"`{projects['hand_index']}` is hand-written, and the session-start digest "
            "shows it instead of the derived list. Nothing here edits it.",
            "",
        ]
        differences = diff_lines(diff)
        if not differences:
            lines += ["The derived active list matches it.", ""]
        else:
            lines += ["The derived active list differs from it:", "", "```diff"]
            lines += differences
            lines += ["```", ""]
    return lines


def render_report(review: dict[str, Any]) -> str:
    """The review as a markdown report: frontmatter counts, then one line per memory."""
    summary = review["summary"]
    by_op = summary["by_op"]
    actionable = summary["proposed_op_count"]
    total = summary["scope_file_count"]
    project_by_op = summary.get("project_by_op") or {}
    project_actionable = summary.get("project_proposal_count") or 0
    day = review["generated_at"][:10]
    meta = {
        "kind": REPORT_KIND,
        "generated_at": review["generated_at"],
        "core_count": total,
        "actionable": actionable,
        "by_op": by_op,
        "project_actionable": project_actionable,
        "project_by_op": project_by_op,
        # The memories whose expires_at had passed. The session-start digest
        # points its lapsed line at the newest report that lists one
        # (latest_lapse_report), whatever op the memory was given.
        "expired": sorted(
            f["file"] for f in review["findings"]["core"] if "expired" in f["signals"]
        ),
    }
    lines = [
        f"# Core memory review — {day}",
        "",
        f"Advisory. Nothing was applied. {actionable} of {total} core memories "
        "have a proposed action. Act on one by editing or re-saving the memory.",
        "",
    ]
    if project_actionable:
        lines += [
            f"{_project_counts(project_by_op)}. Act on one by editing the project "
            "record's `status`.",
            "",
        ]
    if not review["access_recorded"]:
        lines += [f"Last access not available: {review['access_error']}.", ""]
    if review["unreadable"]:
        lines += [f"## Unreadable ({len(review['unreadable'])})", ""]
        lines += [f"- `{u['file']}` — {u['error']}" for u in review["unreadable"]]
        lines.append("")
    for op in OPS:
        rows = [p for p in review["proposed_ops"] if p["op"] == op]
        if not rows:
            continue
        lines += [f"## {op} ({len(rows)})", ""]
        lines += [f"- `{p['file']}` — {p['reason']}" for p in rows]
        lines.append("")
    lines += _project_lines(review)
    post = frontmatter.Post("\n".join(lines).rstrip() + "\n", **meta)
    return frontmatter.dumps(post) + "\n"


def report_path(day: str) -> str:
    """The store-relative path of the report for ``day`` (``YYYY-MM-DD``)."""
    return f"{REPORT_DIR}/{REPORT_PREFIX}{day}.md"


def write_report(review: dict[str, Any]) -> str:
    """Write the report under ``logs/``; return its store-relative path.

    A second run on the same day replaces that day's report. The write goes
    through the store's path-guarded atomic writer. It is not committed: see
    the module docstring.
    """
    from palinode.core import git_tools

    base = config.memory_dir
    rel = report_path(review["generated_at"][:10])
    os.makedirs(os.path.join(base, REPORT_DIR), exist_ok=True)
    git_tools.write_memory_file(os.path.join(base, rel), render_report(review))
    return rel


def _report_names(root: str) -> list[str]:
    """Every report's file name under ``logs/``, oldest first (dates sort as text)."""
    return sorted(
        name for name in (
            os.path.basename(p)
            for p in glob.glob(os.path.join(root, REPORT_DIR, f"{REPORT_PREFIX}*.md"))
        )
        if _REPORT_NAME.match(name)
    )


def latest_lapse_report(files: list[str], base: str | None = None) -> tuple[str, int] | None:
    """``(report, named)``: the newest report that lists any of *files* as expired.

    *files* are store-relative paths of core memories whose ``expires_at`` has
    passed; ``named`` is how many of them that report lists in its
    ``expired`` frontmatter. ``None`` when no report lists one, which includes
    every report written before the list existed. An unreadable report is
    logged and passed over, so a bad file cannot break session start.
    """
    root = base or config.memory_dir
    wanted = {f.replace(os.sep, "/") for f in files}
    for name in reversed(_report_names(root)):
        rel = f"{REPORT_DIR}/{name}"
        try:
            listed = frontmatter.load(os.path.join(root, rel)).metadata.get("expired") or []
            named = len(wanted & {str(f) for f in listed})
        except Exception as exc:  # noqa: BLE001 — never break session start
            logger.warning("core review report %s is unreadable: %s", rel, exc)
            continue
        if named:
            return rel, named
    return None


def latest_report_pointer(base: str | None = None) -> dict[str, str] | None:
    """The session-start digest's row for the newest report, or ``None``.

    ``None`` when there is no report, or the newest proposes nothing (no core
    memory action and no project status change): a
    pointer to "keep everything" would spend every session's context on news
    that there is none. An unreadable report is logged and left out, so a bad
    file cannot break session start.
    """
    root = base or config.memory_dir
    names = _report_names(root)
    if not names:
        return None
    rel = f"{REPORT_DIR}/{names[-1]}"
    try:
        meta = frontmatter.load(os.path.join(root, rel)).metadata
        actionable = int(meta.get("actionable") or 0)
        total = int(meta.get("core_count") or 0)
        counts = _op_counts(dict(meta.get("by_op") or {}))
        project_actionable = int(meta.get("project_actionable") or 0)
        project_by_op = {k: int(v) for k, v in dict(meta.get("project_by_op") or {}).items()}
    except Exception as exc:  # noqa: BLE001 — never break session start
        logger.warning("core review report %s is unreadable: %s", rel, exc)
        return None
    if actionable <= 0 and project_actionable <= 0:
        return None
    summary = f"{actionable} of {total} core memories have a proposed action"
    if counts:
        summary += f" ({counts})"
    if project_actionable > 0:
        summary += f"; {_project_counts(project_by_op)}"
    return {
        "file": rel,
        "summary": f"{summary}. Advisory, nothing applied; palinode_read it to act.",
    }


# ── the weekly entry point ──────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    """``python -m palinode.core.core_review [--dry-run]``: the weekly cron."""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(
        prog="python -m palinode.core.core_review",
        description="Review every core: true memory and write an advisory report "
                    "to logs/core-review-<date>.md. Applies nothing.",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print the report to stdout and write nothing.",
    )
    args = parser.parse_args(argv)

    if not os.path.isdir(config.memory_dir):
        logger.error("memory_dir %s does not exist; nothing to review", config.memory_dir)
        return 1
    review = run_core_review()
    if args.dry_run:
        sys.stdout.write(render_report(review))
        return 0
    rel = write_report(review)
    summary = review["summary"]
    logger.info(
        "Core review written to %s: %d of %d core memories have a proposed action (%s); "
        "%d project status change(s) proposed",
        rel, summary["proposed_op_count"], summary["scope_file_count"],
        _op_counts(summary["by_op"]) or "none", summary["project_proposal_count"],
    )
    if review["unreadable"]:
        logger.warning(
            "%d memory file(s) could not be parsed and were not reviewed: %s",
            len(review["unreadable"]), ", ".join(u["file"] for u in review["unreadable"]),
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
