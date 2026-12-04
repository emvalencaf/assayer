"""The workflows of the fix review task: who holds which token, and in what order."""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[2]
FILES = ("fix-review.yml", "fix-review-session.yml")
LABEL = "ai-sdlc:fix-review"


def workflow(name):
    loaded = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text())
    # YAML 1.1 reads the key `on` as the boolean true
    loaded["on"] = loaded.pop(True)
    return loaded


def jobs(name):
    return workflow(name)["jobs"]


def named(job, name):
    steps = jobs("fix-review-session.yml")[job]["steps"]
    (found,) = [s for s in steps if s.get("id", s.get("name")) == name]
    return found


def test_only_a_label_on_a_pull_request_of_this_repository_starts_the_task():
    caller = workflow("fix-review.yml")

    assert caller["on"] == {"pull_request": {"types": ["labeled"]}}
    assert LABEL in caller["jobs"]["start"]["if"]
    assert "head.repo.full_name == github.repository" in caller["jobs"]["start"]["if"]
    for job in ("session", "finish"):
        assert "needs.start.outputs.admitted == 'true'" in caller["jobs"][job]["if"]


def test_the_session_runs_only_in_the_attempt_that_admitted_it():
    caller = jobs("fix-review.yml")

    assert caller["start"]["outputs"]["attempt"] == "${{ github.run_attempt }}"
    assert "needs.start.outputs.attempt == github.run_attempt" in caller["session"]["if"]


def test_the_prompt_undoes_what_the_action_restores_from_the_base_branch():
    prompt = (ROOT / ".github/prompts/fix-review.md").read_text()

    assert "git reset --hard && git clean -fd" in prompt


def test_fix_and_implement_runs_share_one_queue():
    fix = jobs("fix-review.yml")["session"]["concurrency"]

    assert fix == jobs("implement-run.yml")["session"]["concurrency"]


def test_the_label_is_taken_off_however_the_run_ends():
    finish = jobs("fix-review.yml")["finish"]

    assert finish["if"].startswith("always()")
    assert "finish-fix" in finish["steps"][-1]["run"]


def test_only_the_push_gets_the_write_token_and_the_agent_only_reads():
    session = jobs("fix-review-session.yml")
    holders = [
        (job_id, step.get("id", step.get("name")))
        for job_id, job in session.items()
        for step in job["steps"]
        if "steps.app.outputs.token" in str(step)
    ]

    assert holders == [("publish", "deliver")]
    assert "steps.app" not in str(jobs("fix-review.yml"))
    assert set(session["agent"]["permissions"].values()) == {"read"}
    assert "claude" not in str(session["publish"])


def test_the_draft_state_title_and_body_are_never_changed():
    runs = " ".join(
        step.get("run", "")
        for job in jobs("fix-review-session.yml").values()
        for step in job["steps"]
    )

    assert "factory_publish.py deliver-fix" in runs
    assert not re.search(r"factory_publish\.py (deliver|ready) ", runs)


def test_the_agent_has_the_limits_of_an_implement_run():
    agent = named("agent", "agent")
    implement = yaml.safe_load((ROOT / ".github/workflows/implement-session.yml").read_text())
    (other,) = [s for s in implement["jobs"]["agent"]["steps"] if s.get("id") == "agent"]

    # the pull request is the App's, so only this one lifts the action's restriction
    assert agent["with"] == other["with"] | {"restrict_untrusted_prs": False}
    assert agent["timeout-minutes"] == 120
    assert named("agent", "Save the transcript")["with"]["task"] == "fix-review"
    assert "--prompt fix-review" in named("agent", "prompt")["run"]
    assert (ROOT / ".github/prompts/fix-review.md").is_file()


def test_the_checks_run_before_anything_leaves_the_runner():
    assert named("agent", "Hand the package over")["if"].endswith(
        "steps.pack.outputs.publish == 'true'"
    )
    assert named("publish", "deliver")["if"] == "steps.check.outputs.publish == 'true'"
    assert named("publish", "ci")["if"] == "steps.deliver.outputs.result == 'pushed'"
    assert jobs("fix-review-session.yml")["publish"]["if"].startswith("always()")
    assert named("publish", "Report on the spec")["if"] == "always()"


@pytest.mark.parametrize("name", FILES)
def test_actions_are_pinned_caches_off_and_no_event_text_is_in_a_script(name):
    for job in jobs(name).values():
        for step in [job, *job.get("steps", [])]:
            assert "${{" not in step.get("run", "")
            used = step.get("uses", "")
            if used and not used.startswith("./"):
                assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", used), used
            if used.startswith("astral-sh/setup-uv@"):
                assert step["with"] == {"enable-cache": False}
