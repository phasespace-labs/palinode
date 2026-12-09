"""The active-projects index, derived from project records and activity.

Which projects are active is read from the store, not kept by hand. The
session-start digest renders the result as its Projects section, and the weekly
core review (:mod:`palinode.core.core_review`) proposes status changes from it.
Both call :func:`derive`, so there is one definition of "active":

**A project is active** when it has a project record (``record_kind:
project-record``, from ``palinode project init``) that the lifecycle classifier
does not retire, and whose ``status`` is ``active`` or not set. ``project init``
writes no status, so a new record counts as active. A record that declares any
other status (``paused``, say) is not active. A retired record (``archived``,
``deprecated``, ``superseded``, ``retracted``, a ``superseded_by``, a past
``expires_at``, or a path under ``archive/``) is not active.

**Activity** is counted per canonical project, after alias resolution
(:func:`palinode.core.scope.canonical_project`). A *write* is a memory file
tagged with the project whose save stamp (``last_updated``, else
``created_at``) falls in the last ``context.project_activity_days`` days (60 by
default). Daily notes and ``archive/`` count: a write is a fact about when it
happened, wherever the file sits now. Status and history logs do not count,
because nightly consolidation rewrites them whether or not anyone worked on the
project; nor do project records or project indexes. A record's
``last_activity`` (the pointer session-end moves) counts towards the last write.

Activity orders the list and drives one proposal: an active project with no
write in the window is proposed as paused. It does not remove a project from
the list. A quiet project stays listed until someone sets its status.

**A hand-written index wins.** A ``ProjectSnapshot`` marked ``record_kind:
project-index`` is the list an operator keeps by hand. While one is current,
the digest points at it instead of rendering the derived list, and the core
review offers the derived list as a diff against it. Nothing here writes the
index, a record, or any other file.

Deterministic and offline: frontmatter reads and one body read (the index).
"""
from __future__ import annotations

import glob
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from palinode.core.config import config
from palinode.core.core_admission import PROJECT_INDEX_KIND
from palinode.core.layer_logs import is_layer_log
from palinode.core.lifecycle import eligibility, order_key
from palinode.core.project_record import is_project_record
from palinode.core.ranker import parse_iso_utc
from palinode.core.skip_dirs import is_skipped_path

logger = logging.getLogger("palinode.core.active_projects")

#: The record statuses that mean active. ``None`` is a record with no status.
ACTIVE_STATUSES: frozenset[str | None] = frozenset({None, "active"})

#: The status the review proposes for an active project with no recent write.
PAUSED = "paused"

PAUSE = "PROPOSE_PAUSE"
RETIRE = "PROPOSE_RETIRE"
#: The status changes the review can propose, most consequential first.
PROJECT_OPS: tuple[str, ...] = (RETIRE, PAUSE)

#: Words that, in a hand index's section heading, mark a list of projects that
#: are not active, with the status they stand for. An ``Active`` heading marks
#: the active list (``\bactive\b``, so ``Inactive`` is not one).
_INACTIVE_HEADING = re.compile(
    r"\b(paused|retired|archived|inactive|dormant|deprecated|superseded|done|"
    r"completed|closed|parked|shelved|on[ -]hold)\b",
    re.IGNORECASE,
)
#: Section words that mean the project is over; every other inactive word
#: means it is set aside. Record statuses are read the same way.
_ENDED_WORDS = frozenset({
    "retired", "archived", "deprecated", "superseded", "retracted", "done",
    "completed", "closed",
})
_ACTIVE_HEADING = re.compile(r"\bactive\b", re.IGNORECASE)
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
#: A paragraph that is only bold text, such as ``**Paused:**``: a section
#: heading in an index written as a list of bold labels and bullets.
_BOLD_HEADING = re.compile(r"^\s*(?:\*\*|__)([^*_]+?)(?:\*\*|__)\s*:?\s*$")
#: A bold paragraph is a heading below every ``#`` level: a ``#`` heading ends
#: its section, and the next bold paragraph replaces it.
_BOLD_LEVEL = 7
#: A list item, and the name it starts with: bold, or plain text up to the
#: first `` (``, ``:``, `` —``, `` –``, `` - `` or `` →``.
_LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(?P<rest>.*)$")
_BOLD_NAME = re.compile(r"^(?:\*\*|__)(?P<name>[^*_]+?)(?:\*\*|__)")
_NAME_END = re.compile(r"\s+\(|:|\s+[—–→]|\s+-\s")
_SLUG_SHAPE = re.compile(r"[a-z0-9][a-z0-9._-]*")
#: Project references a hand index line may carry: a path under ``projects/``,
#: a ``project/<slug>`` entity ref, a ``search "<slug>"`` pointer, a quoted or
#: backticked slug, or a ``[[slug]]`` wikilink.
_REF = re.compile(
    r"projects/(?P<path>[A-Za-z0-9._-]+?)(?:\.md)?(?=[^A-Za-z0-9._-]|$)"
    r"|(?<![A-Za-z0-9_-])project/(?P<entity>[A-Za-z0-9._-]+)"
    r"|\bsearch\s+[\"'`“](?P<search>[A-Za-z0-9._-]+)[\"'`”]"
    r"|[\"'`“](?P<quoted>[A-Za-z0-9][A-Za-z0-9._-]*)[\"'`”]"
    r"|\[\[(?P<wiki>[A-Za-z0-9._-]+)(?:[|#][^\]]*)?\]\]"
)
#: Layer files a pointer in the index may name instead of the record.
_LOG_SUFFIXES = ("-status", "-history")


def activity_days() -> int:
    """``context.project_activity_days``; a value below 1 is refused for the default."""
    days = config.context.project_activity_days
    if not isinstance(days, int) or isinstance(days, bool) or days < 1:
        logger.warning(
            "context.project_activity_days is %r; it must be a whole number of days, "
            "at least 1. Using 60.", days,
        )
        return 60
    return days


def scan_store(base: str, skip: frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    """Every memory file's frontmatter under *base*, with its mtime.

    ``skip`` adds directories to the ones that never hold memory
    (:data:`palinode.core.skip_dirs.ALWAYS_SKIP`). An unreadable file is left
    out. The session-start digest scans through here too, with its own skips.
    """
    from palinode.core import parser

    out: list[dict[str, Any]] = []
    for filepath in glob.glob(os.path.join(base, "**/*.md"), recursive=True):
        rel = os.path.relpath(filepath, base)
        if is_skipped_path(rel, skip):
            continue
        try:
            with open(filepath, encoding="utf-8") as f:
                meta, _ = parser.parse_frontmatter(f.read())
        except (OSError, ValueError):
            continue
        if not isinstance(meta, dict):
            continue
        out.append({"file": rel, "meta": meta, "mtime": os.path.getmtime(filepath)})
    return out


@dataclass
class Project:
    """One project record, its status, and its activity."""

    slug: str
    record: str
    status: str | None
    #: Why lifecycle retires the record, or ``None`` when it does not.
    retired: str | None
    writes: int = 0
    last_write: datetime | None = None

    @property
    def active(self) -> bool:
        return self.retired is None and self.status in ACTIVE_STATUSES

    def to_dict(self) -> dict[str, Any]:
        return {
            "project": self.slug,
            "record": self.record,
            "status": self.status,
            "retired": self.retired,
            "active": self.active,
            "writes": self.writes,
            "last_write": self.last_write.date().isoformat() if self.last_write else None,
        }


@dataclass
class ProjectsIndex:
    """What :func:`derive` found: every record, and the hand index if one is current."""

    window_days: int
    projects: dict[str, Project] = field(default_factory=dict)
    #: The current hand-written index's path, or ``None``.
    hand_index: str | None = None
    #: Canonical slugs the hand index lists as active.
    hand_active: list[str] = field(default_factory=list)
    #: Every canonical slug the hand index lists, with its section's status:
    #: ``"active"``, or the section's word (``"paused"``, ``"retired"``, ...).
    hand_listed: dict[str, str] = field(default_factory=dict)

    @property
    def active(self) -> list[Project]:
        """Active projects, most recent write first, then by name."""
        rows = [p for p in self.projects.values() if p.active]
        return sorted(
            rows,
            key=lambda p: (-(p.last_write.timestamp() if p.last_write else float("-inf")), p.slug),
        )

    def index_diff(self) -> dict[str, Any] | None:
        """The derived list against the hand index, or ``None`` with no hand index.

        ``only_derived``: active by its record, and in no section of the index.
        ``only_index``: in the index's active list, with no project record.
        ``mismatch``: listed with a record whose status disagrees with the
        index's section, as ``{"project", "index", "record"}``: listed as
        paused or retired while the record is active, listed as active while
        the record is not, or listed as paused while the record is retired
        (or the reverse).
        """
        if self.hand_index is None:
            return None
        listed = self.hand_listed or dict.fromkeys(self.hand_active, "active")
        mismatch = []
        for slug, label in sorted(listed.items()):
            project = self.projects.get(slug)
            if project is None:
                continue
            record = record_label(project)
            if _category(label) != _category(record):
                mismatch.append({"project": slug, "index": label, "record": record})
        return {
            "only_derived": sorted(p.slug for p in self.active if p.slug not in listed),
            "only_index": sorted(
                slug for slug, label in listed.items()
                if label == "active" and slug not in self.projects
            ),
            "mismatch": mismatch,
        }


def diff_lines(diff: dict[str, Any]) -> list[str]:
    """The index diff as lines, one per disagreement; empty when they agree.

    ``+`` active by its record and not in the index, ``-`` in the index's
    active list with no record, ``~`` listed under a status its record does
    not have. The core review's report and ``palinode review --core`` print
    these same lines.
    """
    lines = [f"+ {slug}  (active by its record, not in the index)"
             for slug in diff.get("only_derived", [])]
    lines += [f"- {slug}  (in the index's active list, no project record)"
              for slug in diff.get("only_index", [])]
    lines += [f"~ {m['project']}  (index: {m['index']}, record: {m['record']})"
              for m in diff.get("mismatch", [])]
    return lines


def record_label(project: Project) -> str:
    """A record's status as the index diff names it.

    ``active``; the declared status of a record that is not active; or, for a
    retired record that declares none (a ``superseded_by``, a past
    ``expires_at``, a path under ``archive/``), ``retired``.
    """
    if project.active:
        return "active"
    if project.retired is not None:
        return project.status if project.status in _ENDED_WORDS else "retired"
    return project.status or "active"


def _category(label: str) -> str:
    """``active``, ``ended`` or ``set-aside``, for comparing index and record."""
    if label == "active":
        return "active"
    return "ended" if label in _ENDED_WORDS else "set-aside"


def _write_moment(meta: dict[str, Any]) -> datetime | None:
    """When the memory was last written: ``last_updated``, else ``created_at``."""
    return parse_iso_utc(meta.get("last_updated")) or parse_iso_utc(meta.get("created_at"))


def _record_slug(entry: dict[str, Any], index: dict[str, str]) -> str:
    """The canonical project a record is the record of.

    Its first ``project/`` entity (what ``project init`` writes), else its
    file name. Canonicalized, so a record filed under an alias counts as the
    canonical project.
    """
    from palinode.core.scope import canonical_project, project_entities

    tagged = project_entities(entry["meta"])
    name = tagged[0] if tagged else os.path.splitext(os.path.basename(entry["file"]))[0]
    return canonical_project(name, index)


def _heading_state(text: str) -> str | None:
    """A hand index heading's status: ``"active"``, the inactive word, or ``None``.

    The first status word wins, so "Active projects (plus paused and retired)"
    heads the active list and "Paused, then active again" heads a paused one.
    The inactive word comes back lowercased, ``on hold`` as ``on-hold``.
    """
    active = _ACTIVE_HEADING.search(text)
    inactive = _INACTIVE_HEADING.search(text)
    if active and (inactive is None or active.start() < inactive.start()):
        return "active"
    if inactive is None:
        return None
    return inactive.group(1).lower().replace(" ", "-")


def _section_heading(line: str) -> tuple[int, str] | None:
    """``(level, text)`` for a ``#`` heading or a bold-only paragraph, else ``None``."""
    heading = _HEADING.match(line)
    if heading:
        return len(heading.group(1)), heading.group(2)
    bold = _BOLD_HEADING.match(line)
    if bold:
        return _BOLD_LEVEL, bold.group(1)
    return None


def _leading_name(line: str) -> str | None:
    """The name a list item starts with, as a slug, or ``None``.

    Bold (``- **Orbit**: …``) or plain (``- delta (next …)``), up to the
    first `` (``, ``:``, `` —`` or `` →``. Lowercased, spaces as hyphens.
    """
    item = _LIST_ITEM.match(line)
    if not item:
        return None
    rest = item.group("rest").strip()
    bold = _BOLD_NAME.match(rest)
    if bold:
        name = bold.group("name")
    else:
        end = _NAME_END.search(rest)
        name = rest[: end.start()] if end else rest
    slug = re.sub(r"\s+", "-", name.strip().rstrip(":").strip().lower())
    return slug if _SLUG_SHAPE.fullmatch(slug) else None


def _line_project(line: str, known: set[str], index: dict[str, str]) -> str | None:
    """The project a line of a hand index names, canonicalized, or ``None``.

    The first reference on the line counts; later ones are pointers. In
    order of position: a list item's leading name, when it matches a known
    record (case-insensitive, spaces as hyphens); then a ``projects/<slug>.md``
    path (a ``-status`` / ``-history`` layer file counts as its project), a
    ``project/<slug>`` ref or a ``search "<slug>"`` pointer, which count even
    without a record; then a quoted or backticked slug, or a ``[[slug]]``
    wikilink, which count only when they name a known record. A name or slug
    that matches nothing is left alone, never guessed at.
    """
    from palinode.core.scope import canonical_project

    name = _leading_name(line)
    if name is not None and canonical_project(name, index) in known:
        return canonical_project(name, index)
    for match in _REF.finditer(line):
        if match.group("path"):
            stem = match.group("path")
            for suffix in _LOG_SUFFIXES:
                if stem.endswith(suffix) and canonical_project(stem, index) not in known:
                    stem = stem[: -len(suffix)]
                    break
            return canonical_project(stem, index)
        if match.group("entity"):
            return canonical_project(match.group("entity"), index)
        if match.group("search"):
            return canonical_project(match.group("search"), index)
        slug = canonical_project(match.group("quoted") or match.group("wiki"), index)
        if slug in known:
            return slug
    return None


def _hand_listed(body: str, known: set[str], index: dict[str, str]) -> dict[str, str]:
    """Every project a hand index's body lists, with its section's status.

    Sections start at a ``#`` heading or a bold-only paragraph (``**Paused:**``).
    One whose heading has the word *active* lists active projects; one naming
    another status (*paused*, *retired*, ...) lists projects in that status,
    under that word. Each ends at the next section heading of the same or a
    higher level; a bold paragraph is below every ``#`` level. Lines under a
    heading that names no status belong to no list when the index has an
    *active* heading, and to the active list when it has none.

    The first listing of a project wins.
    """
    lines = body.splitlines()
    has_active_heading = any(
        (h := _section_heading(line)) and _heading_state(h[1]) == "active" for line in lines
    )
    default = None if has_active_heading else "active"
    # The current section's status, and the level of the heading that set it.
    label, level = default, 0
    listed: dict[str, str] = {}
    for line in lines:
        heading = _section_heading(line)
        if heading:
            depth, state = heading[0], _heading_state(heading[1])
            if state is not None:
                label, level = state, depth
            elif depth <= level:
                label, level = default, 0
            continue
        if label is None:
            continue
        slug = _line_project(line, known, index)
        if slug is not None and slug not in listed:
            listed[slug] = label
    return listed


def derive(
    entries: list[dict[str, Any]],
    *,
    base: str | None = None,
    now: datetime | None = None,
    visible: Any = None,
) -> ProjectsIndex:
    """Derive the active-projects index from a store scan.

    Args:
        entries: :func:`scan_store` rows (``file``, ``meta``) for the whole
            store, ``daily/`` and ``archive/`` included.
        base: the store root, for reading the hand index's body; ``None`` is
            ``config.memory_dir``.
        now: the clock for the activity window and for lifecycle expiry.
        visible: ``(file, meta) -> bool``. Records and hand indexes it refuses
            are left out (a private record is not listed to a session that
            cannot see it). Writes are counted whatever it says: a count says
            nothing about a memory's content. ``None`` admits everything.
    """
    from palinode.core.scope import alias_index, canonical_project, project_entities

    clock = now or datetime.now(UTC)
    window = activity_days()
    since = clock - timedelta(days=window)
    index = alias_index()
    result = ProjectsIndex(window_days=window)

    def admitted(entry: dict[str, Any]) -> bool:
        return visible is None or visible(entry["file"], entry["meta"])

    records: dict[str, list[tuple[dict[str, Any], Any]]] = {}
    indexes: list[tuple[dict[str, Any], Any]] = []
    writes: dict[str, int] = {}
    last: dict[str, datetime] = {}

    for entry in entries:
        meta = entry["meta"]
        if is_project_record(meta):
            if admitted(entry):
                elig = eligibility(meta, path=entry["file"], now=clock)
                records.setdefault(_record_slug(entry, index), []).append((entry, elig))
            continue
        if meta.get("record_kind") == PROJECT_INDEX_KIND:
            if admitted(entry):
                elig = eligibility(meta, path=entry["file"], now=clock)
                if elig.usable:
                    indexes.append((entry, elig))
            continue
        if is_layer_log(entry["file"], meta):
            continue
        moment = _write_moment(meta)
        if moment is None:
            continue
        for slug in {canonical_project(ref, index) for ref in project_entities(meta)}:
            if moment >= since:
                writes[slug] = writes.get(slug, 0) + 1
            if slug not in last or moment > last[slug]:
                last[slug] = moment

    for slug, candidates in records.items():
        # Several records for one canonical project (an alias kept its own):
        # a current one over a retired one, then the one at projects/<slug>.md,
        # then the first by path. Deterministic, never a merge.
        entry, elig = min(
            candidates,
            key=lambda c: (
                c[1].state == "retired",
                c[0]["file"].replace(os.sep, "/") != f"projects/{slug}.md",
                c[0]["file"],
            ),
        )
        meta = entry["meta"]
        status = str(meta["status"]).strip().lower() if meta.get("status") else None
        moment = last.get(slug)
        pointer = parse_iso_utc(meta.get("last_activity"))
        if pointer is not None and (moment is None or pointer > moment):
            moment = pointer
        result.projects[slug] = Project(
            slug=slug,
            record=entry["file"].replace(os.sep, "/"),
            status=status,
            retired=elig.reason if elig.state == "retired" else None,
            writes=writes.get(slug, 0),
            last_write=moment,
        )

    if indexes:
        entry, _elig = max(indexes, key=lambda c: (order_key(c[1], c[0].get("mtime", 0.0)), c[0]["file"]))
        result.hand_index = entry["file"].replace(os.sep, "/")
        root = base or config.memory_dir
        try:
            from palinode.core import parser

            with open(os.path.join(root, entry["file"]), encoding="utf-8") as fh:
                _meta, body = parser.parse_frontmatter(fh.read())
            result.hand_listed = _hand_listed(body, set(result.projects), index)
            result.hand_active = [
                slug for slug, label in result.hand_listed.items() if label == "active"
            ]
        except OSError as exc:
            logger.warning("project index %s is unreadable: %s", entry["file"], exc)
    return result


def summary_line(project: Project, window_days: int) -> str:
    """The digest's line for one active project: name, then its activity."""
    if project.writes:
        noun = "write" if project.writes == 1 else "writes"
        activity = f"{project.writes} {noun} in {window_days} days"
    else:
        activity = f"no writes in {window_days} days"
    last = project.last_write.date().isoformat() if project.last_write else "none recorded"
    return f"{project.slug} — {activity}, last {last}"


def propose_status_changes(derived: ProjectsIndex, now: datetime) -> list[dict[str, Any]]:
    """Status changes for a person to make. Advisory: nothing is applied.

    * ``PROPOSE_PAUSE``: an active project with no write in the window. It
      stays in the active list until its record's status changes.
    * ``PROPOSE_RETIRE``: a project the hand index lists as active whose record
      is retired (superseded, archived, deprecated, ...).
    """
    proposals: list[dict[str, Any]] = []
    window = derived.window_days
    for project in derived.active:
        if project.last_write is not None and project.last_write >= now - timedelta(days=window):
            continue
        last = (
            f"last write {project.last_write.date().isoformat()}"
            if project.last_write else "no write recorded"
        )
        proposals.append({
            "op": PAUSE,
            "project": project.slug,
            "file": project.record,
            "status": PAUSED,
            "reason": (
                f"Active, but no memory written in {window} days ({last}). Set "
                f"`status: {PAUSED}` on the record if it is paused; it stays listed "
                "as active until then."
            ),
        })
    for slug in derived.hand_active:
        project = derived.projects.get(slug)
        if project is None or project.retired is None:
            continue
        proposals.append({
            "op": RETIRE,
            "project": slug,
            "file": project.record,
            "index": derived.hand_index,
            "reason": (
                f"Listed as active in `{derived.hand_index}`, but its record is retired "
                f"({project.retired}). Move it to the index's retired list."
            ),
        })
    order = {op: i for i, op in enumerate(PROJECT_OPS)}
    proposals.sort(key=lambda p: (order[p["op"]], p["project"]))
    return proposals
