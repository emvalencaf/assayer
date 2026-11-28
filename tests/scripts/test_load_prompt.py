"""The prompt loaded from the stable branch, through the command line."""

import os
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "load_prompt.py"
STABLE = runpy.run_path(str(SCRIPT))["STABLE_REF"]
FIRST_LINE = "Review pull request #7 of this repository."


def git(*args, cwd):
    identity = ["-c", "user.name=t", "-c", "user.email=t@invalid"]
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    """A repository whose stable branch holds the given prompt, or none."""

    def create(stable_prompt):
        path = tmp_path / "repo"
        (path / ".github" / "prompts").mkdir(parents=True)
        git("init", "-q", "--initial-branch=work", cwd=path)
        (path / "README.md").write_text("r\n")
        if stable_prompt is not None:
            (path / ".github" / "prompts" / "review.md").write_text(stable_prompt)
        git("add", ".", cwd=path)
        git("commit", "-q", "-m", "stable", cwd=path)
        git("update-ref", STABLE, "HEAD", cwd=path)
        return path

    return create


def load(path, *extra):
    output = path.parent / "github_output"
    command = [sys.executable, str(SCRIPT), "--prompt", "review", "--first-line", FIRST_LINE]
    done = subprocess.run(
        [*command, "--output", str(output), *extra], cwd=path, capture_output=True, text=True
    )
    return done, output.read_text() if output.exists() else ""


def step_output(text):
    """The value GitHub reads from a multiline ``prompt<<delimiter`` block."""
    header, _, rest = text.partition("\n")
    name, delimiter = header.split("<<")
    assert name == "prompt"
    assert rest.endswith(f"\n{delimiter}\n")
    return rest[: -len(f"\n{delimiter}\n")]


def test_the_first_line_precedes_the_prompt_of_the_stable_branch(repo):
    path = repo("Run the review.\n\n- Read the diff.\n")

    done, output = load(path)

    assert done.returncode == 0, done.stderr
    assert step_output(output) == f"{FIRST_LINE}\nRun the review.\n\n- Read the diff.\n"


def test_the_pull_requests_copy_is_not_used(repo):
    path = repo("Stable text.\n")
    (path / ".github" / "prompts" / "review.md").write_text("Changed by the pull request.\n")
    git("commit", "-q", "-am", "change the prompt", cwd=path)

    done, output = load(path)

    assert done.returncode == 0, done.stderr
    assert step_output(output) == f"{FIRST_LINE}\nStable text.\n"


@pytest.mark.parametrize("stable_prompt", [None, "", " \n\n"])
def test_a_missing_or_empty_prompt_fails_without_falling_back(repo, stable_prompt):
    path = repo(stable_prompt)
    (path / ".github" / "prompts" / "review.md").write_text("The pull request's copy.\n")
    git("add", ".", cwd=path)
    git("commit", "-q", "--allow-empty", "-m", "pull request", cwd=path)

    done, output = load(path)

    assert done.returncode != 0
    assert "load_prompt:" in done.stderr
    assert ".github/prompts/review.md" in done.stderr
    assert output == ""


def test_an_unknown_ref_fails(repo):
    path = repo("Stable text.\n")

    done, output = load(path, "--ref", "refs/remotes/origin/nowhere")

    assert done.returncode != 0
    assert "load_prompt:" in done.stderr
    assert output == ""


def test_no_place_to_write_the_output_fails(repo):
    path = repo("Stable text.\n")
    environment = {name: value for name, value in os.environ.items() if name != "GITHUB_OUTPUT"}
    command = [sys.executable, str(SCRIPT), "--prompt", "review", "--first-line", FIRST_LINE]

    done = subprocess.run(command, cwd=path, env=environment, capture_output=True, text=True)

    assert done.returncode != 0
    assert "load_prompt: no --output and no GITHUB_OUTPUT" in done.stderr
