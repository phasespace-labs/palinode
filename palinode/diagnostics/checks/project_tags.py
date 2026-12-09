"""Check: project_tags_unmapped

A request whose project resolves is isolated to it: recall leaves out records
tagged to a *different* project. The comparison is case-insensitive and goes
through the store's curated ``entity-aliases.yaml``, but a store whose records
spell one project several ways (``project/harbor`` beside the resolved
``project/harbor-dev``; ``orbit-app``, ``orbit``, ``orbitapp`` for one
repository) still has every unaliased spelling treated as another project,
silently.

This check lists the ``project/*`` tags carried by at least
:data:`MIN_FILES` files that the operator has not accounted for: not a
canonical ref or a member of a group in ``entity-aliases.yaml``, not the
target of a ``project_map`` entry, and not a project with a project record
(``projects/<slug>.md`` written by ``palinode project init``). A record is
the operator's statement that the tag is a project in its own right. It is a
warning — an unmapped tag may be a real, separate project — and it names the
counts so the operator can decide which spellings belong together.

Placeholder refs (``project/repo``, ``project/test``, … see
:mod:`palinode.core.placeholder_refs`) are not counted as unmapped: they name
no project, so no alias or record is the fix. They are named on a line of
their own, and ``palinode lint`` lists the files that carry them.

``fast``: one grouped query over the index's ``entities`` table, read-only.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from palinode.core import parser
from palinode.core.placeholder_refs import is_placeholder_ref
from palinode.core.project_record import (
    ProjectInitError, is_project_record, record_path, validate_slug,
)
from palinode.core.scope import alias_index, canonical_project
from palinode.diagnostics.registry import register
from palinode.diagnostics.types import CheckResult, DoctorContext

NAME = "project_tags_unmapped"

#: Tags on fewer files than this are left out: a stray tag on a handful of
#: records is noise, not a fragmented project.
MIN_FILES = 10

#: How many unmapped tags the message names; the rest are counted.
MAX_LISTED = 15


def _project_tag_counts(db_path: Path) -> dict[str, int] | None:
    """``project/*`` entity ref → distinct file count, or None without an index."""
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
    except sqlite3.Error:
        return None
    try:
        rows = con.execute(
            "SELECT entity_ref, COUNT(DISTINCT file_path) FROM entities "
            "WHERE lower(entity_ref) LIKE 'project/%' GROUP BY entity_ref"
        ).fetchall()
    except sqlite3.Error:
        return None
    finally:
        con.close()
    return {str(ref): int(n) for ref, n in rows}


def covered_keys(config) -> set[str]:
    """Keys the operator covered: alias-file members and canonicals, map targets."""
    index = alias_index()
    covered = set(index)
    for target in (getattr(config.context, "project_map", None) or {}).values():
        covered.add(canonical_project(str(target), index))
    return covered


def has_project_record(memory_dir: str | Path, ref: str) -> bool:
    """Whether ``ref`` has a project record in the store.

    ``ref`` is ``project/<slug>`` or the bare key :func:`canonical_project`
    returns. Any other kind of ref, or a slug outside the record rules, has none.
    """
    key = ref.lower()
    if key.startswith("project/"):
        key = key[len("project/"):]
    elif "/" in key:
        return False
    try:
        slug = validate_slug(key)
    except ProjectInitError:
        return False
    path = Path(memory_dir).expanduser() / record_path(slug)
    try:
        meta, _ = parser.parse_frontmatter(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return False
    return is_project_record(meta)


def unmapped_project_tags(config, counts: dict[str, int]) -> list[tuple[str, int]]:
    """Tags with at least :data:`MIN_FILES` files that nothing configured covers.

    Placeholder refs are left out (see :func:`placeholder_tags`), and so is a
    tag whose canonical project has a project record.
    """
    index = alias_index()
    covered = covered_keys(config)
    memory_dir = getattr(config, "memory_dir", None)
    out = []
    for tag, n in counts.items():
        if n < MIN_FILES or is_placeholder_ref(tag):
            continue
        canonical = canonical_project(tag, index)
        if canonical in covered:
            continue
        if memory_dir and has_project_record(memory_dir, canonical):
            continue
        out.append((tag, n))
    return sorted(out, key=lambda item: (-item[1], item[0]))


def placeholder_tags(counts: dict[str, int]) -> list[tuple[str, int]]:
    """Placeholder ``project/*`` refs on at least :data:`MIN_FILES` files."""
    out = [(tag, n) for tag, n in counts.items() if n >= MIN_FILES and is_placeholder_ref(tag)]
    return sorted(out, key=lambda item: (-item[1], item[0]))


def _placeholder_note(counts: dict[str, int]) -> str:
    found = placeholder_tags(counts)
    if not found:
        return ""
    listed = ", ".join(f"{tag} ({n})" for tag, n in found)
    return (
        f"\nPlaceholder refs, not projects (`palinode lint` lists their files): {listed}"
    )


@register(tags=("fast",))
def project_tags_unmapped(ctx: DoctorContext) -> CheckResult:
    """Warn about large project tags recall isolation will treat as other projects."""
    db_path = Path(ctx.config.db_path).expanduser()
    counts = _project_tag_counts(db_path) if db_path.exists() else None
    if counts is None:
        return CheckResult(
            name=NAME, severity="info", passed=True,
            message="No index to read project tags from — skipped.",
            tags=("fast",),
        )
    unmapped = unmapped_project_tags(ctx.config, counts)
    if not unmapped:
        return CheckResult(
            name=NAME, severity="info", passed=True,
            message=(
                f"Every project tag on {MIN_FILES}+ files is a configured project, "
                "an alias or a project with a record." + _placeholder_note(counts)
            ),
            tags=("fast",),
        )
    listed = ", ".join(f"{tag} ({n})" for tag, n in unmapped[:MAX_LISTED])
    more = len(unmapped) - MAX_LISTED
    if more > 0:
        listed += f", and {more} more"
    return CheckResult(
        name=NAME, severity="warn", passed=False,
        message=(
            "Fragmented or unmapped project tags: recall isolation will treat these "
            f"as other projects — {listed}" + _placeholder_note(counts)
        ),
        remediation=(
            "Group the spellings of one project in entity-aliases.yaml in the "
            "memory directory (`palinode aliases add project/<slug> <other "
            "project/ refs>`), or map the repository with context.project_map in "
            "palinode.config.yaml. A tag that really is a separate project gets a "
            "record: `palinode project init <slug>`. See docs/ENTITY-ALIASES.md."
        ),
        tags=("fast",),
    )
