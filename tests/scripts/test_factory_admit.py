"""Which labelled issues the factory takes, and what it does with its labels."""

import pytest

from tests.scripts.factory_fakes import REPO, ROOT_PATH, Runner, issue

IMPLEMENT = "ai-sdlc:implement"
IN_PROGRESS = "ai-sdlc:in-progress"
READY = ("spec", "ready-for-agent", IMPLEMENT)
LABELS = f"{ROOT_PATH}/issues/7/labels"
HELD = f"{ROOT_PATH}/issues?labels=ai-sdlc%3Ain-progress&state=all&per_page=100"


@pytest.fixture
def run(tmp_path):
    runner = Runner(tmp_path)
    runner.data[f"{ROOT_PATH}/issues/7"] = issue(7, READY)
    runner.data[f"{ROOT_PATH}/issues/7/sub_issues?per_page=100"] = []
    runner.data[HELD] = [issue(7)]
    return runner


def admit(run, **people):
    people = {"sender": "owner", "actor": "owner", "triggering-actor": "owner"} | people
    flags = [part for name, value in people.items() for part in (f"--{name}", value)]
    run("factory_admit", "admit", "--repo", REPO, "--number", 7, "--owner", "owner", *flags)
    return run.outputs().get("admitted")


def removed(label):
    return ["DELETE", f"{LABELS}/{label.replace(':', '%3A')}", {}]


def test_a_ready_spec_of_the_maintainer_is_taken(run):
    assert admit(run) == "true"

    writes = run.writes()
    assert writes[:2] == [["POST", LABELS, {"labels[]": IN_PROGRESS}], removed(IMPLEMENT)]
    (comment,) = run.comments(7)
    assert "`factory-implement`" in comment


def test_the_start_comment_names_the_skill_of_a_spec_with_sub_issues(run):
    run.data[f"{ROOT_PATH}/issues/7/sub_issues?per_page=100"] = [issue(8)]

    admit(run)

    assert "`factory-implement-spec`" in run.comments(7)[0]


def test_an_issue_without_spec_is_taken(run):
    run.data[f"{ROOT_PATH}/issues/7"] = issue(7, ("ready-for-agent", IMPLEMENT))

    assert admit(run) == "true"


@pytest.mark.parametrize(
    "found, people, reason",
    [
        (issue(7, READY, author="other"), {}, "not written by the maintainer"),
        (issue(7, ("spec", IMPLEMENT)), {}, "`ready-for-agent`"),
        (issue(7, READY), {"sender": "other"}, "only the maintainer"),
        (issue(7, READY), {"triggering-actor": "other"}, "only the maintainer"),
        (issue(7, (*READY, IN_PROGRESS)), {}, "already"),
        (issue(7, (*READY, "local-only")), {}, "`local-only`"),
        (issue(7, READY) | {"parent_issue_url": f"{ROOT_PATH}/issues/3"}, {}, "sub-issue of #3"),
    ],
)
def test_an_issue_that_does_not_qualify_loses_the_label_and_is_told_why(run, found, people, reason):
    run.data[f"{ROOT_PATH}/issues/7"] = found

    assert admit(run, **people) == "false"

    changes = [call for call in run.writes() if "/labels" in call[1]]
    assert changes == [removed(IMPLEMENT)]
    assert reason in run.comments(7)[0]


def test_a_second_spec_waits_and_is_told_so(run):
    run.data[HELD] = [issue(7), issue(3)]

    assert admit(run) == "true"
    assert "waits" in run.comments(7)[0]


def test_a_third_spec_is_refused_without_keeping_in_progress(run):
    run.data[HELD] = [issue(7), issue(3), issue(5)]

    assert admit(run) == "false"
    assert removed(IN_PROGRESS) in run.writes()
    assert "one waiting" in run.comments(7)[0]
    # a label left behind holds its place until the maintainer removes it
    assert "#3, #5" in run.comments(7)[0]


@pytest.mark.parametrize("result, comments", [("success", 0), ("failure", 1), ("cancelled", 1)])
def test_the_end_of_a_run_frees_the_spec_and_reports_a_failure(run, result, comments):
    run(
        "factory_admit",
        "finish",
        *("--repo", REPO, "--number", 7, "--owner", "owner"),
        *("--result", result, "--run-url", "https://run"),
    )

    assert removed(IN_PROGRESS) in run.writes()
    assert len(run.comments(7)) == comments
    assert all("@owner" in body and "https://run" in body for body in run.comments(7))


def test_a_failure_during_admission_does_not_leave_the_spec_taken(run):
    run.data[HELD] = "error"

    done = run(
        "factory_admit",
        "admit",
        *("--repo", REPO, "--number", 7, "--owner", "owner", "--sender", "owner"),
        *("--actor", "owner", "--triggering-actor", "owner"),
        check=False,
    )

    assert done.returncode != 0
    assert removed(IN_PROGRESS) in run.writes()
