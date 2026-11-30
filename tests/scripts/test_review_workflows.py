"""The two review workflows: same access conditions, and the files that start each one."""

import json
import re
import runpy
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[2]
WORKFLOWS = {"code": "review.yml", "prompt": "prompt-review.yml"}
TASKS = {"code": "review", "prompt": "prompt-review"}


def workflow(review):
    text = (ROOT / ".github" / "workflows" / WORKFLOWS[review]).read_text()
    loaded = yaml.safe_load(text)
    # YAML 1.1 reads the key `on` as the boolean true
    loaded["on"] = loaded.pop(True)
    return loaded


def job(review):
    (only,) = workflow(review)["jobs"].values()
    return only


def step(review, name):
    (found,) = [s for s in job(review)["steps"] if s.get("id", s.get("name")) == name]
    return found


def access(review):
    """The whole workflow, less what is meant to differ between the two reviews."""
    loaded = workflow(review)
    del loaded["name"], loaded["on"]["pull_request"]["paths"]
    (only,) = loaded.pop("jobs").values()
    del only["name"]
    task = TASKS[review]
    group = only["concurrency"]["group"]
    only["concurrency"]["group"] = group.removeprefix(f"{task}-")
    for found in only["steps"]:
        if "run" in found:
            found["run"] = (
                found["run"]
                .replace(f"--prompt {task} ", "--prompt TASK ")
                .replace(f"--review {review} ", "--review REVIEW ")
            )
        inputs = found.get("with", {})
        inputs.pop("task", None)
        if found.get("id") == "agent":
            inputs.pop("settings", None)
            inputs["claude_args"] = [
                line
                for line in inputs["claude_args"].splitlines()
                if not line.startswith("--tools ") and line != "--allowedTools Agent"
            ]
    return loaded, only


def test_the_two_reviews_have_the_same_access_conditions():
    assert access("prompt") == access("code")


@pytest.mark.parametrize("review", WORKFLOWS)
def test_only_a_pull_request_of_the_factory_is_reviewed(review, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    branch_of = runpy.run_path(str(ROOT / "scripts" / "factory_github.py"))["branch_of"]
    prefix = branch_of(7).removesuffix("7")

    assert job(review)["if"].endswith(f" && startsWith(github.head_ref, '{prefix}')")


@pytest.mark.parametrize(
    "review, tools", [("code", "Read,Grep,Glob,Agent"), ("prompt", "Read,Grep,Glob")]
)
def test_the_agent_can_only_read_and_the_prompt_review_has_no_subagents(review, tools):
    arguments = step(review, "agent")["with"]["claude_args"].splitlines()

    assert f"--tools {tools}" in arguments
    assert ("--allowedTools Agent" in arguments) == (review == "code")


# access() leaves `settings` out of the comparison, so each value is spelled out here
@pytest.mark.parametrize(
    "review, settings",
    [
        (
            "code",
            {
                "env": {
                    "CLAUDE_CODE_SUBAGENT_MODEL": "sonnet",
                    "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
                }
            },
        ),
        ("prompt", None),
    ],
)
def test_the_agent_settings_hold_nothing_but_the_subagent_variables(review, settings):
    found = step(review, "agent")["with"].get("settings")

    assert (json.loads(found) if found else None) == settings


@pytest.mark.parametrize("review, task", TASKS.items())
def test_each_workflow_runs_its_own_review(review, task):
    only = job(review)
    commands = " ".join(s.get("run", "") for s in only["steps"])

    assert f"--prompt {task}" in commands
    assert commands.count(f"--review {review}") == 2
    assert only["concurrency"]["group"].startswith(f"{task}-$")
    assert step(review, "Save the transcript")["with"]["task"] == task


@pytest.mark.parametrize("review", WORKFLOWS)
def test_the_agent_is_not_called_with_nothing_to_review(review):
    condition = "steps.prepare.outputs.has_files == 'true'"

    assert step(review, "agent")["if"] == condition
    assert step(review, "Post the review")["if"] == condition


def pattern(glob):
    """A GitHub path filter as a regular expression."""
    parts = re.split(r"(\*\*/|\*\*|\*)", glob)
    wildcards = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*"}
    return re.compile("".join(wildcards.get(part, re.escape(part)) for part in parts))


def starts(review, path):
    """Whether a change to this file alone starts the workflow: the last match decides."""
    included = False
    for glob in workflow(review)["on"]["pull_request"]["paths"]:
        if pattern(glob.removeprefix("!")).fullmatch(path):
            included = not glob.startswith("!")
    return included


@pytest.mark.parametrize(
    "path, code, prompt",
    [
        ("assayer/metrics/ner.py", True, False),
        (".github/workflows/review.yml", True, False),
        ("docs/adr/0001-a-decision.md", True, False),
        (".claude/settings.json", True, False),
        (".agents/skills/usage-report/scripts/report.py", True, False),
        ("README.md", False, False),
        ("docs/software-factory.md", False, False),
        (".wiki/index.md", False, False),
        ("LICENSE", False, False),
        ("skills-lock.json", False, False),
        (".claude/skills/prompt-review", False, False),
        ("AGENTS.md", False, True),
        ("CLAUDE.md", False, True),
        (".github/prompts/review.md", False, True),
        ("docs/agents/domain.md", False, True),
        (".agents/skills/prompt-review/SKILL.md", False, True),
        (".agents/skills/some-new-skill/agents/openai.yaml", False, True),
    ],
)
def test_the_files_that_start_each_review(path, code, prompt):
    assert (starts("code", path), starts("prompt", path)) == (code, prompt)


def test_a_prompt_by_the_classification_starts_the_prompt_review(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    review_of = runpy.run_path(str(ROOT / "scripts" / "prepare_review.py"))["review_of"]
    sys.modules.pop("load_prompt", None)
    tracked = [
        file.relative_to(ROOT).as_posix()
        for folder in (".agents", ".github", "docs", "assayer", "scripts")
        for file in (ROOT / folder).rglob("*")
        if file.is_file() and "__pycache__" not in file.parts
    ]

    for path in [*tracked, "AGENTS.md", "CLAUDE.md"]:
        assert starts("prompt", path) == (review_of(path, set()) == "prompt"), path


@pytest.mark.parametrize("review", WORKFLOWS)
def test_a_withheld_comment_is_not_posted_and_the_step_succeeds(review, tmp_path):
    post = step(review, "Post the review")["run"]
    tools = tmp_path / "bin"
    tools.mkdir()
    for name in ("uv", "gh"):
        tool = tools / name
        tool.write_text(f"#!/bin/sh\necho {name} >> '{tmp_path}/calls'\n")
        tool.chmod(0o755)
    env = {"PATH": f"{tools}:/usr/bin:/bin", "RUNNER_TEMP": str(tmp_path)}
    env |= {"HEAD": "abc", "NUMBER": "1", "GITHUB_REPOSITORY": "o/r"}

    subprocess.run(["bash", "-eo", "pipefail", "-c", post], env=env, check=True)

    assert (tmp_path / "calls").read_text().split() == ["uv"]


def uses_of_the_subscription_token(node, path=()):
    """Where a workflow or action reads the subscription token, or every secret at once."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield from uses_of_the_subscription_token(value, (*path, key))
    elif isinstance(node, list):
        for item in node:
            name = item.get("id", item.get("name")) if isinstance(item, dict) else None
            yield from uses_of_the_subscription_token(item, (*path, name))
    elif re.search(
        r"secrets\s*(\.\s*claude_code_oauth_token|\[)|toJSON\(\s*secrets|^inherit$", str(node), re.I
    ):
        yield path


def test_only_the_agent_steps_get_the_subscription_token():
    files = [
        found
        for folder in ("workflows", "actions", "assayer-runs")
        for found in (ROOT / ".github" / folder).rglob("*.y*ml")
    ]
    uses = {
        (file.name, *path)
        for file in files
        for path in uses_of_the_subscription_token(yaml.safe_load(file.read_text()))
    }

    agents = (
        ("review.yml", "review"),
        ("prompt-review.yml", "prompt-review"),
        ("implement-session.yml", "agent"),
        ("document.yml", "agent"),
        ("fix-review-session.yml", "agent"),
    )
    # the launcher and the workflows that call a session pass every secret on to it
    passed_on = (
        ("implement.yml", "implement"),
        ("implement-run.yml", "session"),
        ("fix-review.yml", "session"),
    )
    assert uses == {
        (name, "jobs", job_id, "steps", "agent", "with", "claude_code_oauth_token")
        for name, job_id in agents
    } | {(name, "jobs", job_id, "secrets") for name, job_id in passed_on}
