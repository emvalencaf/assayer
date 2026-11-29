"""Which pull requests prepare a release.

The documentation task of docs/software-factory.md runs on them, and the reviews do not.
The workflows give the base branch, ``development``, through their ``branches`` filter.
"""

import re

BRANCH = re.compile(r"chore/release-(\d+\.\d+\.\d+)")
FILES = ("pyproject.toml", "uv.lock", "CHANGELOG.md", "README.md")
WIKI = ".wiki/"


def is_release_preparation(head_ref, names):
    """Whether the head branch and the changed files are those of a release preparation."""
    return bool(
        BRANCH.fullmatch(head_ref)
        and names
        and all(name in FILES or name.startswith(WIKI) for name in names)
    )
