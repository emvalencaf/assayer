"""Rendering the cost dashboard. All fixtures are synthetic; no test uses the network."""

import re
import subprocess
import sys
from datetime import UTC, datetime
from html import unescape
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import cost_collect
import cost_dashboard
from cost_classify import classify

NOW = datetime(2030, 2, 1, tzinfo=UTC)
DOLLAR = 1_000_000_000


def row(session, hour, skill=None, cost=None, **given):
    base = {
        "source": "local",
        "session_id": session,
        "segment": 0,
        "task": None,
        "run_id": None,
        "skill": skill,
        "trigger": "user" if skill else None,
        "command": skill,
        "started_at": f"2030-01-02T{hour:02d}:00:00Z",
        "active_seconds": 600.0,
        "tokens": {"model": {"input": 1000, "output": 500}},
        "cost_nanousd": cost,
        "cost_incomplete": False,
        "recorded_duration_ms": None,
        "branches": [],
        "skill_issues": [],
        "issues": [],
        "prs": [],
        "edited": [],
    }
    return base | given


def issue(title, parent=None, labelled=()):
    return {
        "title": title,
        "state": "CLOSED",
        "stateReason": "COMPLETED",
        "createdAt": "2030-01-01T00:00:00Z",
        "closedAt": "2030-01-05T00:00:00Z",
        "parent": parent,
        "labelled": list(labelled),
    }


READY = {"label": "ready-for-agent", "added": True, "at": "2030-01-02T00:00:00Z"}
GITHUB = {
    "issues": {
        "1": issue("<script>alert(1)</script>", labelled=[READY]),
        "2": issue("a sub-issue", parent=1),
        "3": issue("never started"),
    },
    "pulls": {},
    "runs": {},
}
ROWS = [
    row("a", 1, "implement", 3 * DOLLAR, skill_issues=[1]),
    row("b", 2, "code-review", 2 * DOLLAR, skill_issues=[2]),
    row("c", 3, "tdd", DOLLAR),
    row("d", 4),
]


def text(page):
    page = re.sub(r"<style>.*?</style>", "", page, flags=re.DOTALL)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", page)).split())


def test_only_a_side_decided_without_a_ready_date_counts_as_by_skill():
    found = classify(ROWS, GITHUB)

    assert [r["by_skill"] for r in found] == [False, True, True, False]


def test_the_page_says_what_its_figures_are_and_how_much_is_by_skill_alone():
    shown = text(cost_dashboard.render(ROWS, GITHUB, NOW))

    assert "API equivalent" in shown
    assert "apportionment" in shown and "approximate" in shown
    assert "Classified by skill alone: 2 of 3 classified rows" in shown


def test_every_section_of_the_dashboard_is_there():
    page = cost_dashboard.render(ROWS, GITHUB, NOW)

    for title in (
        "Totals",
        "Money and active agent time per phase",
        "Review against fix after review",
        "Calendar time per stage",
        "Most expensive issues",
        "Slowest issues",
        "Delivered issues",
        "Waste signals",
        "What is missing",
    ):
        assert f"<h2>{title}</h2>" in page


def test_what_is_missing_is_counted_and_figures_are_text():
    shown = text(cost_dashboard.render(ROWS, GITHUB, NOW))

    assert "Unclassified: 1 row, unknown cost" in shown
    assert "No issue: 2 rows, $1.00" in shown
    assert "Unknown cost: 1 row" in shown
    # issue 1 rolls up issue 2; issue 3 has no row and is left out of the median
    assert "#1" in shown and "$5.00" in shown
    assert "Median cost: $5.00 (1 issue left out)" in shown
    assert "created to ready" in shown and "left out: 1" in shown


def test_the_page_loads_nothing_and_escapes_what_github_wrote():
    page = cost_dashboard.render(ROWS, GITHUB, NOW)

    assert "<script" not in page
    assert not re.search(r"(src|href)=|url\(|@import", page)
    assert "default-src 'none'" in page


def test_an_empty_history_renders():
    assert "no data" in text(cost_dashboard.render([], {}, None))


def test_the_output_path_is_ignored_by_git():
    path = cost_collect.OUTPUT.relative_to(ROOT)

    assert subprocess.run(["git", "check-ignore", "-q", str(path)], cwd=ROOT).returncode == 0


def test_a_dry_run_renders_the_page_and_pushes_nothing(tmp_path, monkeypatch):
    output = tmp_path / "usage" / "page.html"
    monkeypatch.setattr(cost_collect, "OUTPUT", output)
    monkeypatch.setattr(cost_collect, "_output", lambda *c, **k: Path(c[4]).mkdir())
    monkeypatch.setattr(cost_collect, "local_rows", lambda *a: ROWS)
    monkeypatch.setattr(cost_collect, "factory_rows", lambda *a: [])
    monkeypatch.setattr(cost_collect, "project_roots", lambda: [])
    monkeypatch.setattr(cost_collect, "_lines", lambda *c: [])
    monkeypatch.setattr(cost_collect, "github_data", lambda *a: GITHUB)
    monkeypatch.setattr(cost_collect, "push", lambda *a: (_ for _ in ()).throw(AssertionError()))
    monkeypatch.setattr(sys, "argv", ["cost_collect.py", "--dry-run"])

    cost_collect.main()

    assert "API equivalent" in output.read_text()


def test_runs_of_unknown_link_are_counted_apart_from_waste():
    run = row(None, 5, source="factory", task="implement", run_id="77")

    shown = text(cost_dashboard.render([run], GITHUB, NOW))

    assert "Factory implement runs without a pull request: 0" in shown
    assert "Factory implement runs with an unknown link: 1" in shown


def test_issues_past_the_first_ones_stay_expandable():
    issues = {str(n): issue(f"title {n}") for n in range(1, 21)}
    rows = [row(f"s{n}", 1, "tdd", n * DOLLAR, skill_issues=[n]) for n in range(1, 21)]

    page = cost_dashboard.render(rows, {"issues": issues}, NOW)

    ranking = page.split("<h2>Most expensive issues</h2>")[1].split("<h2>")[0]
    assert "5 more issues" in ranking
    assert all(f"#{n} title {n}" in ranking for n in range(1, 21))
