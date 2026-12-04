"""The jobs that save the transcript of an agent with a shell: who holds which key."""

import json
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[2]
SESSIONS = {"implement-session.yml": "implement", "fix-review-session.yml": "fix-review"}
DEPLOY_KEY = "secrets.ASSAYER_RUNS_DEPLOY_KEY"
PRIVATE_KEY = "secrets.ASSAYER_RUNS_TRANSCRIPT_KEY"
CERTIFICATE = ".github/transcript-key.pem"
RTK_SHA256 = "e24a74d05cc66fe7e4eaa31421198314bbb68ad434570141808c58ee2bf4035a"


def jobs(name):
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text())["jobs"]


def steps(name, job):
    return {s.get("id", s.get("name")): s for s in jobs(name)[job]["steps"]}


def holders(name, secret):
    return [
        (job_id, step.get("id", step.get("name")))
        for job_id, job in jobs(name).items()
        for step in job["steps"]
        if secret in str(step)
    ]


@pytest.mark.parametrize("name", SESSIONS)
def test_the_agent_job_receives_neither_the_deploy_key_nor_the_private_key(name):
    assert "ASSAYER_RUNS" not in str(jobs(name)["agent"])
    assert holders(name, PRIVATE_KEY) == [("save", "Open the transcript")]
    assert holders(name, DEPLOY_KEY) == [
        ("save", "Save the transcript"),
        ("publish", "Record what the check found"),
    ]


@pytest.mark.parametrize("name", SESSIONS)
def test_the_transcript_is_sealed_from_a_restored_checkout_even_after_a_failure(name):
    agent = steps(name, "agent")

    assert list(agent)[-3:] == ["Restore the checkout", "seal", "Hand the transcript over"]
    assert agent["Restore the checkout"]["if"] == agent["seal"]["if"]
    assert agent["seal"]["if"] == "always() && steps.agent.outcome != 'skipped'"
    for read in (CERTIFICATE, "findings.json", "claude-execution-output.json", "rtk-gain.json"):
        assert read in agent["seal"]["run"]
    handed = agent["Hand the transcript over"]
    assert handed["if"] == "always() && steps.seal.outcome == 'success'"
    assert handed["with"]["path"] == "${{ runner.temp }}/sealed"
    assert handed["with"]["if-no-files-found"] == "error"
    assert handed["with"]["name"] == "agent-transcript-${{ github.run_attempt }}"
    assert jobs(name)["agent"]["outputs"]["attempt"] == "${{ github.run_attempt }}"
    fetched = steps(name, "save")["Fetch the sealed transcript"]["with"]["name"]
    assert fetched == "agent-transcript-${{ needs.agent.outputs.attempt }}"


@pytest.mark.parametrize("name", SESSIONS)
def test_only_the_package_and_the_sealed_transcript_leave_the_agent_job(name):
    uploads = [
        s["with"]["path"]
        for s in jobs(name)["agent"]["steps"]
        if s.get("uses", "").startswith("actions/upload-artifact@")
    ]

    assert uploads == ["${{ runner.temp }}/package", "${{ runner.temp }}/sealed"]


@pytest.mark.parametrize(("name", "task"), SESSIONS.items())
def test_a_clean_job_saves_whenever_the_agent_may_have_run(name, task):
    save = jobs(name)["save"]

    assert save["needs"] == ["prepare", "agent"]
    assert save["if"] == (
        "always() && needs.agent.result != 'skipped' && needs.agent.outputs.outcome != 'skipped'"
    )
    assert save["permissions"] == {"contents": "read"}
    assert "claude" not in str(save)
    # no step is conditional, so a transcript that is not there fails the run
    assert not any("if" in s or "continue-on-error" in s for s in save["steps"])
    saved = steps(name, "save")["Save the transcript"]
    assert saved["uses"] == "./.github/actions/save-transcript"
    assert saved["with"]["task"] == task
    for key in ("projects", "execution-file", "findings", "rtk-gain"):
        assert saved["with"][key].startswith("${{ runner.temp }}/transcript/")


@pytest.mark.parametrize("name", SESSIONS)
def test_the_agent_gets_a_pinned_rtk_checked_before_it_is_unpacked(name):
    agent = steps(name, "agent")
    install = agent["Install RTK"]
    script = install["run"]

    assert list(agent).index("Install RTK") < list(agent).index("agent")
    assert install["env"] == {"RTK_VERSION": "1.3.0", "RTK_SHA256": RTK_SHA256}
    assert "releases/download/v$RTK_VERSION/rtk-oss-x86_64-unknown-linux-musl.tar.gz" in script
    assert script.startswith("set -euo pipefail")
    assert script.index("sha256sum --check") < script.index("tar -x")
    assert "GITHUB_PATH" in script


@pytest.mark.parametrize("name", SESSIONS)
def test_the_shell_commands_of_the_agent_go_through_rtk_without_telemetry(name):
    settings = json.loads(steps(name, "agent")["agent"]["with"]["settings"])

    (hook,) = settings["hooks"]["PreToolUse"]
    assert hook == {"matcher": "Bash", "hooks": [{"type": "command", "command": "rtk hook claude"}]}
    assert jobs(name)["agent"]["env"]["RTK_TELEMETRY_DISABLED"] == "1"


@pytest.mark.parametrize("name", SESSIONS)
def test_only_the_rtk_summary_is_recorded_even_after_a_failure(name):
    agent = steps(name, "agent")
    recorded = agent["Record what RTK saved"]

    assert list(agent).index("agent") < list(agent).index("Record what RTK saved")
    assert recorded["if"] == "always() && steps.agent.outcome != 'skipped'"
    assert recorded["continue-on-error"] is True
    assert 'rtk gain --format json > "$RUNNER_TEMP/rtk-gain.json"' in recorded["run"]
    assert "--history" not in str(jobs(name))


def test_the_action_hands_the_rtk_summary_to_the_script():
    action = yaml.safe_load((ROOT / ".github/actions/save-transcript/action.yml").read_text())
    (step,) = action["runs"]["steps"]

    assert action["inputs"]["rtk-gain"]["default"] == ""
    assert step["env"]["RTK_GAIN"] == "${{ inputs.rtk-gain }}"
    assert '--rtk-gain "$RTK_GAIN"' in step["run"]


def test_the_action_reads_the_projects_folder_it_is_given():
    action = yaml.safe_load((ROOT / ".github/actions/save-transcript/action.yml").read_text())
    (step,) = action["runs"]["steps"]

    assert step["env"]["PROJECTS"] == "${{ inputs.projects }}"
    assert '--projects "$PROJECTS"' in step["run"]


def test_the_committed_public_key_is_a_certificate_and_no_private_key():
    text = (ROOT / CERTIFICATE).read_text()

    assert text.startswith("-----BEGIN CERTIFICATE-----")
    assert "PRIVATE KEY" not in text
