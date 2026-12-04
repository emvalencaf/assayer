"""The factory's GitHub App: whom the workflows trust, and where its credential reaches."""

import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
APP = "assayer-factory[bot]"
OWNER = "owner"
BRANCH = "feat/factory-spec-7"
# the pinned actions/create-github-app-token, v3.4.0
TOKEN_ACTION = "actions/create-github-app-token@f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc"
# the publishing steps that act as the App, by workflow
PUBLISHERS = {
    "implement-session.yml": ["deliver", "ready"],
    "fix-review-session.yml": ["deliver"],
    "document.yml": ["push"],
}
REVIEWS = (("review.yml", "review"), ("prompt-review.yml", "prompt-review"))


def jobs(name):
    return yaml.safe_load((WORKFLOWS / name).read_text())["jobs"]


def step_id(step):
    return step.get("id", step.get("name"))


def holders(text):
    return [
        (path.name, job_id, step_id(step))
        for path in sorted(WORKFLOWS.glob("*.yml"))
        for job_id, job in jobs(path.name).items()
        for step in job.get("steps", [])
        if text in str(step)
    ]


def runs(name, job, **event):
    """The job's condition, evaluated on a pull request event."""
    values = {
        "github.event.pull_request.head.repo.full_name": "owner/assayer",
        "github.repository": "owner/assayer",
        "github.repository_owner": OWNER,
        "github.event.pull_request.user.login": event.get("author", APP),
        "github.actor": event.get("actor", APP),
        "github.triggering_actor": event.get("triggering", event.get("actor", APP)),
        "github.event.pull_request.draft": event.get("draft", False),
        "github.event.pull_request.merged": True,
        "github.head_ref": event.get("branch", BRANCH),
        "github.event.pull_request.head.ref": event.get("branch", BRANCH),
    }
    if "repository" in event:
        values["github.event.pull_request.head.repo.full_name"] = event["repository"]
    condition = jobs(name)[job]["if"]
    condition = re.sub(r"github\.[\w.]+", lambda found: repr(values[found[0]]), condition)
    condition = condition.replace("&&", " and ").replace("||", " or ")
    condition = re.sub(r"!(?!=)", " not ", condition)
    starts = {"startsWith": lambda text, prefix: text.startswith(prefix)}
    return eval(f"({condition})", {"__builtins__": {}}, starts)


@pytest.mark.parametrize("name, job", [*REVIEWS, ("implement-close.yml", "close")])
@pytest.mark.parametrize(
    "event, trusted",
    [
        ({}, True),
        ({"actor": OWNER}, True),
        ({"author": OWNER, "actor": OWNER}, True),
        ({"author": "other", "actor": OWNER}, False),
        ({"author": "dependabot[bot]"}, False),
        ({"branch": "feat/other"}, False),
        ({"repository": "fork/assayer"}, False),
    ],
)
def test_the_pull_request_is_the_maintainers_or_the_apps(name, job, event, trusted):
    assert runs(name, job, **event) is trusted


@pytest.mark.parametrize("name, job", REVIEWS)
@pytest.mark.parametrize(
    "event, trusted",
    [
        ({"actor": APP, "triggering": OWNER}, True),
        ({"actor": "other"}, False),
        ({"triggering": "other"}, False),
        ({"actor": "other[bot]"}, False),
        ({"draft": True}, False),
    ],
)
def test_a_review_is_started_only_by_the_maintainer_or_the_app(name, job, event, trusted):
    assert runs(name, job, **event) is trusted


@pytest.mark.parametrize("name, job", REVIEWS)
def test_each_review_allows_the_app_by_name_and_keeps_the_restriction(name, job):
    (agent,) = [step for step in jobs(name)[job]["steps"] if step.get("id") == "agent"]

    assert agent["with"]["allowed_bots"] == "assayer-factory"
    assert "restrict_untrusted_prs" not in agent["with"]


def test_the_restriction_is_lifted_only_for_the_fix_review():
    assert holders("restrict_untrusted_prs") == [("fix-review-session.yml", "agent", "agent")]


def test_the_private_key_reaches_only_the_token_step_of_each_publishing_job():
    assert holders("FACTORY_APP_PRIVATE_KEY") == [
        (name, "publish", "app") for name in sorted(PUBLISHERS)
    ]
    for path in WORKFLOWS.glob("*.yml"):
        assert path.read_text().count("FACTORY_APP_PRIVATE_KEY") == (path.name in PUBLISHERS)


@pytest.mark.parametrize("name", PUBLISHERS)
def test_the_token_is_narrowed_and_generated_once(name):
    (step,) = [s for s in jobs(name)["publish"]["steps"] if s.get("id") == "app"]

    assert step["uses"] == TOKEN_ACTION
    assert step["with"] == {
        "client-id": "${{ vars.FACTORY_APP_CLIENT_ID }}",
        "private-key": "${{ secrets.FACTORY_APP_PRIVATE_KEY }}",
        "repositories": "${{ github.event.repository.name }}",
        "permission-contents": "write",
        "permission-pull-requests": "write",
    }


def test_only_the_publishing_steps_use_the_apps_token():
    assert holders("steps.app.outputs.token") == [
        (name, "publish", step) for name in sorted(PUBLISHERS) for step in PUBLISHERS[name]
    ]


@pytest.mark.parametrize("name", ["implement-session.yml", "fix-review-session.yml"])
def test_the_session_commits_as_the_apps_bot(name):
    steps = {step_id(s): s for s in jobs(name)["agent"]["steps"]}

    assert steps["agent"]["with"]["bot_name"] == APP
    assert steps["agent"]["with"]["bot_id"] == "${{ steps.bot.outputs.id }}"
    assert "assayer-factory%5Bbot%5D" in steps["bot"]["run"]
    assert steps["bot"]["env"] == {"GH_TOKEN": "${{ github.token }}"}


def test_the_documentation_commit_is_authored_by_the_apps_bot():
    steps = {step_id(s): s for s in jobs("document.yml")["agent"]["steps"]}

    assert "assayer-factory%5Bbot%5D" in steps["bot"]["run"]
    assert steps["pack"]["env"] == {"BOT_ID": "${{ steps.bot.outputs.id }}"}
    assert f'--author-name "{APP}"' in steps["pack"]["run"]
    assert f'--author-email "${{BOT_ID}}+{APP}@users.noreply.github.com"' in steps["pack"]["run"]


def test_nothing_refers_to_the_personal_token():
    old = "FACTORY_" + "TOKEN"
    found = subprocess.run(
        ["git", "grep", "-l", old, "--", ".github", "scripts", "tests"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    ).stdout.split()

    # the wizard names it to have the maintainer delete it
    assert [name for name in found if name != "scripts/setup-factory-app.sh"] == []
