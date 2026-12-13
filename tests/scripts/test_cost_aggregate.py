"""Aggregating classified rows for the cost dashboard. All fixtures are synthetic."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))

import cost_aggregate


def row(cost=None, seconds=None, issue=None, **given):
    base = {
        "source": "local",
        "session_id": "s",
        "run_id": None,
        "task": None,
        "skill": None,
        "command": None,
        "nested": False,
        "issue": issue,
        "pull": None,
        "cost_nanousd": cost,
        "active_seconds": seconds,
    }
    return base | given


def issue(parent=None, state="CLOSED", reason="COMPLETED", **given):
    base = {
        "title": "t",
        "state": state,
        "stateReason": reason,
        "createdAt": "2030-01-01T00:00:00Z",
        "closedAt": None,
        "parent": parent,
        "labelled": [],
    }
    return base | given


def test_a_total_adds_what_is_known_and_counts_what_is_not():
    found = cost_aggregate.total([row(5, 60.0), row(None, None), row(7, 30.0)])

    assert (found.cost, found.seconds, found.rows) == (12, 90.0, 3)
    assert (found.unknown_cost, found.unknown_seconds) == (1, 1)


def test_a_total_of_only_unknown_values_is_unknown_and_not_zero():
    found = cost_aggregate.total([row()])

    assert (found.cost, found.seconds) == (None, None)


def test_sub_issues_roll_up_into_their_top_level_parent():
    issues = {"1": issue(), "2": issue(parent=1), "3": issue(parent=2), "4": issue()}
    rows = [row(1, issue=1), row(2, issue=2), row(4, issue=3), row(8, issue=4), row(16)]

    found = {entry.number: entry for entry in cost_aggregate.by_issue(rows, issues)}

    assert set(found) == {1, 4}
    assert (found[1].total.cost, found[1].own.cost) == (7, 1)
    assert [(child.number, child.total.cost) for child in found[1].children] == [(2, 6)]
    assert [child.number for child in found[1].children[0].children] == [3]


def test_delivered_means_closed_as_completed():
    assert cost_aggregate.delivered(issue())
    assert not cost_aggregate.delivered(issue(reason="NOT_PLANNED"))
    assert not cost_aggregate.delivered(issue(state="OPEN", reason=None))


def test_the_median_covers_delivered_top_level_issues_and_counts_those_left_out():
    issues = {
        "1": issue(),
        "2": issue(),
        "3": issue(),
        "4": issue(state="OPEN", reason=None),
        "5": issue(parent=1),
        "6": issue(),
        "7": issue(),
    }
    rows = [
        row(10, 1.0, issue=1),
        row(30, 3.0, issue=2),
        row(50, 5.0, issue=3),
        row(1000, 100.0, issue=4),
        row(2, 1.0, issue=5),
        row(None, None, issue=6),
    ]

    cost, seconds = cost_aggregate.delivered_medians(cost_aggregate.by_issue(rows, issues), issues)

    # 12, 30 and 50; issue 6 has nothing known and issue 7 has no row
    assert (cost.median, cost.left_out, cost.values) == (30, 2, [(1, 12), (2, 30), (3, 50)])
    assert (seconds.median, seconds.left_out) == (3.0, 2)


def day(number):
    return f"2030-01-{number:02d}T00:00:00Z"


def ready(number):
    return [{"label": "ready-for-agent", "added": True, "at": day(number)}]


def pull(closes=(), state="MERGED", created=3, merged=6, branch="feat/x"):
    return {
        "headRefName": branch,
        "state": state,
        "closes": list(closes),
        "createdAt": day(created),
        "mergedAt": day(merged) if merged else None,
    }


def test_each_stage_has_a_median_in_days_and_counts_the_issues_it_left_out():
    issues = {
        "1": issue(labelled=ready(2)),
        "2": issue(labelled=ready(4)),
        "3": issue(),
        "4": issue(state="OPEN", reason=None, labelled=ready(2)),
    }
    pulls = {
        "10": pull(closes=[1], created=3, merged=6),
        "11": pull(closes=[2], created=5, merged=None, state="CLOSED"),
        # a release into master is not the pull request that delivered the issue
        "12": pull(closes=[1], created=1, merged=20, branch="development"),
    }

    found = dict(cost_aggregate.stage_days([], {"issues": issues, "pulls": pulls}))

    to_ready = found["created to ready"]
    assert (to_ready.median, to_ready.values, to_ready.left_out) == (2.0, [(1, 1.0), (2, 3.0)], 1)
    opened = found["ready to pull request opened"]
    assert (opened.values, opened.left_out) == ([(1, 1.0), (2, 1.0)], 1)
    merged = found["pull request opened to merged"]
    assert (merged.values, merged.left_out) == ([(1, 3.0)], 2)


def test_the_pull_request_of_a_sub_issue_serves_its_parent_and_a_negative_stage_is_left_out():
    issues = {"1": issue(labelled=ready(5)), "2": issue(parent=1)}

    found = dict(
        cost_aggregate.stage_days([], {"issues": issues, "pulls": {"9": pull(closes=[2])}})
    )

    assert found["pull request opened to merged"].values == [(1, 3.0)]
    opened = found["ready to pull request opened"]
    assert (opened.values, opened.left_out) == ([], 1)


def test_an_issue_with_more_than_one_implement_session_is_repeated():
    factory = {"source": "factory", "task": "implement"}
    rows = [
        row(1, issue=1, session_id="a", skill="implement"),
        row(2, issue=1, session_id="a", skill="implement"),
        row(4, issue=1, session_id="b", run_id="7", **factory),
        row(8, issue=2, session_id="c", skill="plugin:implement"),
        row(16, issue=1, session_id="d", skill="tdd"),
    ]

    ((number, sessions, spent),) = cost_aggregate.repeated_implements(rows)

    assert (number, sessions, spent.cost) == (1, 2, 7)


def test_an_implement_run_with_no_pull_request_is_listed():
    run = {"source": "factory", "task": "implement"}
    rows = [
        row(1, run_id="7", issue=1, **run),
        row(2, run_id="8", **run),
        row(4, run_id="8", pull=3, **run),
        row(8, run_id="9", source="factory", task="review"),
    ]

    ((run_id, spent),) = cost_aggregate.runs_without_pull(rows)

    assert (run_id, spent.cost) == ("7", 1)


def test_pull_requests_closed_without_merge_are_listed_with_what_they_cost():
    pulls = {
        "3": pull(state="CLOSED", merged=None),
        "4": pull(),
        "5": pull(state="OPEN", merged=None),
    }

    ((number, spent),) = cost_aggregate.closed_unmerged([row(5, pull=3), row(9, pull=4)], pulls)

    assert (number, spent.cost) == (3, 5)


def test_a_run_whose_link_cannot_be_known_is_unknown_and_not_waste():
    run = {"source": "factory", "task": "implement"}
    rows = [row(1, run_id="7", **run), row(2, run_id="8", issue=1, **run)]

    assert [run_id for run_id, _ in cost_aggregate.runs_without_pull(rows)] == ["8"]
    assert [run_id for run_id, _ in cost_aggregate.runs_of_unknown_link(rows)] == ["7"]
