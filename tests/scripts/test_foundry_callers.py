"""The workflows that call the software foundry: one tag, and only what the foundry declares."""

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[2]
CALLERS = {
    "review.yml": "review",
    "prompt-review.yml": "prompt-review",
    "document.yml": "document",
    "implement.yml": "implement-run",
    "implement-close.yml": "implement-close",
    "fix-review.yml": "fix-review",
}
FOUNDRY = "emvalencaf/software-foundry-workflows/.github/workflows"


def caller(name):
    (job,) = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text())["jobs"].values()
    return job


@pytest.mark.parametrize("name, task", CALLERS.items())
def test_it_calls_the_task_of_the_foundry_at_the_tag_it_passes_on(name, task):
    job = caller(name)
    path, _, ref = job["uses"].partition("@")

    assert path == f"{FOUNDRY}/{task}.yml"
    assert job["with"]["foundry-ref"] == ref


def test_every_caller_pins_the_same_tag():
    assert len({caller(name)["uses"].partition("@")[2] for name in CALLERS}) == 1


@pytest.mark.parametrize("name", CALLERS)
def test_it_passes_only_secrets_the_foundry_task_declares(name):
    declared = {
        "review.yml": {"CLAUDE_CODE_OAUTH_TOKEN", "FACTORY_RUNS_DEPLOY_KEY", "FOUNDRY_READ_TOKEN"},
        "implement-close.yml": {"FOUNDRY_READ_TOKEN"},
    }
    job = caller(name)
    if name in declared:
        assert set(job["secrets"]) == declared[name]
    # the key of the App never goes to a task that does not publish
    if name in ("review.yml", "prompt-review.yml", "implement-close.yml"):
        assert "FACTORY_APP_PRIVATE_KEY" not in job["secrets"]


def test_the_launcher_stays_on_the_default_branch_for_issue_events():
    launcher = yaml.safe_load((ROOT / ".github" / "workflows" / "implement.yml").read_text())
    assert launcher[True] == {"issues": {"types": ["labeled"]}}
    assert launcher["permissions"] == {}


def test_the_implement_task_declares_a_check():
    assert "pytest" in caller("implement.yml")["with"]["check-command"]


def test_the_certificate_that_seals_transcripts_is_a_certificate():
    text = (ROOT / ".github" / "transcript-key.pem").read_text()
    assert text.startswith("-----BEGIN CERTIFICATE-----")
    assert "PRIVATE KEY" not in text
