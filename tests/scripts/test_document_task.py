"""The documentation task: what its agent reads, and what may be published."""

import json

import pytest

from tests.scripts.factory_fakes import Runner, commit, git

BRANCH = "chore/release-1.2.3"
# assembled here, so that this file holds no credential format
TOKEN = "ghp_" + "a1B2" * 9


@pytest.fixture
def repo(tmp_path):
    """development with a wiki and a README, and the release branch with a version bump."""
    path = tmp_path / "repo"
    path.mkdir()
    git("init", "-q", "--initial-branch=development", cwd=path)
    commit(
        path,
        {
            "README.md": "readme\n",
            ".wiki/index.md": "wiki\n",
            "GLOSSARY.md": "terms\n",
            "CLAUDE.md": "rules\n",
            ".gitignore": ".release/\n",
        },
    )
    git("update-ref", "refs/remotes/origin/development", "HEAD", cwd=path)
    git("switch", "-q", "-c", BRANCH, cwd=path)
    commit(path, {"pyproject.toml": "version\n"})
    return path


@pytest.fixture
def run(tmp_path):
    return Runner(tmp_path)


def head_of(repo):
    return git("rev-parse", "HEAD", cwd=repo)


def write(repo, name, text):
    file = repo / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)


def pack(run, repo, check=True):
    package = repo.parent / "package"
    done = run(
        "document_task",
        "pack",
        *("--head", head_of(repo), "--head-ref", BRANCH),
        *("--package", package, "--findings", repo.parent / "findings.json"),
        *("--author-name", "app[bot]", "--author-email", "1+app[bot]@users.noreply.github.com"),
        cwd=repo,
        check=check,
    )
    return done, package


def found(repo):
    return json.loads((repo.parent / "findings.json").read_text())


@pytest.mark.parametrize("other, release", [(None, "true"), ("assayer/x.py", "false")])
def test_the_scope_says_whether_the_pull_request_prepares_a_release(run, repo, other, release):
    base = git("rev-parse", "development", cwd=repo)
    if other:
        commit(repo, {other: "code\n"})

    run(
        "document_task",
        "scope",
        *("--base", base, "--head", head_of(repo), "--head-ref", BRANCH),
        cwd=repo,
    )

    assert run.outputs() == {"release": release}


def test_the_agent_reads_what_changed_since_the_latest_release_tag(run, repo):
    git("switch", "-q", "-c", "released", "development", cwd=repo)
    commit(repo, {"old": "first release\n"})
    git("tag", "v0.2.0", cwd=repo)
    # tagged on a side branch, so not an ancestor of the release branch
    commit(repo, {"old": "second release\n"})
    git("tag", "v0.10.0", cwd=repo)
    git("tag", "v9.0.0-rc1", cwd=repo)
    git("switch", "-q", BRANCH, cwd=repo)
    commit(repo, {"feature": "added\n"}, "feat(x): add the feature")

    run("document_task", "inputs", "--head", head_of(repo), "--out", ".release", cwd=repo)

    read = {file.name: file.read_text() for file in (repo / ".release").iterdir()}
    assert read["since.txt"] == "v0.10.0\n"
    assert "+added" in read["diff.patch"]
    assert "-second release" in read["diff.patch"]
    assert "A\tfeature" in read["files.txt"]
    assert "feat(x): add the feature" in read["commits.txt"]


def test_with_no_release_tag_there_is_nothing_to_compare_with(run, repo):
    done = run(
        "document_task",
        "inputs",
        *("--head", head_of(repo), "--out", ".release"),
        cwd=repo,
        check=False,
    )

    assert done.returncode
    assert "no release tag" in done.stderr


def test_the_documentation_is_committed_and_packed(run, repo):
    head = head_of(repo)
    write(repo, "README.md", "new readme\n")
    write(repo, ".wiki/factory/task.md", "page\n")

    _, package = pack(run, repo)

    assert run.outputs() == {"publish": "true"}
    commit_id = (package / "head").read_text()
    assert git("rev-parse", f"{commit_id}^", cwd=repo) == head
    assert (package / "commits.bundle").is_file()
    changed = git("diff", "--name-only", head, commit_id, cwd=repo).split()
    assert changed == [".wiki/factory/task.md", "README.md"]
    message = git("log", "-1", "--format=%B", commit_id, cwd=repo)
    assert message.startswith("docs(release): document the changes of 1.2.3\n\n")
    assert "\nCo-Authored-By: Claude Sonnet <noreply@anthropic.com>" in message
    author = git("log", "-1", "--format=%an <%ae>", commit_id, cwd=repo)
    assert author == "app[bot] <1+app[bot]@users.noreply.github.com>"
    assert found(repo) == []


def test_with_nothing_to_document_the_run_succeeds_without_a_commit(run, repo):
    head = head_of(repo)

    _, package = pack(run, repo)

    assert run.outputs() == {"publish": "false"}
    assert not package.exists()
    assert head_of(repo) == head


@pytest.mark.parametrize(
    "path", ["GLOSSARY.md", "docs/adr/0009-new.md", "scripts/tool.py", ".release-notes"]
)
def test_a_change_outside_the_wiki_and_the_readme_publishes_nothing(run, repo, path):
    write(repo, "README.md", "new readme\n")
    write(repo, path, "changed\n")

    done, package = pack(run, repo, check=False)

    assert done.returncode
    assert path in done.stderr
    assert run.outputs().get("publish") != "true"
    assert not package.exists()


def test_a_link_in_the_wiki_publishes_nothing(run, repo):
    (repo / ".wiki" / "link.md").symlink_to("/etc/hostname")

    done, package = pack(run, repo, check=False)

    assert done.returncode
    assert not package.exists()


def test_what_the_action_writes_from_the_base_branch_does_not_block_or_get_published(run, repo):
    head = head_of(repo)
    write(repo, "CLAUDE.md", "the rules of the base branch\n")
    write(repo, ".claude-pr/CLAUDE.md", "rules\n")
    write(repo, ".claude/settings.json", "{}\n")
    write(repo, "README.md", "new readme\n")

    _, package = pack(run, repo)

    commit_id = (package / "head").read_text()
    assert git("diff", "--name-only", head, commit_id, cwd=repo) == "README.md"


def test_a_secret_withholds_everything_and_goes_to_the_findings(run, repo):
    write(repo, ".wiki/index.md", f"{TOKEN}\n")

    done, package = pack(run, repo)

    assert run.outputs() == {"publish": "false"}
    assert not package.exists()
    assert found(repo)[0][0] == "GitHub token format"
    assert TOKEN not in (repo.parent / "findings.json").read_text() + done.stdout + done.stderr


def publisher(repo, tmp_path):
    """A clean checkout of the release branch, as the publishing job has it."""
    elsewhere = tmp_path / "publisher"
    git("clone", "-q", "--branch", BRANCH, str(repo), str(elsewhere), cwd=tmp_path)
    return elsewhere


def unpack(run, checkout, head, package, findings, check=True):
    return run(
        "document_task",
        "unpack",
        *("--head", head, "--package", package, "--findings", findings),
        cwd=checkout,
        check=check,
    )


def test_the_publishing_job_accepts_the_packed_commit(run, repo, tmp_path):
    head = head_of(repo)
    elsewhere = publisher(repo, tmp_path)
    write(repo, "README.md", "new readme\n")
    _, package = pack(run, repo)

    unpack(run, elsewhere, head, package, tmp_path / "second.json")

    assert run.outputs() == {"publish": "true", "commit": (package / "head").read_text()}


def forge(repo, tmp_path, head):
    """A package of what the repository holds on top of the head, which no pack examined."""
    package = tmp_path / "forged"
    package.mkdir()
    (package / "head").write_text(head_of(repo))
    git("bundle", "create", str(package / "commits.bundle"), "HEAD", f"^{head}", cwd=repo)
    return package


@pytest.mark.parametrize(
    "commits",
    [[{"scripts/tool.py": "x\n"}], [{"README.md": "one\n"}, {"README.md": "two\n"}]],
    ids=["outside", "two commits"],
)
def test_the_publishing_job_fails_on_a_commit_it_may_not_push(run, repo, tmp_path, commits):
    head = head_of(repo)
    elsewhere = publisher(repo, tmp_path)
    for files in commits:
        commit(repo, files)
    package = forge(repo, tmp_path, head)

    done = unpack(run, elsewhere, head, package, tmp_path / "second.json", check=False)

    assert done.returncode
    assert "nothing is published" in done.stderr
    assert run.outputs().get("publish") != "true"


def test_the_publishing_job_withholds_a_secret_without_saying_so(run, repo, tmp_path):
    head = head_of(repo)
    elsewhere = publisher(repo, tmp_path)
    commit(repo, {"README.md": f"{TOKEN}\n"})
    package = forge(repo, tmp_path, head)

    done = unpack(run, elsewhere, head, package, tmp_path / "second.json")

    assert run.outputs()["publish"] == "false"
    assert TOKEN not in done.stdout + done.stderr
    assert json.loads((tmp_path / "second.json").read_text())[0][0] == "GitHub token format"


def test_the_commit_is_pushed_to_the_release_branch_only(run, repo, tmp_path):
    elsewhere = publisher(repo, tmp_path)
    git("switch", "-q", "development", cwd=repo)
    commit_id = commit(elsewhere, {"README.md": "new readme\n"})

    run("document_task", "push", "--commit", commit_id, "--branch", BRANCH, cwd=elsewhere)
    refused = run(
        "document_task",
        "push",
        *("--commit", commit_id, "--branch", "development"),
        cwd=elsewhere,
        check=False,
    )

    assert git("rev-parse", BRANCH, cwd=repo) == commit_id
    assert refused.returncode
    assert git("rev-parse", "development", cwd=repo) != commit_id
