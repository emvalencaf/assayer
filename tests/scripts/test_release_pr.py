"""Which pull requests prepare a release, and what that changes for the reviews."""

import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
RULE = runpy.run_path(str(ROOT / "scripts" / "release_pr.py"))["is_release_preparation"]
BRANCH = "chore/release-1.2.3"
ALLOWED = ["pyproject.toml", "uv.lock", "CHANGELOG.md", "README.md", ".wiki/architecture/a.md"]


def test_a_release_branch_that_changes_only_the_release_files_prepares_a_release():
    assert RULE(BRANCH, ALLOWED)
    assert RULE(BRANCH, ["pyproject.toml"])


@pytest.mark.parametrize(
    "other",
    ["assayer/x.py", "docs/adr/0001-a.md", "GLOSSARY.md", "sub/README.md", ".wiki", "AGENTS.md"],
)
def test_any_other_file_makes_it_an_ordinary_pull_request(other):
    assert not RULE(BRANCH, [*ALLOWED, other])


@pytest.mark.parametrize(
    "branch",
    ["chore/release-v1.2.3", "chore/release-1.2", "chore/release-1.2.3-b", "feat/release-1.2.3"],
)
def test_only_the_release_branch_name_counts(branch):
    assert not RULE(branch, ALLOWED)


def test_a_pull_request_with_no_file_prepares_nothing():
    assert not RULE(BRANCH, [])
