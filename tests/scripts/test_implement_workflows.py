"""The workflows of the implement task: who holds which token, and in what order."""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[2]
FILES = ("implement.yml", "implement-run.yml", "implement-session.yml", "implement-close.yml")
WRITE_TOKEN = "secrets.FACTORY_TOKEN"


def workflow(name):
    loaded = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text())
    # YAML 1.1 reads the key `on` as the boolean true
    loaded["on"] = loaded.pop(True)
    return loaded


def jobs(name):
    return workflow(name)["jobs"]


def steps(job):
    return jobs("implement-session.yml")[job]["steps"]


def named(job, name):
    (found,) = [s for s in steps(job) if s.get("id", s.get("name")) == name]
    return found


def test_the_launcher_only_calls_the_workflow_on_development():
    launcher = workflow("implement.yml")

    assert launcher["on"] == {"issues": {"types": ["labeled"]}}
    (job,) = launcher["jobs"].values()
    assert job["if"] == "github.event.label.name == 'ai-sdlc:implement'"
    assert job["uses"] == "emvalencaf/assayer/.github/workflows/implement-run.yml@development"
    assert "steps" not in job


def test_only_the_publishing_steps_get_the_maintainers_token():
    holders = [
        (name, job_id, step.get("id", step.get("name")))
        for name in FILES
        for job_id, job in jobs(name).items()
        for step in job.get("steps", [])
        if WRITE_TOKEN in str(step)
    ]

    assert holders == [
        ("implement-session.yml", "publish", "deliver"),
        ("implement-session.yml", "publish", "ready"),
    ]
    for name in FILES:
        text = (ROOT / ".github" / "workflows" / name).read_text()
        assert text.count("FACTORY_TOKEN") == (2 if name == "implement-session.yml" else 0)


def test_the_agent_job_can_only_read_and_the_publishing_job_has_no_agent():
    session = jobs("implement-session.yml")

    assert session["agent"]["permissions"] == {"contents": "read", "issues": "read"}
    assert "claude" not in str(session["publish"])
    assert named("agent", "agent")["with"]["github_token"] == "${{ github.token }}"


def test_the_agent_runs_on_sonnet_for_two_hours_with_time_left_in_the_job():
    agent = named("agent", "agent")

    assert agent["timeout-minutes"] == 120
    assert jobs("implement-session.yml")["agent"]["timeout-minutes"] > 120
    assert "--model sonnet" in agent["with"]["claude_args"].splitlines()
    assert '"CLAUDE_CODE_SUBAGENT_MODEL": "sonnet"' in agent["with"]["settings"]


def test_the_checks_run_before_anything_leaves_the_runner():
    order = [s.get("id", s.get("name")) for s in steps("agent")]

    assert order.index("agent") < order.index("pack") < order.index("Hand the package over")
    assert named("agent", "Hand the package over")["if"].endswith(
        "steps.pack.outputs.publish == 'true'"
    )
    assert named("publish", "deliver")["if"] == "steps.check.outputs.publish == 'true'"


def test_the_transcript_is_saved_from_a_restored_checkout_with_the_findings():
    order = [s.get("id", s.get("name")) for s in steps("agent")]
    saved = named("agent", "Save the transcript")

    assert order[-2:] == ["Restore the checkout", "Save the transcript"]
    assert saved["with"]["task"] == "implement"
    assert saved["with"]["findings"].endswith("findings.json")


def test_a_failed_run_is_still_published_and_the_spec_freed():
    session = jobs("implement-session.yml")
    run = jobs("implement-run.yml")

    assert session["publish"]["if"].startswith("always()")
    assert named("publish", "Comment on the spec")["if"] == "always()"
    assert run["finish"]["if"].startswith("always()")
    assert run["session"]["concurrency"] == {
        "group": "factory-implement",
        "cancel-in-progress": False,
    }
    assert "concurrency" not in run["start"]


def test_ready_only_after_a_complete_delivery_and_green_ci():
    assert named("publish", "ci")["if"] == "steps.deliver.outputs.complete == 'true'"
    assert named("publish", "ready")["if"] == "steps.ci.outputs.ci == 'success'"


@pytest.mark.parametrize("name", FILES)
def test_third_party_actions_are_pinned_and_there_is_no_pull_request_target(name):
    assert "pull_request_target" not in workflow(name)["on"]
    for job in jobs(name).values():
        for step in [job, *job.get("steps", [])]:
            used = step.get("uses", "")
            if used and not used.startswith(("./", "emvalencaf/assayer/")):
                assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", used), used


def test_no_event_text_is_pasted_into_a_script():
    for name in FILES:
        for job in jobs(name).values():
            for step in job.get("steps", []):
                assert "${{" not in step.get("run", "")


def test_agent_text_is_only_posted_when_the_second_check_cleared_it():
    assert named("publish", "Comment on the spec")["env"]["PUBLISH"] == (
        "${{ needs.agent.outputs.publish == 'true' && (steps.check.outputs.publish || 'false')"
        " || needs.agent.outputs.publish }}"
    )


def test_the_second_check_can_raise_the_alert():
    recorded = named("publish", "Record what the check found")

    assert recorded["if"] == "always() && steps.check.outcome != 'skipped'"
    assert recorded["with"]["findings"] == named("publish", "check")["env"]["FINDINGS"]


def test_no_job_shares_a_cache_with_the_agent():
    setups = [
        step
        for name in FILES
        for job in jobs(name).values()
        for step in job.get("steps", [])
        if step.get("uses", "").startswith("astral-sh/setup-uv@")
    ]

    assert setups
    assert all(step["with"] == {"enable-cache": False} for step in setups)


def test_neither_ci_nor_a_workflow_holding_a_credential_restores_a_cache():
    # The agent job runs on the default branch's cache scope, which every workflow restores from.
    texts = {p.name: p.read_text() for p in (ROOT / ".github" / "workflows").glob("*.yml")}
    holders = [n for n, t in texts.items() if "secrets." in t or "id-token: write" in t]

    assert {"publish.yml", "review.yml", "prompt-review.yml"} <= set(holders)
    for name in ["ci.yml", *holders]:
        for job in jobs(name).values():
            for step in job.get("steps", []):
                used = step.get("uses", "")
                assert not used.startswith("actions/cache"), name
                if used.startswith("astral-sh/setup-uv@"):
                    assert step.get("with", {}).get("enable-cache") is False, name
