"""Compute what the collected rows mean: phase, side, links and fix after review.

Everything is derived from the stored rows and GitHub data on each call and never written
back, so a changed rule reclassifies the whole history.
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from cost_rows import parse_moment, skill_name

UNCLASSIFIED = "unclassified"
FIX = "fix after review"
UPSTREAM_PHASES = ("discovery", "triage", "planning")
DOWNSTREAM_PHASES = ("implementation", "verification", FIX, "delivery")
PHASES = (*UPSTREAM_PHASES, *DOWNSTREAM_PHASES, UNCLASSIFIED)

# the one table of signals: the skills and the factory tasks of each phase
_SIGNALS = {
    "discovery": (
        "research prototype wayfinder improve-codebase-architecture diagnosing-bugs",
        "",
    ),
    "triage": ("triage", ""),
    "planning": ("grill-with-docs grilling to-spec to-tickets", ""),
    "implementation": ("implement tdd", "implement document"),
    "verification": ("code-review prompt-review security-review", "review prompt-review"),
    FIX: ("", "fix-review"),
    "delivery": ("ship pr steward", ""),
}
SKILL_PHASES = {name: phase for phase, (skills, _) in _SIGNALS.items() for name in skills.split()}
TASK_PHASES = {name: phase for phase, (_, tasks) in _SIGNALS.items() for name in tasks.split()}


# before the ready label it looks for what to build; after it, it is part of building
AFTER_READY = {"diagnosing-bugs": "implementation"}
READY_LABELS = ("ready-for-agent", "ready-for-human")
# their comments on a pull request repeat the factory runs, which have rows of their own
FACTORY_AUTHORS = ("assayer-factory", "github-actions")
NO_FINDINGS = ("APPROVED", "DISMISSED", "PENDING")
TRUNKS = ("main", "master", "development", "HEAD")
# a number standing as its own part of a branch name, so that a version such as 0.2.0 is none
BRANCH_NUMBER = re.compile(r"(?:^|[/_-])(\d+)(?=$|[/_-])")
PRODUCT = re.compile(r"(?:src|assayer|tests(?!/scripts/))/")
FACTORY = re.compile(
    r"(?:\.github|\.agents|\.claude|scripts|tests/scripts|docs/agents)/|(?:AGENTS|CLAUDE)\.md$"
)


def classify(rows, github):
    """Each row with what its signals mean.

    Args:
        rows: The stored segment rows.
        github: The stored ``issues``, ``pulls`` and ``runs``.

    Returns:
        New dicts, in the order given: the row plus ``phase`` (one of ``PHASES``), ``side``
        (``upstream``, ``downstream`` or ``unclassified``), ``rework``, ``nested``,
        ``by_skill`` (no ready date, so the skill or task alone decided), ``issue`` (number
        or None), ``pull`` (number or None) and ``kind`` (``product``,
        ``factory``, ``mixed`` or ``undefined``) and ``fix``: None, or the ``origin``
        (``local``, ``factory``, ``human or other``, ``mixed`` or ``unknown``) and ``place``
        (``local`` or ``factory``) of a fix after review. ``active_seconds`` is the stored one.
    """
    openers = {}
    for row in rows:
        if row["trigger"] == "user":
            openers.setdefault((row["session_id"], row["command"]), []).append(row)
    found = [_classified(row, openers, github) for row in rows]
    _mark_fixes(found, github)
    return found


def _is_nested(row):
    """Whether the row is a skill called inside a skill that has a phase (a heuristic)."""
    return (
        row["source"] == "local"
        and row["trigger"] == "model"
        and skill_name(row["command"]) in SKILL_PHASES
        and skill_name(row["command"]) != skill_name(row["skill"])
    )


def _classified(row, openers, github):
    nested = _is_nested(row)
    signal = skill_name(row["command"] if nested else row["skill"])
    skill_issues = list(row["skill_issues"])
    if nested:
        # the skill that is still running was given its issue when the maintainer called it
        opened = [
            other
            for other in openers.get((row["session_id"], row["command"]), [])
            if other["segment"] < row["segment"]
        ]
        if opened and not skill_issues:
            skill_issues = max(opened, key=lambda other: other["segment"])["skill_issues"]
    branches = _branches(row, github)
    pulls = github.get("pulls", {})
    number = next(filter(None, (_branch_pull(b, row, pulls) for b in branches)), None)
    issue = _linked_issue(skill_issues, branches, number, github)
    if number is None and issue is not None:
        number = _closing_pull(issue, pulls)
    ready = ready_at(github.get("issues", {}).get(str(issue)))
    after = bool(ready and row["started_at"] and parse_moment(row["started_at"]) >= ready)
    if row["source"] == "factory":
        phase = TASK_PHASES.get(row["task"], UNCLASSIFIED)
    else:
        phase = SKILL_PHASES.get(signal, UNCLASSIFIED)
        if after:
            phase = AFTER_READY.get(signal, phase)
    rework = after and phase == "planning"
    if phase == UNCLASSIFIED:
        side = UNCLASSIFIED
    elif rework:
        side = "upstream"
    elif ready:
        side = "downstream" if after else "upstream"
    else:
        side = "upstream" if phase in UPSTREAM_PHASES else "downstream"
    return row | {
        "phase": phase,
        "side": side,
        "rework": rework,
        "nested": nested,
        "issue": issue,
        "pull": number,
        "kind": _kind(pulls.get(str(number))),
        "by_skill": phase != UNCLASSIFIED and ready is None,
        "fix": None,
    }


def _branches(row, github):
    """The work branches of the row, else of its run, else of the spec an implement run took."""
    run = github.get("runs", {}).get(str(row["run_id"]), {})
    found = row["branches"] or [run.get("head_branch")]
    work = [branch for branch in found if branch and branch not in TRUNKS]
    if work or row["source"] != "factory" or row["task"] != "implement":
        return work
    spec = _titled_issue(run, github.get("issues", {}))
    return [f"feat/factory-spec-{spec}"] if spec else []


def _titled_issue(run, issues):
    """The only issue with the title of a run an issue event started; None otherwise."""
    title = run.get("display_title")
    if run.get("event") != "issues" or not title:
        return None
    found = [number for number, issue in issues.items() if issue.get("title") == title]
    return found[0] if len(found) == 1 else None


def _ended(pull):
    return parse_moment(pull.get("mergedAt") or pull.get("closedAt"))


def _branch_pull(branch, row, pulls):
    """The pull request of the branch that was still open when the row started."""
    started = parse_moment(row["started_at"])
    of_branch = sorted(
        (int(number), pull) for number, pull in pulls.items() if pull["headRefName"] == branch
    )
    for number, pull in of_branch:
        if not started or not _ended(pull) or started <= _ended(pull):
            return number
    return None


def _closing_pull(issue, pulls):
    closing = [
        (bool(pull.get("mergedAt")), int(number))
        for number, pull in pulls.items()
        if issue in pull["closes"]
    ]
    return max(closing)[1] if closing else None


def _linked_issue(skill_issues, branches, number, github):
    """The issue named by the strongest signal present; None when there is none or no one."""
    issues = github.get("issues", {})
    pull = github.get("pulls", {}).get(str(number), {})
    named = [int(found) for branch in branches for found in BRANCH_NUMBER.findall(branch)]
    for candidates in (skill_issues, named, pull.get("closes", []), pull.get("refs", [])):
        found = {n for n in candidates if str(n) in issues}
        if not found:
            continue
        if len(found) > 1:
            # a spec and its tickets, or tickets of one spec, are the spec's work
            found = {issues[str(n)].get("parent") or n for n in found}
        return found.pop() if len(found) == 1 else None
    return None


def ready_at(issue):
    added = [
        parse_moment(event["at"])
        for event in (issue or {}).get("labelled", [])
        if event["added"] and event["label"] in READY_LABELS
    ]
    return min(added, default=None)


def _kind(pull):
    """Product or factory by the files of the pull request; other files say nothing."""
    if not pull:
        return "undefined"
    found = {
        kind
        for kind, pattern in (("product", PRODUCT), ("factory", FACTORY))
        if any(pattern.match(path) for path in pull["files"])
    }
    if len(found) > 1:
        return "mixed"
    # the files that were cut could belong to the other side
    cut = (pull.get("files_total") or 0) > len(pull["files"])
    return found.pop() if found and not cut else "undefined"


def _github_reviews(pulls):
    """``(moment, branch, pull number)`` of each review or comment that is not the factory's."""
    for number, pull in pulls.items():
        written = [
            (item, item["submittedAt"])
            for item in pull.get("reviews", [])
            if item.get("state") not in NO_FINDINGS
        ]
        written += [(item, item["createdAt"]) for item in pull.get("comments", [])]
        for item, stamp in written:
            author = (item.get("author") or "").removesuffix("[bot]")
            merged = parse_moment(pull.get("mergedAt"))
            if (
                author not in FACTORY_AUTHORS
                and stamp
                and not (merged and parse_moment(stamp) > merged)
            ):
                yield parse_moment(stamp), pull["headRefName"], int(number)


def _mark_fixes(rows, github):
    """Mark what follows a review of a branch, until the next review, delivery or merge."""
    pulls = github.get("pulls", {})
    # (moment, order, origin of a GitHub review, row, keys of the branches)
    events = [
        (moment, 0, "human or other", None, [(branch, number)])
        for moment, branch, number in _github_reviews(pulls)
    ]
    for order, row in enumerate(rows):
        if not row["started_at"]:
            continue
        keys = []
        for branch in _branches(row, github):
            number = _branch_pull(branch, row, pulls)
            merged = any(p["headRefName"] == branch and p.get("mergedAt") for p in pulls.values())
            # after the merge there is nothing left to fix on this branch
            if number is not None or not merged:
                keys.append((branch, number))
        events.append((parse_moment(row["started_at"]), order + 1, None, row, keys))

    # per (branch, pull request): the origins of the last reviews and whether a fix followed
    windows = {}

    def review(key, origin):
        window = windows.get(key)
        if not window or window["fixed"]:
            window = windows[key] = {"origins": set(), "fixed": False}
        window["origins"].add(origin)

    for _, _, origin, row, keys in sorted(events, key=lambda event: event[:2]):
        if row is None:
            review(keys[0], origin)
        elif row["phase"] == "verification":
            for key in keys:
                review(key, row["source"])
        elif row["phase"] == "delivery":
            for key in keys:
                windows.pop(key, None)
        # going back to plan is rework, not a fix of what the review found
        elif not row["rework"]:
            window = next((windows[key] for key in keys if key in windows), None)
            if window:
                window["fixed"] = True
                origins = window["origins"]
                _fix(row, next(iter(origins)) if len(origins) == 1 else "mixed")
            elif row["phase"] == FIX:
                _fix(row, "unknown")


def _fix(row, origin):
    row.update(
        phase=FIX,
        side="downstream",
        rework=False,
        by_skill=False,
        fix={"origin": origin, "place": row["source"]},
    )
