"""What merging the factory's pull request closes."""

import pytest

from tests.scripts.factory_fakes import REPO, ROOT_PATH, Runner, issue

SUB_ISSUES = f"{ROOT_PATH}/issues/7/sub_issues?per_page=100"


@pytest.fixture
def run(tmp_path):
    return Runner(tmp_path)


def close(run, tickets, complete="false", branch="feat/factory-spec-7"):
    body = f"Text\n\n<!-- factory-delivered tickets={tickets} complete={complete} -->\n"
    run(
        "factory_close",
        *("--repo", REPO, "--pr", 12, "--branch", branch),
        env={"PR_BODY": body},
    )
    return [int(call[1].rsplit("/", 1)[1]) for call in run.writes() if call[0] == "PATCH"]


def test_the_delivered_tickets_are_closed_and_the_spec_stays_with_one_left(run):
    run.data[SUB_ISSUES] = [issue(8), issue(9), issue(10, state="closed")]

    assert close(run, "8,10,99") == [8]
    (patch,) = [call for call in run.writes() if call[0] == "PATCH"]
    assert patch[2] == {"state": "closed", "state_reason": "completed"}


@pytest.mark.parametrize("other", [issue(9, state="closed"), issue(9, ("wontfix",))])
def test_the_spec_is_closed_when_no_ticket_is_left(run, other):
    run.data[SUB_ISSUES] = [issue(8), other]

    assert close(run, "8") == [8, 7]


@pytest.mark.parametrize("complete, closed", [("true", [7]), ("false", [])])
def test_a_spec_without_tickets_is_closed_only_when_complete(run, complete, closed):
    run.data[SUB_ISSUES] = []

    assert close(run, "", complete) == closed


def test_another_branch_closes_nothing(run):
    assert close(run, "8", "true", branch="feat/something") == []
