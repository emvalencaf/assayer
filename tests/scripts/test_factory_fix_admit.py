"""Which labelled pull requests the factory fixes, and what it does with their labels."""

import pytest

from tests.scripts.factory_fakes import REPO, ROOT_PATH, Runner, issue

FIX = "ai-sdlc:fix-review"
IN_PROGRESS = "ai-sdlc:in-progress"
PULL = f"{ROOT_PATH}/pulls/12"
LABELS = f"{ROOT_PATH}/issues/12/labels"
HELD = f"{ROOT_PATH}/issues?labels=ai-sdlc%3Ain-progress&state=all&per_page=100"
COMMENTS = f"{ROOT_PATH}/issues/12/comments?per_page=100"
INLINE = f"{ROOT_PATH}/pulls/12/comments?per_page=100"
REVIEWS = f"{ROOT_PATH}/pulls/12/reviews?per_page=100"
REVIEW = {"user": {"login": "github-actions[bot]"}, "body": "## Automated review of abc\n\nx"}


def pull(branch="feat/factory-spec-7", repo=REPO, state="open", labels=(FIX,)):
    return {
        "number": 12,
        "state": state,
        "head": {"ref": branch, "repo": {"full_name": repo}},
        "labels": [{"name": name} for name in labels],
    }


@pytest.fixture
def run(tmp_path):
    runner = Runner(tmp_path)
    runner.data[PULL] = pull()
    runner.data[HELD] = [issue(12)]
    runner.data[COMMENTS] = [REVIEW]
    runner.data[INLINE] = []
    runner.data[REVIEWS] = []
    return runner


def admit(run, **people):
    people = {"sender": "owner", "actor": "owner", "triggering-actor": "owner"} | people
    flags = [part for name, value in people.items() for part in (f"--{name}", value)]
    run("factory_admit", "admit-fix", "--repo", REPO, "--number", 12, "--owner", "owner", *flags)
    return run.outputs()


def removed(label):
    return ["DELETE", f"{LABELS}/{label.replace(':', '%3A')}", {}]


def test_a_reviewed_factory_pull_request_is_taken_without_a_comment(run):
    assert admit(run) == {"admitted": "true", "spec": "7"}

    assert run.writes() == [["POST", LABELS, {"labels[]": IN_PROGRESS}], removed(FIX)]


@pytest.mark.parametrize(
    "path, said",
    [
        (COMMENTS, {"user": {"login": "owner"}, "body": "Rename it"}),
        (INLINE, {"user": {"login": "owner"}, "body": "Here"}),
        (REVIEWS, {"user": {"login": "owner"}, "body": "Overall"}),
    ],
)
def test_an_instruction_of_the_maintainer_is_enough_without_a_review(run, path, said):
    run.data[COMMENTS] = []
    run.data[path] = [said]

    assert admit(run)["admitted"] == "true"


@pytest.mark.parametrize(
    "found, people, reason",
    [
        (pull(), {"sender": "other"}, "only the maintainer"),
        (pull(), {"triggering-actor": "other"}, "only the maintainer"),
        (pull(branch="feat/x"), {}, "not a pull request of the factory"),
        (pull(branch="feat/factory-spec-7-more"), {}, "not a pull request of the factory"),
        (pull(repo="fork/repo"), {}, "not a pull request of the factory"),
        (pull(state="closed"), {}, "not open"),
        (pull(labels=(FIX, IN_PROGRESS)), {}, "already"),
    ],
)
def test_a_pull_request_that_does_not_qualify_loses_the_label_and_says_why(
    run, found, people, reason
):
    run.data[PULL] = found

    assert admit(run, **people) == {"admitted": "false"}

    assert [call for call in run.writes() if "/labels" in call[1]] == [removed(FIX)]
    (comment,) = run.comments(12)
    assert comment.startswith("@owner") and reason in comment


def test_with_neither_a_review_nor_an_instruction_there_is_nothing_to_do(run):
    run.data[COMMENTS] = [
        {"user": {"login": "stranger"}, "body": "## Automated review of abc"},
        {"user": {"login": "github-actions[bot]"}, "body": "Nothing was published"},
    ]
    run.data[REVIEWS] = [{"user": {"login": "owner"}, "body": ""}]

    assert admit(run) == {"admitted": "false"}
    assert "neither a review" in run.comments(12)[0]


def test_a_third_factory_run_is_refused_whatever_kind_the_others_are(run):
    run.data[HELD] = [issue(12), issue(3), issue(15)]

    assert admit(run) == {"admitted": "false"}
    assert removed(IN_PROGRESS) in run.writes()
    assert "#3, #15" in run.comments(12)[0]


@pytest.mark.parametrize("result, comments", [("success", 0), ("failure", 1), ("cancelled", 1)])
def test_the_end_of_a_run_frees_the_pull_request_and_tells_the_spec_of_a_failure(
    run, result, comments
):
    run(
        "factory_admit",
        "finish-fix",
        *("--repo", REPO, "--number", 12, "--spec", 7, "--owner", "owner"),
        *("--result", result, "--run-url", "https://run"),
    )

    assert removed(IN_PROGRESS) in run.writes()
    assert run.comments(12) == []
    assert len(run.comments(7)) == comments
    assert all("@owner" in body and "https://run" in body for body in run.comments(7))
