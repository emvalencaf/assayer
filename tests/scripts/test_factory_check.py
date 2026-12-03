"""What may leave the runner: no secret, and no change of the run to a protected path."""

import json

import pytest

from tests.scripts.factory_fakes import Runner, commit, git

BRANCH = "feat/factory-spec-7"
# assembled here, so that this file holds no credential format
TOKEN = "ghp_" + "a1B2" * 9


@pytest.fixture
def repo(tmp_path):
    """development with a file in each protected path, and the branch cut from it."""
    path = tmp_path / "repo"
    path.mkdir()
    git("init", "-q", "--initial-branch=development", cwd=path)
    protected = ("scripts/tool", ".github/ci", "docs/adr/0001.md", "GLOSSARY.md")
    commit(path, {**dict.fromkeys(protected, "one\n"), ".gitignore": ".factory/\n"})
    git("switch", "-q", "-c", BRANCH, cwd=path)
    return path


@pytest.fixture
def run(tmp_path):
    return Runner(tmp_path)


def sha(repo, ref):
    return git("rev-parse", ref, cwd=repo)


def pack(run, repo, start, dev):
    package = repo.parent / "package"
    run(
        "factory_check",
        "pack",
        *("--branch", BRANCH, "--start", start, "--dev", dev),
        *("--out", ".factory/out", "--package", package),
        *("--findings", repo.parent / "findings.json"),
        cwd=repo,
    )
    return run.outputs(), package


def found(repo):
    return json.loads((repo.parent / "findings.json").read_text())


def out(repo, name, text):
    folder = repo / ".factory" / "out"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text)


def test_clean_work_is_packed_with_the_texts(run, repo):
    base = sha(repo, "HEAD")
    head = commit(repo, {"work": "done\n"})
    out(repo, "handoff.md", "Left to do\n")

    outputs, package = pack(run, repo, base, base)

    assert outputs == {"publish": "true", "why": ""}
    assert (package / "head").read_text() == head
    assert (package / "commits.bundle").is_file()
    assert (package / "out" / "handoff.md").read_text() == "Left to do\n"
    assert found(repo) == []


def test_a_run_with_no_commit_still_hands_over_its_texts(run, repo):
    base = sha(repo, "HEAD")
    out(repo, "handoff.md", "Nothing built\n")

    outputs, package = pack(run, repo, base, base)

    assert outputs["publish"] == "true"
    assert not (package / "commits.bundle").exists()


@pytest.mark.parametrize(
    "files, message",
    [({"work": f"{TOKEN}\n"}, "change"), ({"work": "x\n"}, f"use {TOKEN}")],
)
def test_a_secret_in_a_commit_withholds_everything_without_saying_why(run, repo, files, message):
    base = sha(repo, "HEAD")
    commit(repo, files, message)

    outputs, package = pack(run, repo, base, base)

    assert outputs == {"publish": "false", "why": ""}
    assert not package.exists()
    assert found(repo)[0][0] == "GitHub token format"
    assert TOKEN not in (repo.parent / "findings.json").read_text()


def test_a_secret_that_a_later_commit_removes_is_still_found(run, repo):
    base = sha(repo, "HEAD")
    commit(repo, {"work": f"{TOKEN}\n"})
    commit(repo, {"work": "clean\n"})

    assert pack(run, repo, base, base)[0]["publish"] == "false"


def test_a_secret_in_a_text_is_found(run, repo):
    base = sha(repo, "HEAD")
    out(repo, "pr-body.md", f"the value is {TOKEN}\n")

    outputs, _ = pack(run, repo, base, base)

    assert outputs["publish"] == "false"
    assert found(repo) == [["GitHub token format", "pr-body.md"]]


def test_a_linked_text_is_not_read(run, repo):
    base = sha(repo, "HEAD")
    (repo.parent / "outside").write_text("outside the checkout\n")
    out(repo, "handoff.md", "")
    (repo / ".factory" / "out" / "handoff.md").unlink()
    (repo / ".factory" / "out" / "handoff.md").symlink_to(repo.parent / "outside")

    _, package = pack(run, repo, base, base)

    assert not (package / "out" / "handoff.md").exists()


@pytest.mark.parametrize(
    "path, named",
    [
        ("scripts/tool", "scripts/"),
        (".github/ci", ".github/"),
        (".github/workflows/new.yml", ".github/"),
        ("docs/adr/0001.md", "docs/adr/"),
        ("docs/adr/0002.md", "docs/adr/"),
        ("GLOSSARY.md", "GLOSSARY.md"),
    ],
)
def test_a_change_of_the_run_to_a_protected_path_publishes_nothing(run, repo, path, named):
    base = sha(repo, "HEAD")
    commit(repo, {path: "two\n"})

    outputs, package = pack(run, repo, base, base)

    assert outputs == {"publish": "false", "why": f"`{named}`"}
    assert not package.exists()


@pytest.mark.parametrize("path", ["docs/adr/0001.md", "GLOSSARY.md"])
def test_deleting_a_protected_file_publishes_nothing(run, repo, path):
    base = sha(repo, "HEAD")
    (repo / path).unlink()
    commit(repo, {})

    assert pack(run, repo, base, base)[0]["publish"] == "false"


def test_every_protected_path_the_run_changed_is_named_once(run, repo):
    base = sha(repo, "HEAD")
    commit(repo, {"GLOSSARY.md": "two\n", "scripts/tool": "two\n", "scripts/new": "new\n"})

    assert pack(run, repo, base, base)[0]["why"] == "`scripts/`, `GLOSSARY.md`"


@pytest.mark.parametrize("path", ["docs/guide.md", "docs/adr-notes.md", "src/GLOSSARY.md"])
def test_a_path_that_only_resembles_a_protected_one_is_published(run, repo, path):
    base = sha(repo, "HEAD")
    commit(repo, {path: "new\n"})

    assert pack(run, repo, base, base)[0]["publish"] == "true"


def test_the_maintainers_commits_and_development_do_not_count(run, repo):
    maintainer = commit(repo, {"scripts/tool": "by the maintainer\n"})
    git("switch", "-q", "development", cwd=repo)
    dev = commit(repo, {".github/ci": "on development\n"})
    git("switch", "-q", BRANCH, cwd=repo)
    git("merge", "-q", "--no-edit", "development", cwd=repo)
    commit(repo, {"work": "done\n"})

    assert pack(run, repo, maintainer, dev)[0]["publish"] == "true"


def test_a_run_that_did_not_merge_development_is_not_blamed_for_it(run, repo):
    maintainer = commit(repo, {"work": "one\n"})
    git("switch", "-q", "development", cwd=repo)
    dev = commit(repo, {"scripts/tool": "on development\n"})
    git("switch", "-q", BRANCH, cwd=repo)
    commit(repo, {"work": "two\n"})

    assert pack(run, repo, maintainer, dev)[0]["publish"] == "true"


@pytest.mark.parametrize("secret", [False, True])
def test_what_was_packed_is_examined_again_where_it_is_published(run, repo, tmp_path, secret):
    base = sha(repo, "HEAD")
    head = commit(repo, {"work": "done\n"})
    _, package = pack(run, repo, base, base)
    if secret:
        (package / "out").mkdir(exist_ok=True)
        (package / "out" / "handoff.md").write_text(TOKEN)
    elsewhere = tmp_path / "publisher"
    git("clone", "-q", "--branch=development", str(repo), str(elsewhere), cwd=tmp_path)
    git("update-ref", f"refs/heads/{BRANCH}", base, cwd=elsewhere)

    run(
        "factory_check",
        "unpack",
        *("--branch", BRANCH, "--start", base, "--dev", base, "--package", package),
        cwd=elsewhere,
    )

    assert run.outputs()["publish"] == ("false" if secret else "true")
    assert sha(elsewhere, BRANCH) == head


def behind_development(repo):
    """The branch with one commit, and a development that added a script and changed one."""
    start = commit(repo, {"work": "one\n"})
    git("switch", "-q", "development", cwd=repo)
    dev = commit(repo, {"scripts/tool": "newer\n", "scripts/added": "new\n"})
    git("switch", "-q", BRANCH, cwd=repo)
    git("merge", "-q", "--no-edit", "development", cwd=repo)
    return start, dev


@pytest.mark.parametrize("path, content", [("scripts/added", None), ("scripts/tool", "one\n")])
def test_undoing_what_development_brought_is_a_change_of_the_run(run, repo, path, content):
    start, dev = behind_development(repo)
    if content is None:
        (repo / path).unlink()
        commit(repo, {})
    else:
        commit(repo, {path: content})

    assert pack(run, repo, start, dev)[0] == {"publish": "false", "why": "`scripts/`"}


def test_the_second_check_hands_its_findings_to_the_alert(run, repo, tmp_path):
    base = sha(repo, "HEAD")
    commit(repo, {"work": "done\n"})
    _, package = pack(run, repo, base, base)
    (package / "out" / "handoff.md").write_text(TOKEN)
    findings = tmp_path / "second.json"

    run(
        "factory_check",
        "unpack",
        *("--branch", BRANCH, "--start", base, "--dev", base, "--package", package),
        *("--findings", findings),
        cwd=repo,
    )

    assert json.loads(findings.read_text()) == [["GitHub token format", "handoff.md"]]
