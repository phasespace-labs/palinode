from __future__ import annotations

import tomllib
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def test_all_python_packages_are_listed_for_wheel_build() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    configured = set(pyproject["tool"]["setuptools"]["packages"])

    discovered = {
        ".".join(path.relative_to(ROOT).parts)
        for path in (ROOT / "palinode").rglob("*")
        if path.is_dir() and (path / "__init__.py").exists()
    }
    discovered.add("palinode")

    missing = sorted(discovered - configured)
    assert missing == []


def test_every_data_file_is_listed_in_package_data() -> None:
    """With include-package-data = false, only listed patterns reach the wheel.

    So a non-Python file added under palinode/ without a package-data entry
    would silently be missing from every install. Every tracked one must
    match a pattern of its nearest listed package.
    """
    import fnmatch
    import subprocess

    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    setuptools = pyproject["tool"]["setuptools"]
    assert setuptools.get("include-package-data") is False
    package_data: dict[str, list[str]] = setuptools["package-data"]

    tracked = subprocess.run(
        ["git", "ls-files", "palinode"], cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.split()
    unlisted = []
    for rel in tracked:
        if rel.endswith(".py"):
            continue
        parts = Path(rel).parts
        for depth in range(len(parts) - 1, 0, -1):
            package = ".".join(parts[:depth])
            if package in package_data:
                inside = "/".join(parts[depth:])
                if any(fnmatch.fnmatch(inside, pattern) for pattern in package_data[package]):
                    break
        else:
            unlisted.append(rel)
    assert unlisted == [], f"not in [tool.setuptools.package-data]: {unlisted}"
