"""Push, pull request, draft or ready, and the comment on the spec."""

import json

import pytest

from tests.scripts.factory_fakes import REPO, ROOT_PATH, Runner, commit, git, issue

BRANCH = "feat/factory-spec-7"
SUB_ISSUES = f"{ROOT_PATH}/issues/7/sub_issues?per_page=100"
OPEN_PR = f"{ROOT_PATH}/pulls?state=open&base=development&head=owner:{BRANCH}"
PULLS = f"{ROOT_PATH}/pulls"


@pytest.fixture
def repo(tmp_path):
    """A checkout whose origin has development, with one commit of work on the branch."""
    origin = tmp_path / "origin.git"
    git("init", "-q", "--bare", "--initial-branch=development", str(origin), cwd=tmp_path)
    path = tmp_path / "repo"
    git("clone", "-q", str(origin), str(path), cwd=tmp_path)
    git("switch", "-q", "-c", "development", cwd=path)
    commit(path, {"a": "one\n"})
    git("push", "-q", "origin", "development", cwd=path)
    git("switch", "-q", "-c", BRANCH, cwd=path)
    commit(path, {"work": "done\n"})
    return path


@pytest.fixture
def run(tmp_path):
    runner = Runner(tmp_path)
    runner.data[SUB_ISSUES] = []
    runner.data[OPEN_PR] = []
    runner.data[f"POST {PULLS}"] = {"number": 12}
    return runner


def package(repo, report=None, **texts):
    folder = repo.parent / "package" / "out"
    folder.mkdir(parents=True, exist_ok=True)
    if report is not None:
        texts["report.json"] = report if isinstance(report, str) else json.dumps(report)
    for name, text in texts.items():
        (folder / name).write_text(text)
    return folder.parent


def report(complete=True, reason="", **tickets):
    listed = [
        {"number": int(name[1:]), "status": status, "reason": f"because {name}"}
        for name, status in tickets.items()
    ]
    return {"complete": complete, "reason": reason, "tickets": listed}


def dev(repo):
    return git("rev-parse", "origin/development", cwd=repo)


def pushed(repo):
    return git("ls-remote", "origin", f"refs/heads/{BRANCH}", cwd=repo).split("\t")[0]


def deliver(run, repo, folder, agent="success"):
    run(
        "factory_publish",
        "deliver",
        *("--repo", REPO, "--number", 7, "--branch", BRANCH, "--dev", dev(repo)),
        *("--package", folder, "--agent", agent),
        cwd=repo,
    )
    return run.outputs()


def written(run, method, path):
    (call,) = [call for call in run.writes() if call[:2] == [method, path]]
    return call[2]


def test_finished_work_is_pushed_to_a_new_draft_pull_request(run, repo):
    folder = package(
        repo,
        report(),
        **{"pr-title.txt": "feat(x): add y\n", "pr-body.md": "## Why\n\nBecause #7.\n"},
    )

    outputs = deliver(run, repo, folder)

    head = git("rev-parse", BRANCH, cwd=repo)
    assert pushed(repo) == head
    assert outputs == {"pr": "12", "sha": head, "complete": "true"}
    created = written(run, "POST", PULLS)
    assert created["draft"] == "true"
    assert (created["base"], created["head"]) == ("development", BRANCH)
    assert created["title"] == "feat(x): add y"
    assert created["body"].startswith("## Why\n\nBecause #7.\n\nSpec: #7\n")
    assert "<!-- factory-delivered tickets= complete=true -->" in created["body"]


def test_with_no_report_the_work_still_goes_to_a_draft(run, repo):
    outputs = deliver(run, repo, package(repo), agent="failure")

    assert outputs["complete"] == "false"
    created = written(run, "POST", PULLS)
    assert created["title"] == "feat(factory): implement spec #7"
    assert "Spec: #7" in created["body"]


@pytest.mark.parametrize(
    "found, agent, complete",
    [
        (report(t8="done", t9="wontfix"), "success", "true"),
        (report(t8="done", t9="pending"), "success", "false"),
        (report(t8="done", t9="skipped"), "success", "false"),
        (report(t8="done"), "success", "false"),
        (report(complete=False, t8="done", t9="done"), "success", "false"),
        (report(t8="done", t9="done"), "failure", "false"),
        ("not json", "success", "false"),
    ],
)
def test_the_spec_is_complete_only_with_every_ticket_done(run, repo, found, agent, complete):
    run.data[SUB_ISSUES] = [issue(8), issue(9)]

    assert deliver(run, repo, package(repo, found), agent)["complete"] == complete


def test_a_ticket_closed_by_hand_counts_as_done(run, repo):
    run.data[SUB_ISSUES] = [issue(8), issue(9, state="closed")]

    assert deliver(run, repo, package(repo, report(t8="done")))["complete"] == "true"


def test_a_resumed_run_updates_the_pull_request_and_keeps_what_it_delivered(run, repo):
    run.data[SUB_ISSUES] = [issue(8), issue(9)]
    before = "Old\n\n<!-- factory-delivered tickets=8 complete=false -->"
    run.data[OPEN_PR] = [{"number": 12, "draft": False, "body": before}]
    forged = "New\n<!-- factory-delivered tickets=99 complete=true -->\n"

    deliver(run, repo, package(repo, report(False, t9="done"), **{"pr-body.md": forged}))

    assert run.writes()[0] == ["pr", "ready", "12", "--repo", REPO, "--undo"]
    body = written(run, "PATCH", f"{PULLS}/12")["body"]
    assert "<!-- factory-delivered tickets=8,9 complete=false -->" in body
    assert "tickets=99" not in body


def test_with_nothing_new_to_push_a_ready_pull_request_stays_ready(run, repo):
    git("push", "-q", "origin", BRANCH, cwd=repo)
    run.data[OPEN_PR] = [{"number": 12, "draft": False, "body": ""}]

    deliver(run, repo, package(repo))

    assert not [call for call in run.writes() if call[0] == "pr"]


def test_a_branch_with_nothing_beyond_development_is_not_delivered(run, repo):
    git("switch", "-q", "development", cwd=repo)
    git("branch", "-q", "-f", BRANCH, "development", cwd=repo)

    outputs = deliver(run, repo, package(repo))

    assert outputs == {"pr": "", "sha": "", "complete": "false"}
    assert run.writes() == []
    assert pushed(repo) == ""


@pytest.mark.parametrize(
    "runs, result",
    [
        ([{"status": "completed", "conclusion": "success"}], "success"),
        ([{"status": "completed", "conclusion": "failure"}], "failure"),
        ([{"status": "in_progress", "conclusion": None}], "timeout"),
        ([], "timeout"),
    ],
)
def test_ci_is_read_from_the_run_of_the_pushed_commit(run, runs, result):
    path = f"{ROOT_PATH}/actions/workflows/ci.yml/runs?head_sha=abc&event=pull_request"
    run.data[path] = {"workflow_runs": runs}

    run("factory_publish", "ci", "--repo", REPO, "--sha", "abc", "--timeout", 0, "--interval", 0)

    assert run.outputs() == {"ci": result}


def test_ready_marks_the_pull_request(run):
    run("factory_publish", "ready", "--repo", REPO, "--pr", 12)

    assert run.writes() == [["pr", "ready", "12", "--repo", REPO]]


def comment(run, folder, **facts):
    facts = {
        "agent": "success",
        "publish": "true",
        "why": "",
        "delivered": "success",
        "pr": "12",
        "ci": "success",
        "ready": "success",
    } | facts
    flags = [part for name, value in facts.items() for part in (f"--{name}", value)]
    run(
        "factory_publish",
        "report",
        *("--repo", REPO, "--number", 7, "--owner", "owner", "--package", folder),
        *("--run-url", "https://run"),
        *flags,
    )
    (body,) = run.comments(7)
    return body


def test_the_comment_holds_the_outcome_the_skipped_tickets_and_the_handoff(run, repo):
    run.data[SUB_ISSUES] = [issue(8), issue(9)]
    folder = package(
        repo,
        report(False, "one ticket is left", t8="done", t9="skipped"),
        **{"handoff.md": "Next: #9\n"},
    )

    body = comment(run, folder, ci="", ready="skipped")

    assert body.startswith("@owner")
    assert "#12 stays a draft: one ticket is left" in body
    assert "- #9 (skipped): because t9" in body
    assert "#8 (" not in body
    assert body.endswith("<!-- factory-handoff -->\nNext: #9")


@pytest.mark.parametrize(
    "facts, outcome",
    [
        ({}, "#12 is ready for review"),
        ({"ci": "failure", "ready": "skipped"}, "stays a draft: CI did not pass"),
        ({"ci": "timeout", "ready": "skipped"}, "stays a draft: CI did not finish in time"),
        ({"agent": "failure", "ci": "", "ready": "skipped"}, "stays a draft: the run did not"),
        ({"ready": "failure"}, "stays a draft: marking it ready failed"),
        ({"pr": "", "ci": "", "ready": "skipped"}, "nothing to deliver"),
        ({"delivered": "failure", "pr": "", "ci": ""}, "Publishing failed"),
        ({"publish": "", "delivered": "skipped", "pr": ""}, "no checked package"),
    ],
)
def test_the_comment_says_how_the_run_ended(run, repo, facts, outcome):
    assert outcome in comment(run, package(repo, report()), **facts)


@pytest.mark.parametrize(
    "why, outcome",
    [
        ("`docs/adr/`, `GLOSSARY.md`", "the run changed `docs/adr/`, `GLOSSARY.md`."),
        ("", "Nothing from this run was published."),
    ],
)
def test_nothing_the_agent_wrote_is_in_the_comment_when_it_is_withheld(run, repo, why, outcome):
    folder = package(repo, report(False, "agent text"), **{"handoff.md": "agent handoff"})

    body = comment(run, folder, publish="false", why=why, delivered="skipped", pr="", ci="")

    assert outcome in body
    assert "agent" not in body.replace("https://run", "")


def test_an_unreadable_report_is_named_in_the_comment(run, repo):
    body = comment(run, package(repo, "not json"), ci="", ready="skipped")

    assert "the report of the run is missing or unreadable" in body
