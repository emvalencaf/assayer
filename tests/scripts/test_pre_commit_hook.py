"""The pre-commit hook: which files it checks and what it runs, through the hook itself."""

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

HOOK = Path(__file__).parents[2] / ".githooks" / "pre-commit"

# `claude` is logged by name only: its argument is a multi-line prompt that holds the diff.
STUB = """#!/usr/bin/env bash
name=$(basename "$0")
if [[ $name == claude ]]; then echo claude >> "$STUB_LOG"; else echo "$name $*" >> "$STUB_LOG"; fi
[[ -z ${STUB_FAIL:-} || "$*" != *"$STUB_FAIL"* ]]
"""


def isolated_env():
    """The environment without the user's and the system's git configuration."""
    return {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def git(root, *args):
    subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        env=isolated_env(),
    )


@pytest.fixture
def repo(tmp_path):
    """A repository holding the hook, with `uv`, `uvx` and `claude` replaced by stubs that log."""
    root = tmp_path / "repo"
    root.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("uv", "uvx", "claude"):
        stub = bin_dir / name
        stub.write_text(STUB, encoding="utf-8")
        stub.chmod(0o755)
    git(root, "init", "-q")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "t")
    (root / ".wiki").mkdir()
    (root / "old.py").write_text("x = 1\n", encoding="utf-8")
    (root / "gone.py").write_text("y = 2\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-qm", "init")
    return SimpleNamespace(root=root, bin=bin_dir, log=tmp_path / "log")


def run_hook(repo, diff_renames="true", fail=""):
    env = {
        **isolated_env(),
        "PATH": f"{repo.bin}{os.pathsep}{os.environ['PATH']}",
        "STUB_LOG": str(repo.log),
        "STUB_FAIL": fail,
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "diff.renames",
        "GIT_CONFIG_VALUE_0": diff_renames,
    }
    result = subprocess.run(
        ["bash", str(HOOK)], cwd=repo.root, env=env, capture_output=True, text=True
    )
    log = repo.log.read_text(encoding="utf-8") if repo.log.exists() else ""
    return result, log


@pytest.mark.parametrize("diff_renames", ["true", "false", "copies"])
@pytest.mark.parametrize("edited", [False, True])
def test_renamed_file_is_checked_under_its_new_name(repo, diff_renames, edited):
    git(repo.root, "mv", "old.py", "new.py")
    if edited:
        (repo.root / "new.py").write_text("x = 1\nz = 3\n", encoding="utf-8")
        git(repo.root, "add", "new.py")

    result, log = run_hook(repo, diff_renames)

    assert result.returncode == 0, result.stderr
    assert "check_unicode.py new.py" in log
    assert "ruff check --force-exclude new.py" in log
    assert "ruff format --check --force-exclude new.py" in log
    assert "check_comments.py new.py" in log
    assert "old.py" not in log


def test_code_only_commit_calls_no_agent_and_needs_no_wiki_change(repo):
    (repo.root / "old.py").write_text("x = 2\n", encoding="utf-8")
    git(repo.root, "add", "old.py")

    result, log = run_hook(repo)

    assert result.returncode == 0, result.stderr
    assert "claude" not in log.splitlines()
    assert "okf_validate.py" not in log


def test_staged_wiki_must_pass_strict_validation(repo):
    (repo.root / ".wiki" / "page.md").write_text("page\n", encoding="utf-8")
    git(repo.root, "add", ".wiki")

    result, log = run_hook(repo, fail="okf_validate.py")

    assert result.returncode != 0
    assert "okf_validate.py .wiki --strict" in log


def test_deleted_file_is_left_out(repo):
    git(repo.root, "mv", "old.py", "new.py")
    git(repo.root, "rm", "-q", "gone.py")

    _, log = run_hook(repo, "true")

    assert "check_unicode.py new.py" in log
    assert "gone.py" not in log


def test_deletion_only_commit_runs_nothing(repo):
    git(repo.root, "rm", "-q", "gone.py")

    result, log = run_hook(repo, "true")

    assert result.returncode == 0
    assert log == ""
