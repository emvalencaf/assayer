"""The two review workflows: same access conditions, and the files that start each one."""

import re
import runpy
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[2]
WORKFLOWS = {"code": "review.yml", "prompt": "prompt-review.yml"}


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
    """Everything that says who starts a run and what the run may touch."""
    loaded, only = workflow(review), job(review)
    trigger = dict(loaded["on"]["pull_request"])
    del trigger["paths"]
    agent = step(review, "agent")
    inputs = {
        k: v for k, v in agent["with"].items() if k not in ("prompt", "claude_args", "settings")
    }
    arguments = [
        line
        for line in agent["with"]["claude_args"].splitlines()
        if not line.startswith("--tools ")
    ]
    return {
        "events": list(loaded["on"]),
        "trigger": trigger,
        "permissions": loaded["permissions"],
        "if": only["if"],
        "cancel": only["concurrency"]["cancel-in-progress"],
        "job": {k: only.get(k) for k in ("runs-on", "timeout-minutes", "permissions", "env")},
        "actions": [s["uses"] for s in only["steps"] if "uses" in s],
        "checkout": only["steps"][0]["with"],
        "agent": (agent["timeout-minutes"], inputs),
        "arguments": [a for a in arguments if a != "--allowedTools Agent"],
    }


def test_the_two_reviews_have_the_same_access_conditions():
    assert access("prompt") == access("code")


@pytest.mark.parametrize(
    "review, tools", [("code", "Read,Grep,Glob,Agent"), ("prompt", "Read,Grep,Glob")]
)
def test_the_agent_can_only_read_and_the_prompt_review_has_no_subagents(review, tools):
    arguments = step(review, "agent")["with"]["claude_args"].splitlines()

    assert f"--tools {tools}" in arguments
    assert ("--allowedTools Agent" in arguments) == (review == "code")


@pytest.mark.parametrize("review, task", [("code", "review"), ("prompt", "prompt-review")])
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
