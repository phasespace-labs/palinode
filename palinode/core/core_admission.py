"""What may be core: the rules both core admission and the core review apply.

A ``core: true`` memory is injected into every session start. Two places judge
one, and they must agree:

* **admission** (:mod:`palinode.core.save`) refuses a core save that breaks a
  rule, and stamps an expiry on one that has none;
* the **core review** (:mod:`palinode.core.core_review`) reads the core set
  already on disk and proposes what to do with each memory the rules would
  now refuse.

The rules live here so that "what admission refuses" and "what the review
flags" cannot drift: a memory the save path would refuse today is exactly one
the review proposes to demote. Pure functions over frontmatter, a path and a
body; nothing here reads the disk.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from palinode.core.config import config

#: Words that, as a whole token of a memory's `source`, mark it as a test or a
#: probe. Whole tokens, not substrings: "latest-import" is not a test.
TEST_SOURCE_TOKENS = frozenset({"test", "tests", "pytest", "probe", "smoke"})

#: The marker that makes a ``ProjectSnapshot`` a project index, the list of
#: active projects. No command writes one; an operator keeps it by hand.
PROJECT_INDEX_KIND = "project-index"


def is_core_flag(value: Any) -> bool:
    """YAML-ish truth for the `core` flag: ``True`` or the string ``"true"``."""
    if isinstance(value, bool):
        return value
    return isinstance(value, str) and value.strip().lower() == "true"


def is_test_source(source: Any) -> bool:
    """Whether a memory's `source` names a test or probe run (see the tokens above)."""
    if not isinstance(source, str):
        return False
    return any(
        token in TEST_SOURCE_TOKENS
        for token in re.split(r"[^a-z0-9]+", source.lower())
    )


def inadmissible_kind(frontmatter_dict: dict[str, Any], *, rel_ref: str) -> str | None:
    """Why a memory of this kind may not be core, or ``None`` when it may.

    ``rel_ref`` is the memory-relative path with ``/`` separators. A project
    record (``record_kind: project-record``) is a ``ProjectSnapshot`` meant to
    be core: it is the living pointer to a project, not a dated snapshot of it.
    A project index (``record_kind: project-index``) is the same for the set of
    active projects. Only the dated kinds are refused.
    """
    from palinode.core.project_record import is_project_record

    top = rel_ref.split("/", 1)[0]
    stem = rel_ref.rsplit("/", 1)[-1].removesuffix(".md")
    if top.casefold() == "daily":
        return "a daily note is the session log, not standing context"
    if stem.startswith("session-end-"):
        return "a session-end record is a dated note of one session"
    if (
        frontmatter_dict.get("type") == "ProjectSnapshot"
        and not is_project_record(frontmatter_dict)
        and frontmatter_dict.get("record_kind") != PROJECT_INDEX_KIND
    ):
        return (
            "a ProjectSnapshot is dated state; only a project record "
            "(record_kind: project-record, from `palinode project init`) or a "
            f"project index (record_kind: {PROJECT_INDEX_KIND}) may be core"
        )
    if is_test_source(frontmatter_dict.get("source")):
        return (
            f"source {frontmatter_dict.get('source')!r} marks a test or probe, and a "
            "test's core flag outlives the test"
        )
    return None


def gist_overage(body: str) -> tuple[int, int] | None:
    """``(chars, limit)`` when ``body`` is over ``context.core_gist_max_chars``.

    ``None`` when it fits, or when the limit is ``0`` (disabled). Measured with
    :func:`palinode.core.lint.core_gist_chars`, the one measure lint, admission
    and the review share.
    """
    from palinode.core.lint import core_gist_chars

    limit = config.context.core_gist_max_chars
    chars = core_gist_chars(body)
    if limit > 0 and chars > limit:
        return chars, limit
    return None


def default_core_expiry(now: datetime) -> str | None:
    """The ``expires_at`` a core memory with none is given, from ``now``.

    ``context.core_default_ttl_days`` out. ``None`` when the stamp is disabled
    (``0``). Acting state carries an expiry (``palinode.core.expiry``); a core
    flag set without one would act forever by omission.
    """
    days = config.context.core_default_ttl_days
    if days <= 0:
        return None
    return (now + timedelta(days=days)).isoformat()
