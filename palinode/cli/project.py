"""``palinode project`` — a project's record in the store.

``init SLUG`` creates ``projects/<slug>.md``, the project record, and
``projects/<slug>-status.md``, the status layer nightly consolidation compacts
into. A file that already exists is left alone, so running it twice is safe.
"""
from __future__ import annotations

import click

from palinode.cli._api import api_client
from palinode.cli._format import emit_json
from palinode.cli.aliases import _FORMAT, _call, _json


@click.group(name="project")
def project() -> None:
    """Create and keep a project's record."""


@project.command(name="init")
@click.argument("slug")
@_FORMAT
def init(slug: str, fmt: str | None) -> None:
    """Create the project record and status file for SLUG.

    SLUG is lowercase letters, digits and single hyphens (e.g. 'my-app').
    Writes projects/SLUG.md (what the project is, where it lives, where its
    current state is) and projects/SLUG-status.md (what session-end appends
    to and nightly consolidation compacts into). Neither is marked core. An
    existing file is reported and left untouched, except a status file left
    with no live fact, which gets a fresh seed line and is reported reseeded.
    """
    data = _call(api_client.project_init, slug)
    if _json(fmt):
        emit_json(data)
        return
    for key in ("record", "status"):
        entry = data.get(key) or {}
        line = f"{entry.get('file')}: {entry.get('state')}"
        if entry.get("state") in ("created", "reseeded") and not entry.get("git_committed"):
            line += f" (not committed: {entry.get('git_error') or 'auto-commit is off'})"
        click.echo(line)
    if (data.get("record") or {}).get("state") == "created":
        click.echo(f"Fill in {data['record']['file']}: it is the pointer to this project.")
