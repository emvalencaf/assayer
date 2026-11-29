"""The publish and release check workflows: what starts them and what stands before the upload."""

import runpy
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[2]


def workflow(name="publish.yml"):
    loaded = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text())
    # YAML 1.1 reads the key `on` as the boolean true
    loaded["on"] = loaded.pop(True)
    return loaded


def jobs():
    return workflow()["jobs"]


def runs(job):
    return [step.get("run", step.get("uses", "")) for step in jobs()[job]["steps"]]


def position(job, text):
    (found,) = [index for index, run in enumerate(runs(job)) if text in run]
    return found


def test_it_starts_on_a_merge_into_master_and_on_a_version_tag():
    assert workflow()["on"] == {"push": {"branches": ["master"], "tags": ["v*"]}}


def test_older_runs_are_cancelled_before_anything_else_is_decided():
    assert position("plan", "release.py supersede") < position("plan", "release.py plan")
    assert "concurrency" not in workflow()
    assert all("concurrency" not in job for job in jobs().values())


def test_nothing_is_checked_or_built_unless_there_is_a_release():
    for name in ("test", "build"):
        assert jobs()[name]["needs"] == "plan"
        assert jobs()[name]["if"] == "needs.plan.outputs.mode != 'none'"


def test_the_checks_come_before_the_upload():
    publish = jobs()["publish"]

    assert publish["needs"] == ["plan", "test", "build"]
    # without a status function, a failed or skipped need skips the job
    assert publish["if"] == "needs.plan.outputs.mode == 'publish'"
    assert "pytest" in " ".join(runs("test"))
    assert position("build", "uv build") < position("build", "import assayer")
    assert position("build", "import assayer") < position("build", "upload-artifact")


def test_only_the_upload_waits_for_approval_and_holds_the_pypi_identity():
    assert [name for name, job in jobs().items() if "environment" in job] == ["publish"]
    assert jobs()["publish"]["environment"] == "pypi"
    holders = [name for name, job in jobs().items() if "id-token" in job.get("permissions", {})]
    assert holders == ["publish"]
    assert position("publish", "release.py upload-check") < position("publish", "pypi-publish")
    (upload,) = [s for s in jobs()["publish"]["steps"] if "pypi-publish" in s.get("uses", "")]
    assert upload["if"] == "steps.check.outputs.upload == 'true'"


def test_the_tag_and_release_follow_an_accepted_upload_or_complete_an_earlier_one():
    release = jobs()["github-release"]

    assert release["needs"] == ["plan", "test", "build", "publish"]
    assert " ".join(release["if"].split()) == (
        "!cancelled() && needs.test.result == 'success' && needs.build.result == 'success' "
        "&& (needs.publish.result == 'success' || "
        "(needs.plan.outputs.mode == 'complete' && needs.publish.result == 'skipped'))"
    )
    writers = [
        name
        for name, job in jobs().items()
        if job.get("permissions", {}).get("contents") == "write"
    ]
    assert writers == ["github-release"]
    assert "pypi-publish" not in " ".join(runs("github-release"))


def test_the_job_names_are_those_a_newer_run_looks_for(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    publishing = runpy.run_path(str(ROOT / "scripts" / "release.py"))["PUBLISHING"]

    assert publishing == (jobs()["publish"]["name"], jobs()["github-release"]["name"])


def test_the_pull_request_into_master_is_checked():
    check = workflow("release-check.yml")

    assert check["on"] == {"pull_request": {"branches": ["master"]}}
    assert check["permissions"] == {"contents": "read", "pull-requests": "write"}
    # every branch of this repository; a fork's token cannot comment
    assert " ".join(check["jobs"]["release-check"]["if"].split()) == (
        "github.event.pull_request.head.repo.full_name == github.repository"
    )
    steps = check["jobs"]["release-check"]["steps"]
    assert steps[0]["with"]["fetch-depth"] == 0
    assert "release.py pull-request" in steps[-1]["run"]


def test_the_warning_is_not_a_required_check():
    assert "Release check" not in (ROOT / "scripts" / "protect-master.sh").read_text()
