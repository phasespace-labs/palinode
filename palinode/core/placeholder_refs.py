"""Placeholder refs: entity refs that denote nobody in particular.

``project/repo``, ``project/test``, ``person/user`` and their kind name no
subject. They are minted by a tool or a session that tagged the directory it
ran in, or the role it was talking to. Aliasing cannot fix them, because there
is no canonical subject to alias them to; scope isolation treats each one as a
project, and consolidation holds their notes.

So the save path refuses one, and ``lint`` reports the files that already
carry one. Refusing a ref that names nobody cannot join two subjects, which is
why this is safe where save-time normalisation is not: nothing is rewritten,
ever. Existing files keep their refs.

The list is data. :data:`SEEDED_PLACEHOLDER_REFS` is a built-in set; a store
adds its own through ``write.placeholder_refs`` in its
``palinode.config.yaml``. Matching is case-insensitive on the whole ref, and
nothing outside the list is refused on a guess.

Pure functions; nothing here reads the disk.
"""
from __future__ import annotations

from collections.abc import Iterable

from palinode.core.config import config

#: Refs that name nobody in particular.
#: Each is the name of a directory a session ran in, or a role, not a subject.
SEEDED_PLACEHOLDER_REFS = frozenset({
    "project/repo",
    "project/code",
    "project/test",
    "project/project",
    "project/projects",
    "project/admin",
    "project/tmp",
    "project/general",
    "project/workspace",
    "project/milestone",
    "project/ci",
    "person/user",
    "person/author",
})

#: What to pass instead, by ref kind. A kind not named here gets the generic one.
_INSTEAD = {
    "project": ("project", "the project's own name, as project/<name>"),
    "person": ("person", "the person's name, as person/<name>"),
}
_INSTEAD_OTHER = ("subject", "the subject's own ref")


def _key(ref: str) -> str:
    return ref.strip().casefold()


def placeholder_set() -> frozenset[str]:
    """The seeded list plus this store's ``write.placeholder_refs``, case-folded."""
    extra = config.write.placeholder_refs or []
    return SEEDED_PLACEHOLDER_REFS | frozenset(_key(ref) for ref in extra if isinstance(ref, str))


def is_placeholder_ref(ref: object) -> bool:
    """Whether ``ref`` is on the placeholder list (case-insensitive, whole ref)."""
    return isinstance(ref, str) and _key(ref) in placeholder_set()


def placeholders_in(refs: Iterable[object]) -> list[str]:
    """The placeholder refs among ``refs``, as written, in order, without repeats."""
    found: list[str] = []
    seen: set[str] = set()
    listed = placeholder_set()
    for ref in refs:
        if isinstance(ref, str) and _key(ref) in listed and _key(ref) not in seen:
            seen.add(_key(ref))
            found.append(ref.strip())
    return found


def placeholder_refusal(refs: Iterable[object]) -> str | None:
    """The save refusal for ``refs``, or ``None`` when none is a placeholder.

    Names every placeholder found and says what to pass instead, so a caller
    with a real ref beside a placeholder learns which one was refused.
    """
    found = placeholders_in(refs)
    if not found:
        return None
    clauses = []
    for ref in found:
        noun, instead = _INSTEAD.get(ref.split("/", 1)[0].casefold(), _INSTEAD_OTHER)
        clauses.append(
            f"{ref} names no particular {noun}: pass {instead}, or leave it out"
        )
    return f"placeholder entity refused: {'; '.join(clauses)}. Nothing was written."
