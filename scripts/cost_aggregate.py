"""Aggregate classified rows into the figures of the cost dashboard.

A sum adds only what is known and counts what is not: nothing is estimated.
"""

import sys
from itertools import pairwise
from pathlib import Path
from statistics import median
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).parent))

from cost_classify import TRUNKS, ready_at
from cost_rows import parse_moment, skill_name

STAGES = ("created to ready", "ready to pull request opened", "pull request opened to merged")


class Total(NamedTuple):
    """The sum of some rows; ``cost`` and ``seconds`` are None when no row knows them."""

    rows: int
    cost: int | None
    seconds: float | None
    unknown_cost: int
    unknown_seconds: int


class Issue(NamedTuple):
    """An issue with its rows: ``total`` includes the sub-issues, ``own`` does not."""

    number: int
    total: Total
    own: Total
    children: list
    rows: list


class Median(NamedTuple):
    """A median over ``(issue, value)`` pairs, with the number of issues that had no value."""

    median: float | None
    values: list
    left_out: int


def _known(values):
    found = [value for value in values if value is not None]
    return (sum(found) if found else None), len(values) - len(found)


def total(rows):
    cost, unknown_cost = _known([row["cost_nanousd"] for row in rows])
    seconds, unknown_seconds = _known([row["active_seconds"] for row in rows])
    return Total(len(rows), cost, seconds, unknown_cost, unknown_seconds)


def _chain(number, issues):
    """The issue and its ancestors, nearest first; a cycle of parents ends the chain."""
    chain = [number]
    while (parent := issues.get(str(chain[-1]), {}).get("parent")) and parent not in chain:
        chain.append(parent)
    return chain


def by_issue(rows, issues):
    """The top-level issues that have rows of their own or of a sub-issue."""
    own, under, children, roots = {}, {}, {}, set()
    for row in rows:
        if row["issue"] is None:
            continue
        chain = _chain(row["issue"], issues)
        own.setdefault(chain[0], []).append(row)
        for number in chain:
            under.setdefault(number, []).append(row)
        for child, parent in pairwise(chain):
            children.setdefault(parent, set()).add(child)
        roots.add(chain[-1])

    def build(number):
        found = [build(child) for child in sorted(children.get(number, ()))]
        return Issue(number, total(under[number]), total(own.get(number, [])), found, under[number])

    return [build(number) for number in sorted(roots)]


def delivered(issue):
    """Whether the issue was closed as completed."""
    return issue.get("state") == "CLOSED" and issue.get("stateReason") == "COMPLETED"


def delivered_top_level(issues):
    return sorted(
        int(number) for number, issue in issues.items() if delivered(issue) and not issue["parent"]
    )


def medians(numbers, values):
    """The median of the issues that have a value; the others are counted, not estimated."""
    found = [(number, values[number]) for number in numbers if values.get(number) is not None]
    middle = median(value for _, value in found) if found else None
    return Median(middle, found, len(numbers) - len(found))


def delivered_medians(entries, issues):
    """Median cost and active time of the delivered top-level issues."""
    numbers = delivered_top_level(issues)
    return tuple(
        medians(numbers, {entry.number: getattr(entry.total, field) for entry in entries})
        for field in ("cost", "seconds")
    )


def _grouped(rows, key):
    found = {}
    for row in rows:
        if (name := key(row)) is not None:
            found.setdefault(name, []).append(row)
    return found


def _days(start, end):
    if not start or not end or end < start:
        return None
    return (end - start).total_seconds() / 86400


def _pulls_of(family, rows, pulls):
    """The pull requests that close the issues, else those their rows are linked to."""
    work = {int(n): pull for n, pull in pulls.items() if pull["headRefName"] not in TRUNKS}
    closing = [pull for pull in work.values() if family & set(pull["closes"])]
    linked = {row["pull"] for row in rows if row["issue"] in family}
    return closing or [work[number] for number in work if number in linked]


def stage_days(rows, github):
    """``(stage, Median in days)`` over the delivered top-level issues."""
    issues, pulls = github.get("issues", {}), github.get("pulls", {})
    numbers = delivered_top_level(issues)
    moments = {}
    for number in numbers:
        family = {int(n) for n in issues if number in _chain(int(n), issues)}
        found = _pulls_of(family, rows, pulls)
        moments[number] = (
            parse_moment(issues[str(number)].get("createdAt")),
            ready_at(issues[str(number)]),
            min((parse_moment(pull["createdAt"]) for pull in found), default=None),
            max((parse_moment(p["mergedAt"]) for p in found if p.get("mergedAt")), default=None),
        )
    return [
        (name, medians(numbers, {n: _days(m[start], m[start + 1]) for n, m in moments.items()}))
        for start, name in enumerate(STAGES)
    ]


def _implements(row):
    if row["source"] == "factory":
        return row["task"] == "implement"
    return skill_name(row["skill"]) == "implement"


def repeated_implements(rows):
    """``(issue, sessions, Total)`` of the issues implemented in more than one session."""
    found = []
    of_issue = _grouped(filter(_implements, rows), lambda row: row["issue"])
    for number, own in sorted(of_issue.items()):
        sessions = {row["session_id"] or row["run_id"] for row in own}
        if len(sessions) > 1:
            found.append((number, len(sessions), total(own)))
    return found


def _unpulled_runs(rows, linked):
    factory = (row for row in rows if row["source"] == "factory" and row["task"] == "implement")
    return [
        (run_id, total(own))
        for run_id, own in sorted(_grouped(factory, lambda row: row["run_id"]).items())
        if not any(row["pull"] for row in own)
        and any(row["issue"] is not None for row in own) is linked
    ]


def runs_without_pull(rows):
    """``(run id, Total)`` of the implement runs of a known issue with no pull request."""
    return _unpulled_runs(rows, linked=True)


def runs_of_unknown_link(rows):
    """``(run id, Total)`` of the implement runs whose issue and pull request are unknown."""
    return _unpulled_runs(rows, linked=False)


def closed_unmerged(rows, pulls):
    """``(pull number, Total)`` of the pull requests closed without being merged."""
    of_pull = _grouped(rows, lambda row: row["pull"])
    return [
        (number, total(of_pull.get(number, [])))
        for number in sorted(map(int, pulls))
        if pulls[str(number)]["state"] == "CLOSED" and not pulls[str(number)].get("mergedAt")
    ]
