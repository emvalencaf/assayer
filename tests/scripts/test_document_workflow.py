"""The workflow of the documentation task: what starts it, and who holds which token."""

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[2]


def workflow(name="document.yml"):
    loaded = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text())
    # YAML 1.1 reads the key `on` as the boolean true
    loaded["on"] = loaded.pop(True)
    return loaded


def named(job, name):
    steps = workflow()["jobs"][job]["steps"]
    (found,) = [s for s in steps if s.get("id", s.get("name")) == name]
    return found


def order(job):
    return [s.get("id", s.get("name")) for s in workflow()["jobs"][job]["steps"]]


def test_it_starts_when_a_pull_request_into_development_becomes_ready():
    assert workflow()["on"] == {
        "pull_request": {
            "types": ["opened", "reopened", "ready_for_review"],
            "branches": ["development"],
        }
    }


def test_only_the_maintainer_starts_it_on_a_release_branch():
    # the App opens no release pull request, so the maintainer alone
    assert workflow()["jobs"]["agent"]["if"] == (
        "github.event.pull_request.head.repo.full_name == github.repository && "
        "github.event.pull_request.user.login == github.repository_owner && "
        "github.actor == github.repository_owner && "
        "github.triggering_actor == github.repository_owner && "
        "!github.event.pull_request.draft && startsWith(github.head_ref, 'chore/release-')"
    )


def test_the_agent_has_no_shell_and_writes_only_the_documentation():
    arguments = named("agent", "agent")["with"]["claude_args"].splitlines()

    assert "--tools Read,Grep,Glob,Write,Edit" in arguments
    assert '--allowedTools "Edit(./.wiki/**),Edit(./README.md)"' in arguments
    assert "--permission-mode default" in arguments
    assert "--model sonnet" in arguments


def test_the_time_limits_are_those_of_the_review():
    assert named("agent", "agent")["timeout-minutes"] == 15
    assert workflow()["jobs"]["agent"]["timeout-minutes"] == 20


def test_nothing_runs_unless_the_pull_request_prepares_a_release():
    release = "steps.scope.outputs.release == 'true'"
    steps = order("agent")

    for name in steps[steps.index("scope") + 1 : steps.index("agent") + 1]:
        assert named("agent", name)["if"] == release, name
    for name in ("validate", "pack"):
        assert named("agent", name)["if"] == "steps.agent.outcome == 'success'"


def test_the_wiki_is_validated_by_a_plain_step_before_anything_is_packed():
    steps = order("agent")

    assert steps.index("agent") < steps.index("validate") < steps.index("pack")
    assert "okf_validate.py" in named("agent", "validate")["run"]
    assert "--strict" in named("agent", "validate")["run"]
    assert steps.index("pack") < steps.index("Hand the package over")


def test_a_failed_validation_stops_everything_that_publishes():
    # a step runs after a failed one only if it says so
    assert "continue-on-error" not in named("agent", "validate")
    for name in ("pack", "Hand the package over"):
        condition = named("agent", name)["if"]
        for status in ("always()", "failure()", "cancelled()"):
            assert status not in condition, name


def test_what_runs_after_the_agent_was_copied_before_it():
    steps = order("agent")

    assert steps.index("Keep the scripts") < steps.index("agent")
    for name in ("validate", "pack"):
        assert '"$RUNNER_TEMP/factory/' in named("agent", name)["run"]
    assert steps[-2:] == ["Restore the checkout", "Save the transcript"]


def test_only_the_push_gets_the_write_token_in_a_job_with_no_agent():
    jobs = workflow()["jobs"]
    holders = [
        (job_id, step.get("id", step.get("name")))
        for job_id, job in jobs.items()
        for step in job["steps"]
        if "steps.app.outputs.token" in str(step)
    ]

    assert holders == [("publish", "push")]
    assert str(jobs).count("steps.app.outputs.token") == 1
    assert "claude" not in str(jobs["publish"])
    assert named("publish", "push")["if"] == "steps.check.outputs.publish == 'true'"
    assert workflow()["permissions"] == {"contents": "read", "pull-requests": "read"}
    assert all("permissions" not in job for job in jobs.values())


def test_nothing_is_published_without_a_package():
    assert workflow()["jobs"]["publish"]["if"] == "needs.agent.outputs.publish == 'true'"
    assert named("agent", "Hand the package over")["if"] == "steps.pack.outputs.publish == 'true'"


def test_the_transcripts_and_findings_are_saved():
    saved = named("agent", "Save the transcript")
    again = named("publish", "Record what the check found")

    assert saved["with"]["task"] == "document"
    assert saved["if"] == "always() && steps.agent.outcome != 'skipped'"
    assert saved["with"]["findings"].endswith("findings.json")
    assert again["if"] == "always() && steps.check.outcome != 'skipped'"
    assert again["with"]["findings"].endswith("second-findings.json")


def test_a_new_run_cancels_the_one_in_progress_and_a_skipped_one_cancels_nothing():
    assert "concurrency" not in workflow()
    assert workflow()["jobs"]["agent"]["concurrency"]["cancel-in-progress"] is True


@pytest.mark.parametrize("job", ["agent", "publish"])
def test_no_event_text_is_pasted_into_a_script(job):
    for step in workflow()["jobs"][job]["steps"]:
        assert "${{" not in step.get("run", "")
        used = step.get("uses", "")
        assert not used or used.startswith("./") or len(used.split("@")[1].split()[0]) == 40


def test_the_documentation_is_not_a_required_check():
    protection = (ROOT / "scripts" / "protect-master.sh").read_text()

    assert "Documentation" not in protection


def test_the_prompt_names_what_the_agent_may_not_write():
    prompt = (ROOT / ".github" / "prompts" / "document.md").read_text()

    assert "docs/adr/" in prompt and "GLOSSARY.md" in prompt
