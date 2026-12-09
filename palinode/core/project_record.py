"""``palinode project init``: a project's record and its status layer.

A project gets two files:

* ``projects/<slug>.md``, the **project record**: what the project is, where it
  lives and where its current state is. A ``ProjectSnapshot`` marked
  ``record_kind: project-record`` and ``update_policy: replace``, so it is a
  living document that consolidation never forks into history, and so a dated
  session snapshot (same type, no marker) can be told apart from it. Written
  through the save path, so it carries the same frontmatter, provenance and
  index entry as any saved memory. ``core`` is never set here: what is core is
  the operator's call.
* ``projects/<slug>-status.md``, the **status layer**: what session-end appends
  to and what nightly consolidation compacts into (the runner prefers it over
  the record). Without it the nightly pass skips the project's notes and holds
  their watermark, so they are re-selected forever and never consolidated.

The status file is born with one fact-stamped line. Consolidation harvests only
bullets that carry a ``<!-- fact:… -->`` marker, and a target with none is
skipped as untagged, so an empty status layer would trade one skip for another.
Its frontmatter is reconciled the way the consolidation writer and
``repair-status`` reconcile it, so neither finds anything to change.

Idempotent per file: an existing file is left alone and reported as ``exists``.
A second run is a no-op. The one exception is a status layer that has lost
every live fact (a compaction pass archived its only line): a target with no
fact is skipped by every later pass, and no compaction op can add one, so a
re-run appends a fresh seed line and reports ``reseeded``. A status file whose
bullets are merely untagged is left alone: its remedy is ``bootstrap-ids``, and
a seed would hide that from the untagged-target warning.

After init, two writers keep the pair apart. Nightly consolidation compacts
into the status layer and never into the record (``runner._resolve_target``).
Session-end touches the record only to move its pointer: ``last_activity`` and
``latest_snapshot`` in the frontmatter (:func:`update_record_pointer`), never the
body.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import UTC, datetime
from typing import Any

from palinode.consolidation import status_doc
from palinode.consolidation.fact_ids import count_text_facts, live_fact_count, stamp_fact_id
from palinode.core.parser import split_frontmatter
from palinode.core import git_tools
from palinode.core.config import config
from palinode.core.core_admission import PROJECT_INDEX_KIND

logger = logging.getLogger("palinode.core.project_record")

#: The marker that makes a ``ProjectSnapshot`` a project record.
RECORD_KIND = "project-record"

#: The two frontmatter fields session-end keeps current on a record.
POINTER_FIELDS = ("last_activity", "latest_snapshot")


def is_project_record(meta: Any) -> bool:
    """Whether parsed frontmatter *meta* is a project record's."""
    return isinstance(meta, dict) and meta.get("record_kind") == RECORD_KIND


def is_record_or_index(meta: Any) -> bool:
    """Whether *meta* is a project record's or a project index's.

    Both are living documents typed ``ProjectSnapshot``: the record points at
    one project, the index (``record_kind: project-index``) lists the active
    ones. Neither is a dated snapshot of state, so neither takes a Recent
    snapshots slot, may be refused core for being a snapshot, or is a target
    consolidation compacts into. Readers that act on one project's pointer
    (:func:`update_record_pointer`, session-end's record target) want
    :func:`is_project_record` alone: an index has no single project's pointer.
    """
    return isinstance(meta, dict) and meta.get("record_kind") in (RECORD_KIND, PROJECT_INDEX_KIND)

#: Lowercase words joined by single hyphens. A subset of ``[a-z0-9][a-z0-9-]*``
#: that the save path keeps verbatim: it folds runs of other characters into
#: one hyphen and strips them from the ends, so ``a--b`` or ``a-`` would be
#: written under a different name than the one asked for.
_SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class ProjectInitError(ValueError):
    """The request cannot be carried out; nothing was written."""


def validate_slug(slug: Any) -> str:
    """Return *slug* if it names a project, else raise :class:`ProjectInitError`."""
    if not isinstance(slug, str) or not _SLUG_RE.fullmatch(slug):
        raise ProjectInitError(
            f"invalid project slug {slug!r}: use lowercase letters, digits and single "
            "hyphens, starting and ending with a letter or digit (e.g. 'my-app')"
        )
    return slug


def record_path(slug: str) -> str:
    return f"projects/{slug}.md"


def status_path(slug: str) -> str:
    return f"projects/{slug}-status.md"


def record_title(slug: str) -> str:
    return f"{slug} — project record"


def record_body(slug: str) -> str:
    """The record's template: headings with placeholders, and the state pointer."""
    return (
        f"# {record_title(slug)}\n"
        "\n"
        "## What it is\n"
        "\n"
        "_One or two sentences: what this project is, and who it is for._\n"
        "\n"
        "## Repo and remotes\n"
        "\n"
        "_Where the code lives: the local path, and each remote by name._\n"
        "\n"
        "## Where it runs\n"
        "\n"
        "_Hosts, services and deploy targets._\n"
        "\n"
        "## Rules\n"
        "\n"
        "_Standing rules for working on this project._\n"
        "\n"
        "## Current state\n"
        "\n"
        f"Read the newest `projects/{slug}-snapshot-*` / session-end note. This record "
        "is the pointer, not the state.\n"
    )


def seed_line(slug: str, file_path: str, now: datetime, taken_ids: set[str]) -> str:
    """The status layer's dated, fact-stamped seed line."""
    return stamp_fact_id(
        file_path,
        f"- [{now:%Y-%m-%d}] Status layer created by `palinode project init {slug}`; "
        f"the project record is `{record_path(slug)}`.",
        taken_ids,
    )


def status_document(slug: str, file_path: str, source: str, now: datetime) -> str:
    """The status layer as first written, frontmatter already reconciled."""
    first = seed_line(slug, file_path, now, set())
    body = (
        f"\n# {slug} — status\n"
        "\n"
        "Session-end appends a dated line here, and nightly consolidation compacts "
        "these lines.\n"
        "\n"
        f"{first}\n"
    )
    stamp = now.isoformat()
    meta: dict[str, Any] = {
        "id": f"projects-{slug}-status",
        "category": "projects",
        "type": "ProjectSnapshot",
        "layer": "status",
        "parent": f"projects-{slug}",
        "entities": [f"project/{slug}"],
        "created_at": stamp,
        "last_updated": stamp,
        "source": source,
    }
    reconciled = status_doc.desired_frontmatter(status_doc.render(meta, body))
    if reconciled is None:  # pragma: no cover — the frontmatter above is ours
        raise RuntimeError("status frontmatter did not round-trip")
    return status_doc.render(reconciled, body)


def init_project(slug: Any, *, source: str | None = None) -> dict[str, Any]:
    """Create the record and the status layer for *slug*, leaving existing files alone.

    Args:
        slug: The project slug; validated before anything is read or written.
        source: Source attribution for both files. ``None`` uses the save
            path's default (``PALINODE_SOURCE``, then ``"api"``).

    Returns:
        ``{"slug", "record", "status"}``, each file entry ``{"file", "state"}``
        with ``state`` ``"created"`` or ``"exists"``, or for the status layer
        ``"reseeded"`` (see the module docstring). A created or reseeded entry
        adds ``git_committed``, and ``git_error`` when the commit did not land.

    Raises:
        ProjectInitError: the slug is invalid.
        SaveValidationError: the save path refused the record.
    """
    from palinode.core.save import default_source, save_memory

    slug = validate_slug(slug)
    source = source or default_source()
    base = config.memory_dir
    result: dict[str, Any] = {"slug": slug}
    committed_any = False

    record_rel = record_path(slug)
    if os.path.exists(os.path.join(base, record_rel)):
        result["record"] = {"file": record_rel, "state": "exists"}
    else:
        saved = save_memory(
            content=record_body(slug),
            type="ProjectSnapshot",
            slug=slug,
            entities=[f"project/{slug}"],
            title=record_title(slug),
            update_policy="replace",
            metadata={"record_kind": RECORD_KIND},
            source=source,
            # One push for the whole init, after the status layer is committed too.
            push=False,
        )
        entry = {"file": record_rel, "state": "created",
                 "git_committed": bool(saved.get("git_committed"))}
        if saved.get("git_error"):
            entry["git_error"] = saved["git_error"]
        result["record"] = entry
        committed_any = committed_any or entry["git_committed"]

    status_rel = status_path(slug)
    status_abs = os.path.join(base, status_rel)
    if os.path.exists(status_abs):
        reseeded = _reseed(slug, status_abs, datetime.now(UTC))
        if reseeded is None:
            result["status"] = {"file": status_rel, "state": "exists"}
        else:
            outcome = git_tools.try_commit_memory_files(
                [status_abs], f"{config.git.commit_prefix} project-init: reseed {status_rel}"
            )
            entry = {"file": status_rel, "state": "reseeded", "git_committed": outcome.committed}
            if outcome.error:
                entry["git_error"] = outcome.error
            result["status"] = entry
            committed_any = committed_any or outcome.committed
            _index(status_abs)
    else:
        os.makedirs(os.path.dirname(status_abs), exist_ok=True)
        git_tools.write_memory_file(
            status_abs, status_document(slug, status_abs, source, datetime.now(UTC))
        )
        outcome = git_tools.try_commit_memory_files(
            [status_abs], f"{config.git.commit_prefix} project-init: {status_rel}"
        )
        entry = {"file": status_rel, "state": "created", "git_committed": outcome.committed}
        if outcome.error:
            entry["git_error"] = outcome.error
        result["status"] = entry
        committed_any = committed_any or outcome.committed
        _index(status_abs)

    if committed_any and config.git.auto_push:
        push_result = git_tools.push()
        if push_result.lower().startswith("push failed"):
            logger.warning("project init %s: push did not succeed: %s", slug, push_result)

    logger.info(
        "project init %s: record %s, status %s",
        slug, result["record"]["state"], result["status"]["state"],
    )
    return result


def _reseed(slug: str, status_abs: str, now: datetime) -> str | None:
    """Append a seed line to a status layer with no live fact; return the path written.

    ``None``, and nothing written, when the file still has a live fact, or when
    it has untagged bullets outside its Consolidation Log (those want ids
    minted, not a seed beside them). The seed goes before the log section, where
    the original sat, so the log's parser never has to place it. Its id avoids
    every id in the file and in the ``-history.md`` sibling, so it cannot
    re-address the line it replaces.
    """
    with open(status_abs, encoding="utf-8") as f:
        content = f.read()
    frontmatter_block, body = split_frontmatter(content)
    if live_fact_count(body) > 0:
        return None
    bullets, tagged = count_text_facts(status_doc.outside_log_section(body))
    if bullets > tagged:
        return None

    taken = status_doc.fact_ids(content)
    history_abs = os.path.join(os.path.dirname(status_abs), f"{slug}-history.md")
    if os.path.exists(history_abs):
        with open(history_abs, encoding="utf-8") as f:
            taken |= status_doc.fact_ids(f.read())
    line = seed_line(slug, status_abs, now, taken)

    heading = re.search(r"^" + re.escape(status_doc.LOG_HEADING), body, re.MULTILINE)
    split = len(body) if heading is None else heading.start()
    head, tail = body[:split].rstrip("\n"), body[split:]
    new_body = f"{head}\n\n{line}\n" + (f"\n{tail}" if tail else "")

    meta = status_doc.desired_frontmatter(frontmatter_block + new_body)
    if meta is None:
        # No frontmatter, or one that does not parse: keep it byte-for-byte.
        updated = frontmatter_block + new_body
    else:
        meta["last_updated"] = now.isoformat()
        updated = status_doc.render(meta, new_body)
    git_tools.write_memory_file(status_abs, updated)
    logger.info("project init %s: reseeded %s, which had no live fact", slug, status_abs)
    return status_abs


def _index(file_path: str) -> None:
    """Index the status layer now, as the save path does; the watcher retries a failure."""
    try:
        from palinode.indexer.index_file import index_file

        index_file(file_path, defer_embed=config.embeddings.defer_embed_on_save)
    except Exception as exc:  # noqa: BLE001 — the file is written and committed
        logger.warning("project init: inline index of %s failed (non-fatal): %r",
                       file_path, exc, exc_info=True)


def update_record_pointer(
    slug: str, *, last_activity: str, latest_snapshot: str | None
) -> str | None:
    """Point ``projects/<slug>.md`` at the newest session note, if it is a project record.

    Sets ``last_activity`` and, when given, ``latest_snapshot`` in the record's
    frontmatter; every other field and every byte of the body stay as they
    are. Same shape as the other frontmatter-only edits
    (``typed_links.merge_link_refs_into_content``,
    ``revalidation.merge_revalidation_into_content``): the frontmatter is
    re-dumped with its key order kept. The split is the parser's lossless one,
    so the body is not even re-stripped (``parser.split_frontmatter``'s regex).

    A no-op, returning ``None``, when there is no ``<slug>.md``, when it is not
    a project record (a legacy project file is the consolidation target, not a
    pointer), when it resolves outside the store, or when nothing would
    change. Never creates a file. The caller commits the returned path with
    the rest of its write.

    Returns:
        The absolute path written, or ``None``.
    """
    import yaml

    from palinode.core.parser import FRONTMATTER_RE

    base = os.path.realpath(config.memory_dir)
    path = os.path.join(base, record_path(slug))
    if not os.path.isfile(path):
        return None
    real = os.path.realpath(path)
    if os.path.commonpath([base, real]) != base:
        logger.warning("record pointer: %s resolves outside the store; left alone", path)
        return None
    with open(real, encoding="utf-8") as fh:
        content = fh.read()
    # The parser's split, which is lossless: block + body == content.
    match = FRONTMATTER_RE.match(content)
    if not match:
        return None
    body = content[match.end():]
    try:
        meta = yaml.safe_load(match.group(1))
    except yaml.YAMLError as exc:
        logger.warning("record pointer: %s has unreadable frontmatter (%s); left alone", path, exc)
        return None
    if not is_project_record(meta):
        return None

    updated = dict(meta)
    updated["last_activity"] = last_activity
    if latest_snapshot:
        updated["latest_snapshot"] = latest_snapshot
    if updated == meta:
        return None
    dumped = yaml.safe_dump(updated, default_flow_style=False, allow_unicode=True, sort_keys=False)
    git_tools.write_memory_file(real, f"---\n{dumped}---\n{body}")
    return real
