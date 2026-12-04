"""Status and history layers are logs, not memories.

Consolidation keeps two per-subject logs beside a memory: the status layer
(``projects/<slug>-status.md``, what session-end appends to and nightly
consolidation compacts into) and the history layer (``<base>-history.md``, where
the executor keeps what it archived or superseded). ``project init`` writes its
status layer with ``type: ProjectSnapshot`` so it parses like the record beside
it, and a legacy file can carry a type a backfill gave it. Neither makes it a
snapshot: a reader choosing memories by type has to rule the logs out by the
markers that say what they are.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: ``layer:`` values that mark a log. ``identity`` is the subject's own document.
LOG_LAYERS = ("status", "history")

#: Filename suffixes consolidation gives its logs in ``projects/``.
_PROJECT_LOG_SUFFIXES = ("-status.md", "-history.md")


def is_layer_log(rel_path: str, meta: Mapping[str, Any] | None) -> bool:
    """Whether the memory at *rel_path* (store-relative) is a status or history log.

    True for ``layer: status`` / ``layer: history``, for ``category: history``
    (what the executor stamps on every history file it creates, in any
    directory), and for a ``-status.md`` / ``-history.md`` file under
    ``projects/`` whatever its frontmatter says.
    """
    meta = meta if isinstance(meta, Mapping) else {}
    if meta.get("layer") in LOG_LAYERS or meta.get("category") == "history":
        return True
    rel = rel_path.replace("\\", "/")
    return rel.startswith("projects/") and rel.endswith(_PROJECT_LOG_SUFFIXES)
