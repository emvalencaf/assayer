"""What a merge into master or a version tag releases, and what stops it."""

import functools
import hashlib
import io
import json
import threading
import zipfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from .factory_fakes import REPO, ROOT_PATH, Runner, commit, git

RELEASES = f"{ROOT_PATH}/releases?per_page=100"


def project(version, dependencies=("numpy",), extras=None):
    extras = extras or {"yaml": ["pyyaml"]}
    optional = "".join(f"{name} = {json.dumps(list(of))}\n" for name, of in extras.items())
    return (
        f'[project]\nname = "demo"\nversion = "{version}"\n'
        f"dependencies = {json.dumps(list(dependencies))}\n"
        f"[project.optional-dependencies]\n{optional}"
    )


def changelog(*versions):
    sections = "".join(f"## [{v}] - 2026-01-01\n\n- notes of {v}\n\n" for v in versions)
    return f"# Changelog\n\n## [Unreleased]\n\n{sections}"


def files(version, *versions, **of_project):
    return {
        "pyproject.toml": project(version, **of_project),
        "CHANGELOG.md": changelog(*(versions or (version,))),
        "assayer/__init__.py": "",
    }


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class World:
    """A repository on master, the gh it talks to and the package index it asks."""

    def __init__(self, tmp_path):
        self.repo = tmp_path / "repo"
        self.repo.mkdir()
        git("init", "-q", "-b", "master", cwd=self.repo)
        home = tmp_path / "home"
        home.mkdir()
        self.run = Runner(home)
        self.run.data[RELEASES] = []
        runs = f"{ROOT_PATH}/actions/workflows/publish.yml/runs?branch=master&per_page=50"
        self.run.data[runs] = {"workflow_runs": []}
        self.index = tmp_path / "index"
        self.index.mkdir()
        handler = functools.partial(Quiet, directory=str(self.index))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.summary = tmp_path / "summary"
        self.run.env |= {"PYPI_URL": self.url, "GITHUB_STEP_SUMMARY": str(self.summary)}

    def commit(self, changes, tag=None):
        sha = commit(self.repo, changes)
        if tag:
            git("tag", tag, cwd=self.repo)
        return sha

    def publish(self, version, contents):
        """Put ``{filename: bytes}`` on the stand-in index as the release ``version``."""
        urls = []
        for name, data in contents.items():
            (self.index / name).write_bytes(data)
            digest = hashlib.sha256(data).hexdigest()
            urls.append(
                {"filename": name, "url": f"{self.url}/{name}", "digests": {"sha256": digest}}
            )
        page = self.index / "pypi" / "llm-assayer-eval" / version
        page.mkdir(parents=True)
        (page / "json").write_text(json.dumps({"urls": urls}))

    def __call__(self, *args, **kwargs):
        return self.run("release", *args, cwd=self.repo, **kwargs)

    def plan(self, ref="refs/heads/master", check=True, attempt=1, master="master"):
        sha = git("rev-parse", "HEAD", cwd=self.repo)
        where = ("--repo", REPO, "--ref", ref, "--sha", sha, "--master", master)
        return self("plan", *where, "--attempt", attempt, check=check)

    def upload_check(self, ref="refs/heads/master", check=True):
        where = ("--repo", REPO, "--ref", ref, "--run-number", "5")
        return self("upload-check", *where, "dist", check=check)


@pytest.fixture
def world(tmp_path):
    made = World(tmp_path)
    yield made
    made.server.shutdown()
    made.server.server_close()


def wheel(version, source="", requires=("numpy",)):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("assayer/__init__.py", source)
        metadata = "".join(f"Requires-Dist: {name}\n" for name in requires)
        archive.writestr(f"demo-{version}.dist-info/METADATA", f"Version: {version}\n{metadata}")
    return buffer.getvalue()


def names(version):
    return f"demo-{version}-py3-none-any.whl", f"demo-{version}.tar.gz"


def distribution(version, **of_wheel):
    built, source = names(version)
    return {built: wheel(version, **of_wheel), source: b"sdist " + version.encode()}


# plan: which runs release


def test_a_merge_with_a_version_that_has_no_tag_publishes(world):
    world.commit(files("0.1.0"), tag="v0.1.0")
    world.commit(files("0.2.0", "0.2.0", "0.1.0"))

    world.plan()

    assert world.run.outputs() == {"mode": "publish", "version": "0.2.0"}


def test_a_merge_with_a_tagged_version_publishes_nothing(world):
    world.commit(files("0.1.0"), tag="v0.1.0")
    world.commit({"README.md": "words"})

    world.plan()

    assert world.run.outputs()["mode"] == "none"


def test_a_hand_pushed_tag_publishes(world):
    world.commit(files("0.2.0"), tag="v0.2.0")

    world.plan(ref="refs/tags/v0.2.0")

    assert world.run.outputs()["mode"] == "publish"


def test_a_tag_that_differs_from_the_version_is_refused(world):
    world.commit(files("0.2.0"), tag="v0.3.0")

    done = world.plan(ref="refs/tags/v0.3.0", check=False)

    assert done.returncode == 1
    assert "tag v0.3.0 does not match the version 0.2.0" in done.stdout


def test_a_commit_that_is_not_on_master_is_refused(world):
    world.commit(files("0.1.0"))
    git("switch", "-q", "-c", "side", cwd=world.repo)
    world.commit(files("0.2.0"), tag="v0.2.0")

    done = world.plan(ref="refs/tags/v0.2.0", check=False)

    assert done.returncode == 1
    assert "is not on master" in done.stdout


def test_a_git_failure_is_not_reported_as_a_commit_off_master(world):
    world.commit(files("0.2.0"))

    done = world.plan(master="origin/absent", check=False)

    assert done.returncode == 1
    assert "git merge-base failed" in done.stdout
    assert "is not on master" not in done.stdout


def test_a_refusal_is_written_once_as_an_annotation(world):
    world.commit(files("0.2.0", "0.1.0"))

    done = world.plan(check=False)

    assert (done.stdout + done.stderr).count("no '## [0.2.0]' section") == 1
    assert done.stdout.startswith("::error::")


def test_a_version_without_a_changelog_section_is_refused(world):
    world.commit(files("0.2.0", "0.1.0"))

    done = world.plan(check=False)

    assert done.returncode == 1
    assert "no '## [0.2.0]' section" in done.stdout


@pytest.mark.parametrize(
    ("latest", "version"),
    [("0.10.0", "0.9.1"), ("0.2.0", "0.2.0rc1"), ("1.0.0", "0.9.0")],
)
def test_a_version_lower_than_the_latest_tag_is_refused(world, latest, version):
    world.commit(files(latest), tag=f"v{latest}")
    world.commit(files(version))

    done = world.plan(check=False)

    assert done.returncode == 1
    assert f"{version} is lower than the latest tag v{latest}" in done.stdout


@pytest.mark.parametrize(("latest", "version"), [("0.9.1", "0.10.0"), ("0.2.0rc1", "0.2.0")])
def test_versions_are_ordered_as_versions_not_as_strings(world, latest, version):
    world.commit(files(latest), tag=f"v{latest}")
    world.commit(files(version))

    world.plan()

    assert world.run.outputs()["mode"] == "publish"


# plan: finishing a release whose upload already happened


def test_a_re_run_completes_a_version_uploaded_but_not_tagged(world):
    world.commit(files("0.2.0"))
    world.publish("0.2.0", distribution("0.2.0"))

    world.plan(attempt=2)

    assert world.run.outputs()["mode"] == "complete"


def test_a_new_run_does_not_tag_a_commit_that_may_not_be_the_one_uploaded(world):
    world.commit(files("0.2.0"))
    world.publish("0.2.0", distribution("0.2.0"))

    done = world.plan(check=False)

    assert done.returncode == 1
    assert "is on the package index but has no tag" in done.stdout


def test_a_tag_on_this_commit_without_a_github_release_is_completed(world):
    world.commit(files("0.2.0"), tag="v0.2.0")
    world.publish("0.2.0", distribution("0.2.0"))

    world.plan()

    assert world.run.outputs()["mode"] == "complete"


@pytest.mark.parametrize("ref", ["refs/heads/master", "refs/tags/v0.2.0"])
def test_a_finished_release_does_nothing(world, ref):
    world.commit(files("0.2.0"), tag="v0.2.0")
    world.publish("0.2.0", distribution("0.2.0"))
    world.run.data[RELEASES] = [release_with(*names("0.2.0"))]

    world.plan(ref=ref)

    assert world.run.outputs()["mode"] == "none"


def release_with(*assets, draft=False):
    listed = [{"name": name, "state": "uploaded"} for name in assets]
    return {"tag_name": "v0.2.0", "draft": draft, "assets": listed}


def test_a_release_that_lacks_a_file_is_completed(world):
    world.commit(files("0.2.0"), tag="v0.2.0")
    world.publish("0.2.0", distribution("0.2.0"))
    world.run.data[RELEASES] = [release_with(names("0.2.0")[0])]

    world.plan()

    assert world.run.outputs()["mode"] == "complete"


def test_a_partial_upload_is_published_again_not_completed(world):
    world.commit(files("0.2.0"))
    built, _ = names("0.2.0")
    world.publish("0.2.0", {built: wheel("0.2.0")})

    world.plan()

    assert world.run.outputs()["mode"] == "publish"


def test_an_index_that_does_not_answer_stops_the_run(world):
    world.commit(files("0.2.0"))
    world.run.env["PYPI_URL"] = "http://127.0.0.1:1"

    done = world.plan(check=False)

    assert done.returncode == 1
    assert "cannot ask the package index" in done.stdout


# the warning about unreleased changes


@pytest.mark.parametrize(
    "change",
    [
        {"assayer/__init__.py": "x = 1\n"},
        {"assayer/new.py": ""},
        {"pyproject.toml": project("0.1.0", dependencies=["numpy", "scipy"])},
        {"pyproject.toml": project("0.1.0", extras={"yaml": ["pyyaml>=6"]})},
        {"pyproject.toml": project("0.1.0", extras={"yaml": ["pyyaml"], "text": ["nltk"]})},
    ],
)
def test_a_merge_warns_about_unreleased_changes(world, change):
    world.commit(files("0.1.0"), tag="v0.1.0")
    world.commit(change)
    # the warning stays while the code is unreleased, whatever the last merge changed
    world.commit({"README.md": "words"})

    done = world.plan()

    assert "::warning" in done.stdout and "since v0.1.0" in done.stdout
    assert "since v0.1.0" in world.summary.read_text()
    assert world.run.outputs()["mode"] == "none"


@pytest.mark.parametrize(
    "change",
    [
        {"README.md": "words"},
        {"tests/test_x.py": ""},
        {"pyproject.toml": project("0.1.0") + "[tool.ruff]\nline-length = 90\n"},
        {"pyproject.toml": project("0.1.0", dependencies=["numpy"], extras={"yaml": ["pyyaml"]})},
    ],
)
def test_no_warning_when_neither_the_package_nor_its_dependencies_differ(world, change):
    world.commit(files("0.1.0"), tag="v0.1.0")
    world.commit(change)

    done = world.plan()

    assert "::warning" not in done.stdout
    assert not world.summary.exists()


def test_no_warning_once_the_version_changes(world):
    world.commit(files("0.1.0"), tag="v0.1.0")
    world.commit({**files("0.2.0"), "assayer/__init__.py": "x = 1\n"})

    done = world.plan()

    assert "::warning" not in done.stdout


# the pull request from development into master

COMMENTS = f"{ROOT_PATH}/issues/7/comments?per_page=100"


def pull_request(world, check=True):
    return world("pull-request", "--repo", REPO, "--number", "7", check=check)


def bot_comment(body, number=11):
    return {"id": number, "body": body, "user": {"login": "github-actions[bot]"}}


def test_the_pull_request_gets_an_annotation_and_a_comment_about_unreleased_changes(world):
    world.commit(files("0.1.0"), tag="v0.1.0")
    world.commit({"assayer/new.py": ""})
    world.run.data[COMMENTS] = []

    done = pull_request(world)

    assert "::warning" in done.stdout
    (body,) = world.run.comments(7)
    assert "since v0.1.0" in body


def test_the_comment_is_updated_rather_than_repeated(world):
    world.commit(files("0.1.0"), tag="v0.1.0")
    world.commit({"assayer/new.py": ""})
    world.run.data[COMMENTS] = [bot_comment("<!-- release-warning -->\nold")]

    pull_request(world)

    ((method, path, fields),) = world.run.writes()
    assert (method, path) == ("PATCH", f"{ROOT_PATH}/issues/comments/11")
    assert "since v0.1.0" in fields["body"]


def test_the_comment_is_removed_once_the_warning_no_longer_applies(world):
    world.commit(files("0.1.0"), tag="v0.1.0")
    world.commit(files("0.2.0"))
    world.run.data[COMMENTS] = [bot_comment("<!-- release-warning -->\nold")]

    pull_request(world)

    assert world.run.writes() == [["DELETE", f"{ROOT_PATH}/issues/comments/11", {}]]


def test_a_missing_changelog_section_is_reported_on_the_pull_request(world):
    world.commit(files("0.1.0"), tag="v0.1.0")
    world.commit(files("0.2.0", "0.1.0"))
    world.run.data[COMMENTS] = []

    done = pull_request(world, check=False)

    assert done.returncode == 1
    assert "no '## [0.2.0]' section" in done.stdout


def test_a_tagged_version_needs_no_changelog_section(world):
    world.commit({**files("0.1.0"), "CHANGELOG.md": changelog()}, tag="v0.1.0")
    world.run.data[COMMENTS] = []

    pull_request(world)

    assert world.run.writes() == []


# the upload


def dist(world, built):
    folder = world.repo / "dist"
    folder.mkdir()
    for name, data in built.items():
        (folder / name).write_bytes(data)
    return folder


def contents(folder):
    return {file.name: file.read_bytes() for file in folder.iterdir()}


def test_a_version_the_index_does_not_have_is_uploaded(world):
    world.commit(files("0.2.0"))
    dist(world, distribution("0.2.0"))

    world.upload_check()

    assert world.run.outputs() == {"upload": "true"}


def test_the_rest_of_a_partial_upload_of_the_same_files_is_uploaded(world):
    world.commit(files("0.2.0"))
    built = distribution("0.2.0")
    dist(world, built)
    name = names("0.2.0")[0]
    world.publish("0.2.0", {name: built[name]})

    world.upload_check()

    assert world.run.outputs() == {"upload": "true"}


def test_files_the_index_already_has_are_not_uploaded_again(world):
    world.commit(files("0.2.0"))
    built = distribution("0.2.0")
    dist(world, built)
    world.publish("0.2.0", built)

    world.upload_check()

    assert world.run.outputs() == {"upload": "false"}


def test_another_build_of_the_version_on_the_index_stops_the_upload(world):
    world.commit(files("0.2.0"))
    dist(world, distribution("0.2.0", source="new"))
    world.publish("0.2.0", distribution("0.2.0"))

    done = world.upload_check(check=False)

    assert done.returncode == 1
    assert "another build" in done.stdout


def master_runs(world, *numbers):
    path = f"{ROOT_PATH}/actions/workflows/publish.yml/runs?branch=master&per_page=50"
    world.run.data[path] = {"workflow_runs": [{"id": n, "run_number": n} for n in numbers]}


def test_a_re_run_of_a_merge_that_a_newer_merge_replaced_uploads_nothing(world):
    world.commit(files("0.2.0"))
    dist(world, distribution("0.2.0"))
    master_runs(world, 6, 5)

    done = world.upload_check(check=False)

    assert done.returncode == 1
    assert "a newer merge into master" in done.stdout


def test_a_hand_pushed_tag_is_not_replaced_by_a_merge(world):
    world.commit(files("0.2.0"), tag="v0.2.0")
    dist(world, distribution("0.2.0"))
    master_runs(world, 6)

    world.upload_check(ref="refs/tags/v0.2.0")

    assert world.run.outputs() == {"upload": "true"}


def test_a_version_overtaken_while_waiting_is_not_uploaded(world):
    world.commit(files("0.3.0"), tag="v0.3.0")
    world.commit(files("0.2.0"))
    dist(world, distribution("0.2.0"))

    done = world.upload_check(check=False)

    assert done.returncode == 1
    assert "lower than the latest tag v0.3.0" in done.stdout


def test_completing_a_release_takes_the_files_of_the_index(world):
    world.commit(files("0.2.0"))
    indexed = {**distribution("0.2.0"), names("0.2.0")[1]: b"the sdist that was uploaded"}
    folder = dist(world, distribution("0.2.0"))
    world.publish("0.2.0", indexed)

    world("verify-published", "dist")

    assert contents(folder) == indexed


@pytest.mark.parametrize("other", [{"source": "x = 1\n"}, {"requires": ("numpy", "scipy")}])
def test_a_commit_that_is_not_what_was_uploaded_is_not_tagged(world, other):
    world.commit(files("0.2.0"))
    dist(world, distribution("0.2.0", **other))
    world.publish("0.2.0", distribution("0.2.0"))

    done = world("verify-published", "dist", check=False)

    assert done.returncode == 1
    assert "from other contents" in done.stdout


# the tag and the GitHub Release

REF = f"{ROOT_PATH}/git/ref/tags/v0.2.0"


def github_release(world, sha="abc", version="0.2.0", check=True):
    world.commit(files(version))
    dist(world, distribution(version))
    return world("github-release", "--repo", REPO, "--sha", sha, "dist", check=check)


def gh_release(world, command):
    return [call for call in world.run.calls() if call[:2] == ["release", command]]


def test_the_tag_and_the_release_are_created_with_the_notes_and_the_files(world):
    github_release(world)

    tag = ["POST", f"{ROOT_PATH}/git/refs", {"ref": "refs/tags/v0.2.0", "sha": "abc"}]
    assert world.run.writes()[0] == tag
    (created,) = gh_release(world, "create")
    assert created[2] == "v0.2.0"
    assert {"--verify-tag", "dist/demo-0.2.0.tar.gz"} <= set(created)
    assert "dist/demo-0.2.0-py3-none-any.whl" in created
    assert "--prerelease" not in created
    assert (world.repo / "notes.md").read_text() == "- notes of 0.2.0\n"


@pytest.mark.parametrize("version", ["0.2.0rc1", "0.2.0a2", "0.2.0.dev1"])
def test_a_pre_release_is_marked_as_one(world, version):
    github_release(world, version=version)

    (created,) = gh_release(world, "create")
    assert "--prerelease" in created


def test_an_existing_tag_is_not_created_again(world):
    world.run.data[REF] = {"object": {"type": "commit", "sha": "abc"}}

    github_release(world)

    assert [call for call in world.run.writes() if call[0] == "POST"] == []
    assert gh_release(world, "create")


def test_an_annotated_tag_is_followed_to_its_commit(world):
    world.run.data[REF] = {"object": {"type": "tag", "sha": "t1"}}
    world.run.data[f"{ROOT_PATH}/git/tags/t1"] = {"object": {"type": "commit", "sha": "abc"}}

    github_release(world)

    assert gh_release(world, "create")


def test_a_tag_on_another_commit_stops_the_release(world):
    world.run.data[REF] = {"object": {"type": "commit", "sha": "other"}}

    done = github_release(world, check=False)

    assert done.returncode == 1
    assert "points to another commit" in done.stdout
    assert world.run.writes() == []


def test_only_what_is_missing_from_a_release_is_completed(world):
    world.run.data[REF] = {"object": {"type": "commit", "sha": "abc"}}
    there = {"name": "demo-0.2.0.tar.gz", "state": "uploaded"}
    world.run.data[RELEASES] = [{"tag_name": "v0.2.0", "draft": True, "assets": [there]}]

    github_release(world)

    assert not gh_release(world, "create")
    (upload,) = gh_release(world, "upload")
    assert "dist/demo-0.2.0-py3-none-any.whl" in upload
    assert "dist/demo-0.2.0.tar.gz" not in upload
    (edit,) = gh_release(world, "edit")
    assert "--draft=false" in edit


# when the tag or the Release cannot be created


@pytest.mark.parametrize("failing", [f"POST {ROOT_PATH}/git/refs", "release create"])
def test_a_failure_after_the_upload_says_how_to_finish_by_hand(world, failing):
    world.run.data[failing] = "error"
    world.run.env["GITHUB_RUN_ID"] = "42"

    done = github_release(world, check=False)

    assert done.returncode == 1
    summary = world.summary.read_text()
    for step in (
        "Re-run the failed jobs",
        "git tag v0.2.0 abc && git push origin v0.2.0",
        f"gh run rerun 42 --repo {REPO} --failed",
    ):
        assert step in summary
    # the workflow token can create the Release once the tag exists
    assert "gh release create" not in summary
    assert "HTTP 502" in done.stdout


# a newer run

RUNS = f"{ROOT_PATH}/actions/workflows/publish.yml/runs?per_page=50"


def jobs_of(world, number, **jobs):
    named = {"publish": "Publish to PyPI", "release": "GitHub Release", "tests": "Tests"}
    world.run.data[f"{ROOT_PATH}/actions/runs/{number}/jobs?per_page=100"] = {
        "jobs": [
            {"name": named[job], "status": status, "conclusion": conclusion}
            for job, (status, conclusion) in jobs.items()
        ]
    }


def cancelled(world, *runs, ref="refs/heads/master", branch="master"):
    if not (world.repo / "pyproject.toml").exists():
        world.commit(files("0.2.0"))
    world.run.data[RUNS] = {
        "workflow_runs": [
            {"id": number, "run_number": number, "status": status, "head_branch": branch}
            for number, status in runs
        ]
    }
    world("supersede", "--repo", REPO, "--run-number", "5", "--ref", ref)
    return [call[1] for call in world.run.writes()]


def cancel_of(number):
    return f"{ROOT_PATH}/actions/runs/{number}/cancel"


def test_an_older_run_waiting_for_approval_is_cancelled(world):
    jobs_of(world, 3, tests=("completed", "success"), publish=("waiting", None))

    assert cancelled(world, (3, "waiting")) == [cancel_of(3)]


def test_an_older_run_still_checking_is_cancelled_before_it_can_wait(world):
    jobs_of(world, 4, tests=("in_progress", None))

    assert cancelled(world, (4, "in_progress")) == [cancel_of(4)]


@pytest.mark.parametrize(
    "jobs",
    [
        {"publish": ("in_progress", None)},
        {"publish": ("completed", "success"), "release": ("queued", None)},
        {"publish": ("completed", "skipped"), "release": ("in_progress", None)},
    ],
)
def test_a_publication_in_progress_is_not_interrupted(world, jobs):
    jobs_of(world, 3, **jobs)

    assert cancelled(world, (3, "in_progress")) == []


def test_a_merge_leaves_the_run_of_the_hand_pushed_tag_of_its_version(world):
    world.commit(files("0.2.0"), tag="v0.2.0")
    jobs_of(world, 3, publish=("waiting", None))

    assert cancelled(world, (3, "waiting"), branch="v0.2.0") == []


@pytest.mark.parametrize(
    ("ref", "branch"), [("refs/heads/master", "v0.1.0"), ("refs/tags/v0.2.0", "v0.2.0")]
)
def test_an_older_tag_run_is_cancelled_by_another_version_or_a_newer_tag(world, ref, branch):
    world.commit(files("0.2.0"), tag="v0.2.0")
    jobs_of(world, 3, publish=("waiting", None))

    assert cancelled(world, (3, "waiting"), ref=ref, branch=branch) == [cancel_of(3)]


def test_finished_newer_and_current_runs_are_left_alone(world):
    assert cancelled(world, (2, "completed"), (5, "in_progress"), (6, "waiting")) == []
