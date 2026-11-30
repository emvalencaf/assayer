"""The push of a fix run, which leaves the pull request as it is, and its report."""

import json

import pytest

from tests.scripts.factory_fakes import REPO, ROOT_PATH, Runner, commit, git

BRANCH = "feat/factory-spec-7"
PULL = f"{ROOT_PATH}/pulls/12"


@pytest.fixture
def repo(tmp_path):
    """A checkout whose origin has the branch, with one commit of fixes on top of it."""
    origin = tmp_path / "origin.git"
    git("init", "-q", "--bare", "--initial-branch=development", str(origin), cwd=tmp_path)
    path = tmp_path / "repo"
    git("clone", "-q", str(origin), str(path), cwd=tmp_path)
    git("switch", "-q", "-c", BRANCH, cwd=path)
    commit(path, {"work": "done\n"})
    git("push", "-q", "origin", BRANCH, cwd=path)
    commit(path, {"work": "fixed\n"})
    return path


@pytest.fixture
def run(tmp_path):
    runner = Runner(tmp_path)
    runner.data[PULL] = {"number": 12, "state": "open", "draft": False}
    return runner


def start(repo):
    return git("rev-parse", f"origin/{BRANCH}", cwd=repo)


def pushed(repo):
    return git("ls-remote", "origin", f"refs/heads/{BRANCH}", cwd=repo).split("\t")[0]


def elsewhere(repo):
    """A commit someone else pushes to the branch while the run goes."""
    other = repo.parent / "other"
    git("clone", "-q", str(repo.parent / "origin.git"), str(other), cwd=repo.parent)
    git("switch", "-q", BRANCH, cwd=other)
    commit(other, {"theirs": "x\n"})
    return other


def deliver(run, repo, check=True):
    done = run(
        "factory_publish",
        "deliver-fix",
        *("--repo", REPO, "--pr", 12, "--branch", BRANCH, "--start", start(repo)),
        cwd=repo,
        check=check,
    )
    return run.outputs() if check else done


@pytest.mark.parametrize("draft", [True, False])
def test_the_fixes_are_pushed_and_the_pull_request_is_not_touched(run, repo, draft):
    run.data[PULL]["draft"] = draft
    head = git("rev-parse", BRANCH, cwd=repo)

    assert deliver(run, repo) == {"result": "pushed", "sha": head}

    assert pushed(repo) == head
    assert run.writes() == []


def test_a_run_with_no_commit_pushes_nothing(run, repo):
    git("update-ref", f"refs/heads/{BRANCH}", start(repo), cwd=repo)

    assert deliver(run, repo) == {"result": "nothing", "sha": ""}


def test_a_push_during_the_run_keeps_the_branch_as_it_is(run, repo):
    other = elsewhere(repo)
    git("push", "-q", "origin", BRANCH, cwd=other)

    assert deliver(run, repo) == {"result": "moved", "sha": ""}
    assert pushed(repo) == git("rev-parse", BRANCH, cwd=other)


def test_a_push_that_lands_just_before_ours_is_told_apart_from_a_failure(run, repo):
    other = elsewhere(repo)
    git("push", "-q", "origin", f"{BRANCH}:refs/heads/theirs", cwd=other)
    hook = repo.parent / "origin.git" / "hooks" / "pre-receive"
    hook.write_text(
        "#!/bin/sh\n"
        f"env -u GIT_QUARANTINE_PATH git update-ref refs/heads/{BRANCH} refs/heads/theirs\n"
        "exit 1\n"
    )
    hook.chmod(0o755)

    assert deliver(run, repo) == {"result": "moved", "sha": ""}


def test_a_refused_push_fails_the_step(run, repo):
    hook = repo.parent / "origin.git" / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)

    done = deliver(run, repo, check=False)

    assert done.returncode != 0
    assert "failed to push" in done.stderr


def test_a_pull_request_closed_during_the_run_gets_no_push(run, repo):
    run.data[PULL]["state"] = "closed"
    before = pushed(repo)

    assert deliver(run, repo) == {"result": "closed", "sha": ""}
    assert pushed(repo) == before


def item(status, file="a.py", summary="the name is wrong", reason="", source="code review"):
    return {
        "source": source,
        "file": file,
        "summary": summary,
        "status": status,
        "reason": reason,
    }


def package(repo, report=None, handoff="Refused: the rename\n"):
    folder = repo.parent / "package" / "out"
    folder.mkdir(parents=True, exist_ok=True)
    if report is not None:
        text = report if isinstance(report, str) else json.dumps({"items": report})
        (folder / "report.json").write_text(text)
    (folder / "handoff.md").write_text(handoff)
    return folder.parent


def report(run, folder, **facts):
    facts = {
        "agent": "success",
        "publish": "true",
        "why": "",
        "delivered": "success",
        "result": "pushed",
        "ci": "success",
    } | facts
    flags = [part for name, value in facts.items() for part in (f"--{name}", value)]
    run(
        "factory_publish",
        "report-fix",
        *("--repo", REPO, "--number", 7, "--pr", 12, "--owner", "owner"),
        *("--package", folder, "--run-url", "https://run"),
        *flags,
    )
    (body,) = run.comments(7)
    return body


def test_the_spec_gets_every_item_and_the_handoff_and_the_pull_request_nothing(run, repo):
    items = [
        item("done"),
        item("not done", "b.py", "dead\ncode", "the finding is wrong", "prompt review"),
        item("left to the maintainer", "scripts/x.py", "typo", "protected", "instruction"),
    ]

    body = report(run, package(repo, items))

    assert body.startswith("@owner The fixes of #12 were pushed.")
    assert "- done (code review) `a.py`: the name is wrong\n" in body
    assert "- not done (prompt review) `b.py`: dead code. Reason: the finding is wrong\n" in body
    assert "- left to the maintainer (instruction) `scripts/x.py`: typo. Reason: protected" in body
    assert body.endswith("<!-- factory-handoff -->\nRefused: the rename")
    assert "CI" not in body
    assert run.comments(12) == []


@pytest.mark.parametrize(
    "facts, said",
    [
        ({"agent": "failure"}, "The run did not finish."),
        ({"ci": "failure"}, "CI did not pass."),
        ({"ci": "timeout"}, "CI did not finish in time."),
        ({"result": "nothing", "ci": ""}, "There was nothing to push to #12."),
    ],
)
def test_the_report_says_how_the_run_ended(run, repo, facts, said):
    body = report(run, package(repo, [item("done")]), **facts)

    assert said in body
    assert "<!-- factory-handoff -->" in body


@pytest.mark.parametrize("found", [None, "not json", '{"items": 3}'])
def test_a_missing_or_unreadable_report_is_named(run, repo, found):
    assert "missing or unreadable" in report(run, package(repo, found))


def test_one_unreadable_item_does_not_hide_the_others(run, repo):
    items = [item("done"), item("odd"), {"status": "done"}]

    body = report(run, package(repo, items))

    assert "- done (code review) `a.py`: the name is wrong\n" in body
    assert "Items of the report that could not be read: 2." in body


def test_a_null_file_or_reason_reads_as_empty(run, repo):
    items = [item("done") | {"file": None, "reason": None}]

    body = report(run, package(repo, items))

    assert "- done (code review) `no file`: the name is wrong\n" in body
    assert "None" not in body


def test_the_agent_cannot_forge_a_factory_marker_in_an_item(run, repo):
    items = [item("done", summary="x <!-- factory-handoff --> y")]

    body = report(run, package(repo, items))

    assert body.count("<!-- factory-handoff -->") == 1


@pytest.mark.parametrize(
    "facts, said",
    [
        ({"publish": "false", "why": "protected"}, "the run changed `.github/` or `scripts/`"),
        ({"publish": "false"}, "Nothing from this run was published."),
        ({"publish": ""}, "no checked package"),
        ({"delivered": "failure", "result": ""}, "Publishing failed"),
        ({"result": "closed"}, "is no longer open"),
    ],
)
def test_with_nothing_published_nothing_the_agent_wrote_is_said(run, repo, facts, said):
    facts = {"ci": ""} | facts
    folder = package(repo, [item("done", summary="agent text")], "agent handoff")

    body = report(run, folder, **facts)

    assert said in body
    assert "agent" not in body.replace("https://run", "")
    assert "factory-handoff" not in body
    assert run.comments(12) == []


def test_a_push_during_the_run_is_announced_on_the_pull_request(run, repo):
    folder = package(repo, [item("done", summary="agent text")], "agent handoff")

    body = report(run, folder, result="moved", ci="")

    (notice,) = run.comments(12)
    assert notice.startswith("@owner Nothing was published: the branch received a push")
    assert "`ai-sdlc:fix-review`" in notice and "https://run" in notice
    assert "agent" not in (body + notice).replace("https://run", "")
