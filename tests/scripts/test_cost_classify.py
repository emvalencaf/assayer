"""Classifying collected rows. All fixtures are synthetic."""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))

import cost_classify
from cost_classify import classify

START = datetime(2030, 1, 1, tzinfo=UTC)


def at(hour):
    return (START + timedelta(hours=hour)).isoformat().replace("+00:00", "Z")


def row(hour=0, skill=None, **given):
    base = {
        "source": "local",
        "session_id": f"s{hour}",
        "segment": 0,
        "task": None,
        "run_id": None,
        "skill": skill,
        "trigger": "user" if skill else None,
        "command": skill,
        "started_at": at(hour),
        "active_seconds": 60.0,
        "branches": [],
        "skill_issues": [],
        "issues": [],
        "prs": [],
    }
    return base | given


def one(github=None, hour=0, **given):
    (found,) = classify([row(hour, **given)], github or {})
    return found


@pytest.mark.parametrize(
    ("skill", "phase", "side"),
    [
        ("research", "discovery", "upstream"),
        ("prototype", "discovery", "upstream"),
        ("wayfinder", "discovery", "upstream"),
        ("improve-codebase-architecture", "discovery", "upstream"),
        ("diagnosing-bugs", "discovery", "upstream"),
        ("triage", "triage", "upstream"),
        ("grill-with-docs", "planning", "upstream"),
        ("grilling", "planning", "upstream"),
        ("to-spec", "planning", "upstream"),
        ("to-tickets", "planning", "upstream"),
        ("implement", "implementation", "downstream"),
        ("tdd", "implementation", "downstream"),
        ("code-review", "verification", "downstream"),
        ("prompt-review", "verification", "downstream"),
        ("security-review", "verification", "downstream"),
        ("ship", "delivery", "downstream"),
        ("pr", "delivery", "downstream"),
        ("steward", "delivery", "downstream"),
        ("plugin:steward", "delivery", "downstream"),
        ("teach", "unclassified", "unclassified"),
        (None, "unclassified", "unclassified"),
    ],
)
def test_each_skill_signal_yields_its_phase(skill, phase, side):
    found = one(skill=skill)

    assert (found["phase"], found["side"], found["rework"]) == (phase, side, False)


@pytest.mark.parametrize(
    ("task", "phase"),
    [
        ("implement", "implementation"),
        ("document", "implementation"),
        ("review", "verification"),
        ("prompt-review", "verification"),
        ("fix-review", "fix after review"),
    ],
)
def test_a_factory_task_yields_its_phase_whatever_skill_ran_inside(task, phase):
    for skill in (None, "grilling"):
        assert one(skill=skill, source="factory", task=task)["phase"] == phase


def test_classifying_keeps_the_stored_signals_and_leaves_the_input_alone():
    stored = row(skill="tdd")
    before = dict(stored)

    (found,) = classify([stored], {})

    assert stored == before
    assert found["active_seconds"] == 60.0
    assert before.items() <= found.items()


def test_a_changed_rule_reclassifies_old_rows(monkeypatch):
    stored = [row(skill="teach")]
    assert classify(stored, {})[0]["phase"] == "unclassified"

    monkeypatch.setitem(cost_classify.SKILL_PHASES, "teach", "discovery")

    assert classify(stored, {})[0]["phase"] == "discovery"


def issue(ready=None, parent=None, label="ready-for-agent"):
    labelled = [{"label": label, "added": True, "at": at(ready)}] if ready is not None else []
    return {"parent": parent, "labelled": labelled}


@pytest.mark.parametrize("label", ["ready-for-agent", "ready-for-human"])
@pytest.mark.parametrize(
    ("skill", "hour", "phase", "side", "rework"),
    [
        ("implement", 5, "implementation", "upstream", False),
        ("implement", 15, "implementation", "downstream", False),
        ("research", 5, "discovery", "upstream", False),
        ("research", 15, "discovery", "downstream", False),
        ("diagnosing-bugs", 5, "discovery", "upstream", False),
        ("diagnosing-bugs", 15, "implementation", "downstream", False),
        ("to-spec", 5, "planning", "upstream", False),
        ("to-spec", 15, "planning", "upstream", True),
        ("grill-with-docs", 15, "planning", "upstream", True),
    ],
)
def test_the_ready_label_date_decides_the_side(label, skill, hour, phase, side, rework):
    github = {"issues": {"7": issue(ready=10, label=label)}}

    found = one(github, skill=skill, hour=hour, skill_issues=[7])

    assert (found["phase"], found["side"], found["rework"]) == (phase, side, rework)


@pytest.mark.parametrize(
    ("outer", "inner", "phase"),
    [
        ("implement", "grilling", "implementation"),
        ("implement", "code-review", "implementation"),
        ("grill-with-docs", "domain-modeling", "planning"),
        ("implement-spec", "code-review", "verification"),
    ],
)
def test_a_nested_skill_opens_no_new_phase(outer, inner, phase):
    assert one(skill=inner, trigger="model", command=outer)["phase"] == phase


def test_a_design_question_during_implementation_is_no_rework():
    github = {"issues": {"7": issue(ready=10)}}
    rows = [
        row(15, "implement", session_id="s", skill_issues=[7]),
        row(16, "grilling", session_id="s", segment=1, trigger="model", command="implement"),
    ]

    found = classify(rows, github)[1]

    assert (found["phase"], found["side"], found["rework"], found["issue"]) == (
        "implementation",
        "downstream",
        False,
        7,
    )


def pull(branch, closes=(), refs=(), files=(), merged=None, closed=None, **given):
    return {
        "headRefName": branch,
        "baseRefName": "development",
        "closes": list(closes),
        "refs": list(refs),
        "files": list(files),
        "files_total": len(files),
        "mergedAt": None if merged is None else at(merged),
        "closedAt": None if closed is None else at(closed),
        "reviews": [],
        "comments": [],
    } | given


ISSUES = {"7": issue(), "8": issue(parent=7), "9": issue(parent=7), "20": issue()}


@pytest.mark.parametrize(
    ("given", "pulls", "expected"),
    [
        ({"skill_issues": [8]}, {}, 8),
        ({"branches": ["main", "feat/factory-spec-7"]}, {}, 7),
        ({"branches": ["fix/20-typo"]}, {}, 20),
        ({"branches": ["feat/x"]}, {"50": pull("feat/x", closes=[8], refs=[20])}, 8),
        ({"branches": ["feat/x"]}, {"50": pull("feat/x", refs=[20])}, 20),
        # a spec delivered with its tickets belongs to the spec
        ({"branches": ["feat/x"]}, {"50": pull("feat/x", closes=[7, 8, 9])}, 7),
        ({"branches": ["feat/x"]}, {"50": pull("feat/x", closes=[8, 20])}, None),
        ({"skill_issues": [8, 20]}, {}, None),
        ({"issues": [7], "prs": [50]}, {"50": pull("feat/x", closes=[7])}, None),
        ({"skill_issues": [999], "branches": ["chore/release-0.2.0"]}, {}, None),
        ({"branches": ["development"]}, {"50": pull("development", closes=[7])}, None),
    ],
)
def test_an_issue_is_linked_only_by_a_strong_signal(given, pulls, expected):
    assert one({"issues": ISSUES, "pulls": pulls}, **given)["issue"] == expected


def test_a_factory_run_without_branches_is_linked_by_the_branch_of_its_run():
    github = {"issues": ISSUES, "runs": {"1": {"head_branch": "feat/factory-spec-7"}}}

    assert one(github, source="factory", task="review", run_id="1")["issue"] == 7


@pytest.mark.parametrize(
    ("files", "kind"),
    [
        (["src/a.py", "README.md"], "product"),
        (["assayer/a.py", "tests/runner/test_a.py"], "product"),
        ([".github/workflows/ci.yml", "tests/scripts/test_a.py"], "factory"),
        (["scripts/a.py", ".agents/skills/x/SKILL.md", "AGENTS.md"], "factory"),
        (["assayer/a.py", "scripts/a.py"], "mixed"),
        (["CHANGELOG.md"], "undefined"),
    ],
)
def test_product_or_factory_comes_from_the_files_of_the_pull_request(files, kind):
    github = {"pulls": {"50": pull("feat/x", files=files)}}

    found = one(github, branches=["feat/x"])

    assert (found["kind"], found["pull"]) == (kind, 50)


def test_without_a_pull_request_or_with_cut_files_the_kind_is_undefined():
    cut = pull("feat/x", files=["assayer/a.py"], files_total=200)

    assert one(branches=["feat/x"])["kind"] == "undefined"
    assert one({"pulls": {"50": cut}}, branches=["feat/x"])["kind"] == "undefined"


def test_the_pull_request_closing_the_issue_gives_the_kind_when_the_branch_has_none():
    closing = pull("feat/x", closes=[20], files=["scripts/a.py"], merged=9)

    found = one({"issues": ISSUES, "pulls": {"50": closing}}, skill_issues=[20])

    assert found["kind"] == "factory"


def on(hour, skill=None, branch="feat/x", **given):
    return row(hour, skill, branches=[branch], **given)


def factory(hour, task, branch="feat/x"):
    return on(hour, branch=branch, source="factory", task=task)


def fixes(rows, github=None):
    return [
        (found["fix"]["origin"], found["fix"]["place"]) if found["fix"] else None
        for found in classify(rows, github or {})
    ]


def test_everything_after_a_review_is_a_fix_until_the_next_delivery():
    rows = [
        on(1, "tdd"),
        on(2, "code-review"),
        # no skill and no edited file: a fix through the shell or a subagent counts too
        on(3, edited=[]),
        on(4, "tdd"),
        on(5, "ship"),
        on(6, "tdd"),
    ]

    found = classify(rows[::-1], {})[::-1]

    assert [r["phase"] for r in found] == [
        "implementation",
        "verification",
        "fix after review",
        "fix after review",
        "delivery",
        "implementation",
    ]
    assert fixes(rows)[2:4] == [("local", "local")] * 2
    assert {r["side"] for r in found[2:4]} == {"downstream"}


def test_a_fix_stays_on_its_branch_and_ends_at_the_merge():
    github = {"pulls": {"50": pull("feat/x", merged=4)}}
    rows = [
        on(1, "code-review"),
        on(2, branch="feat/y"),
        on(3),
        on(5),
        on(6, "code-review"),
        on(7),
    ]

    assert fixes(rows, github) == [None, None, ("local", "local"), None, None, None]


def test_reviews_with_no_fix_between_them_make_the_origin_mixed():
    rows = [
        on(1, "code-review"),
        factory(2, "review"),
        factory(3, "fix-review"),
        factory(4, "review"),
        factory(5, "prompt-review"),
        on(6),
    ]

    assert fixes(rows) == [None, None, ("mixed", "factory"), None, None, ("factory", "local")]


@pytest.mark.parametrize("kind", ["reviews", "comments"])
def test_a_review_on_github_opens_the_window_too(kind):
    def by(author):
        stamp = "submittedAt" if kind == "reviews" else "createdAt"
        return {"author": author, stamp: at(2), "state": "COMMENTED"}

    github = {"pulls": {"50": pull("feat/x", **{kind: [by("someone")]})}}
    ignored = {"pulls": {"50": pull("feat/x", **{kind: [by("assayer-factory")]})}}

    assert fixes([on(1), on(3)], github) == [None, ("human or other", "local")]
    assert fixes([on(1), on(3)], ignored) == [None, None]


@pytest.mark.parametrize("skill", ["to-spec", "to-tickets", "grill-with-docs"])
def test_planning_after_ready_stays_rework_inside_a_fix_window(skill):
    github = {"issues": {"7": issue(ready=0)}}
    rows = [
        on(1, "code-review", skill_issues=[7]),
        on(2, skill, skill_issues=[7]),
        on(3, skill_issues=[7]),
    ]

    found = classify(rows, github)

    assert (found[1]["phase"], found[1]["side"], found[1]["rework"], found[1]["fix"]) == (
        "planning",
        "upstream",
        True,
        None,
    )
    assert found[2]["phase"] == "fix after review"


def run_only(title, issues, pulls=None, **run):
    record = {"head_branch": "master", "event": "issues", "display_title": title} | run
    github = {"issues": issues, "pulls": pulls or {}, "runs": {"1": record}}
    return one(github, source="factory", task="implement", run_id="1", branches=["master"])


def test_an_implement_run_is_linked_by_the_issue_its_run_is_titled_after():
    issues = {"7": issue() | {"title": "Add a thing"}}
    pulls = {"50": pull("feat/factory-spec-7")}

    found = run_only("Add a thing", issues, pulls)

    assert (found["issue"], found["pull"]) == (7, 50)


def test_a_run_title_that_names_no_single_issue_links_nothing():
    twice = {n: issue() | {"title": "Same"} for n in ("7", "20")}

    assert run_only("Same", twice)["issue"] is None
    assert run_only("Renamed since", {"7": issue() | {"title": "Old"}})["issue"] is None
    assert run_only("Same", {"7": twice["7"]}, event="pull_request")["issue"] is None


def test_a_factory_fix_with_no_review_seen_has_an_unknown_origin():
    assert fixes([factory(1, "fix-review")]) == [("unknown", "factory")]


def test_a_nested_review_opens_no_window():
    nested = on(1, "code-review", trigger="model", command="implement")

    assert fixes([nested, on(2)]) == [None, None]
