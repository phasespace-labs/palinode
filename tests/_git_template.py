"""An empty, configured git repository, made once per process and copied.

Store fixtures used to run ``git init`` and two ``git config`` calls for every
test: three processes for a repository that is the same each time. The first
call here builds that repository once, with the same identity the fixtures set,
and every call copies its ``.git`` into the destination. That leaves the
destination exactly as ``git init`` plus the two ``config`` calls would have.
"""
from __future__ import annotations

import atexit
import shutil
import subprocess
import tempfile
from pathlib import Path

_TEMPLATE: Path | None = None


def _template() -> Path:
    global _TEMPLATE
    if _TEMPLATE is None:
        root = Path(tempfile.mkdtemp(prefix="palinode-git-template-"))
        atexit.register(shutil.rmtree, root, ignore_errors=True)
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        subprocess.run(["git", "-C", str(root), "config", "user.email", "t@t.test"], check=True)
        subprocess.run(["git", "-C", str(root), "config", "user.name", "test"], check=True)
        _TEMPLATE = root / ".git"
    return _TEMPLATE


def init_repo(dest: Path | str) -> None:
    """Make ``dest`` (which must exist) an empty repository with a test identity."""
    shutil.copytree(_template(), Path(dest) / ".git")
