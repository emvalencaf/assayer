# /// script
# requires-python = ">=3.11"
# dependencies = ["packaging"]
# ///
"""The decisions of the publish and release check workflows (CONTRIBUTING.md, "Releasing").

``plan`` says what a push releases: ``publish``, ``complete`` (the package index already has
the version, so only the tag and the GitHub Release are missing) or ``none``. It fails on a
release that must not happen, and warns about unreleased changes after a merge.
``pull-request`` gives that warning on the pull request into master, and reports a version
with no CHANGELOG section. ``supersede`` cancels older runs that have not started publishing,
``verify-published`` and ``upload-check`` compare the build with the package index, and
``github-release`` creates what is missing of the tag and the GitHub Release.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
from enum import StrEnum
from pathlib import Path
from typing import NamedTuple

from factory_github import BOT, api, comment, get, pages, write_outputs
from packaging.version import InvalidVersion, Version
from release_index import (
    IndexUnavailableError,
    download,
    has_distribution,
    indexed_files,
    matches,
    wheel_contents,
)

PACKAGE = "assayer"
WARNING_MARKER = "<!-- release-warning -->"
# the jobs of publish.yml that change something outside the run
PUBLISHING = ("Publish to PyPI", "GitHub Release")


class Mode(StrEnum):
    """What a push releases; publish.yml compares these values."""

    NONE = "none"
    PUBLISH = "publish"
    COMPLETE = "complete"


class Tag(NamedTuple):
    version: Version
    name: str


def fail(message):
    print(f"::error::{message}")
    sys.exit(1)


def gh(*args):
    return subprocess.run(["gh", *args], capture_output=True, text=True)


def is_tag_ref(ref):
    return ref.startswith("refs/tags/")


def git(*args):
    done = subprocess.run(["git", *args], capture_output=True, text=True)
    if done.returncode:
        fail(f"git {args[0]} failed: {done.stderr.strip()}")
    return done.stdout


def project(ref=None):
    """The ``[project]`` table of pyproject.toml, here or at ``ref``."""
    text = git("show", f"{ref}:pyproject.toml") if ref else Path("pyproject.toml").read_text()
    return tomllib.loads(text)["project"]


def version_tags():
    """Every ``v*`` tag that names a version, from the lowest to the highest."""
    found = []
    for tag in git("tag", "--list", "v*").split():
        try:
            found.append(Tag(Version(tag[1:]), tag))
        except InvalidVersion:
            continue
    return sorted(found)


def tag_commit(tag):
    """The commit the tag points to, or None without that tag."""
    done = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}"],
        capture_output=True,
        text=True,
    )
    # 1 is how --quiet says the ref does not exist
    if done.returncode not in (0, 1):
        fail(f"git rev-parse failed: {done.stderr.strip()}")
    return done.stdout.strip() or None


def parse_version(version):
    try:
        return Version(version)
    except InvalidVersion:
        fail(f"the version {version!r} in pyproject.toml is not a valid version")


def check_not_lower(version):
    tags = version_tags()
    if tags and parse_version(version) < tags[-1].version:
        fail(f"the version {version} is lower than the latest tag {tags[-1].name}")


def changelog_section(version):
    """The body of the ``## [version]`` section of CHANGELOG.md, or None without one."""
    text = Path("CHANGELOG.md").read_text()
    section = re.search(
        rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL
    )
    return section[1].strip() if section else None


def missing_section(version):
    return f"CHANGELOG.md has no '## [{version}]' section for the version in pyproject.toml"


def uploaded_assets(release):
    return {asset["name"] for asset in release["assets"] if asset["state"] == "uploaded"}


def releases_of(repo, tag):
    """The GitHub Releases of the tag, drafts included when the token may see them."""
    releases = pages(f"repos/{repo}/releases?per_page=100")
    return [release for release in releases if release["tag_name"] == tag]


def unreleased_changes():
    """What differs from the latest tag while the version is still the tag's, or None."""
    tags = version_tags()
    if not tags:
        return None
    latest, tag = tags[-1]
    now = project()
    if parse_version(now["version"]) != latest:
        return None
    then = project(tag)

    def requirements(table):
        extras = table.get("optional-dependencies", {})
        return (
            sorted(table.get("dependencies", [])),
            {name: sorted(of) for name, of in extras.items()},
        )

    changed = []
    if git("diff", "--name-only", tag, "HEAD", "--", PACKAGE).strip():
        changed.append(f"the `{PACKAGE}` package")
    if requirements(now) != requirements(then):
        changed.append("the dependencies or extras")
    if not changed:
        return None
    return (
        f"Unreleased changes: {' and '.join(changed)} changed since {tag}, and the version "
        f"is still {now['version']}. Merging into master publishes nothing until it changes."
    )


def summarize(text):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as summary:
            summary.write(f"{text}\n")


def mode_of(args, version):
    tag = f"v{version}"
    tagged = tag_commit(tag)
    from_tag = is_tag_ref(args.ref)
    if tagged and not from_tag and tagged != args.sha:
        return Mode.NONE
    published = has_distribution(indexed_files(version))
    if not tagged:
        if not published:
            return Mode.PUBLISH
        if args.attempt == 1:
            fail(
                f"{version} is on the package index but has no tag. Re-run the failed jobs of "
                f"the run that uploaded it, or push the tag {tag} on the commit it was built from"
            )
        return Mode.COMPLETE
    if published:
        released = any(
            not release["draft"] and has_distribution(uploaded_assets(release))
            for release in releases_of(args.repo, tag)
        )
        return Mode.NONE if released else Mode.COMPLETE
    return Mode.PUBLISH if from_tag else Mode.NONE


def check_on_master(sha, master):
    done = subprocess.run(
        ["git", "merge-base", "--is-ancestor", sha, master], capture_output=True, text=True
    )
    # 1 is how --is-ancestor says no
    if done.returncode == 1:
        fail(f"the commit {sha} is not on master")
    if done.returncode:
        fail(f"git merge-base failed: {done.stderr.strip()}")


def plan(args):
    version = project()["version"]
    from_tag = is_tag_ref(args.ref)
    pushed = args.ref.removeprefix("refs/tags/")
    if from_tag and pushed != f"v{version}":
        fail(f"the tag {pushed} does not match the version {version} in pyproject.toml")
    mode = mode_of(args, version)
    if mode != Mode.NONE:
        check_on_master(args.sha, args.master)
        if changelog_section(version) is None:
            fail(missing_section(version))
        check_not_lower(version)
    if not from_tag and (warning := unreleased_changes()):
        print(f"::warning::{warning}")
        summarize(f"> [!WARNING]\n> {warning}")
    write_outputs(mode=mode, version=version)


def pull_request(args):
    warning = unreleased_changes()
    comments = [
        posted
        for posted in pages(f"repos/{args.repo}/issues/{args.number}/comments?per_page=100")
        if posted["user"]["login"] == BOT and posted["body"].startswith(WARNING_MARKER)
    ]
    if warning:
        print(f"::warning file=pyproject.toml::{warning}")
        body = f"{WARNING_MARKER}\n> [!WARNING]\n> {warning}"
        if comments:
            path = f"repos/{args.repo}/issues/comments/{comments[0]['id']}"
            api(path, "-X", "PATCH", "-f", f"body={body}")
        else:
            comment(args.repo, args.number, body)
    elif comments:
        api(f"repos/{args.repo}/issues/comments/{comments[0]['id']}", "-X", "DELETE")
    version = project()["version"]
    if not tag_commit(f"v{version}") and changelog_section(version) is None:
        fail(missing_section(version))


def has_started_publishing(jobs):
    """Whether a run with these jobs has started to publish and not finished."""
    return any(
        job["name"] in PUBLISHING
        and (job["status"] == "in_progress" or job["conclusion"] == "success")
        for job in jobs
    )


def runs_of_publish(repo, query):
    path = f"repos/{repo}/actions/workflows/publish.yml/runs?{query}"
    return get(path)["workflow_runs"]


def supersede(args):
    """Cancel older runs, so that nobody can approve a stale build (ADR 0005)."""
    tag = f"v{project()['version']}"
    spared = tag if not is_tag_ref(args.ref) and tag_commit(tag) else None
    for run in runs_of_publish(args.repo, "per_page=50"):
        if run["status"] == "completed" or run["run_number"] >= args.run_number:
            continue
        if spared and run["head_branch"] == spared:
            continue
        jobs = get(f"repos/{args.repo}/actions/runs/{run['id']}/jobs?per_page=100")["jobs"]
        if has_started_publishing(jobs):
            continue
        print(f"Cancelling the older run {run['id']}")
        done = gh("api", "-X", "POST", f"repos/{args.repo}/actions/runs/{run['id']}/cancel")
        # 409: the run ended in the meantime
        if done.returncode and "HTTP 409" not in done.stderr:
            fail(f"cannot cancel the older run {run['id']}: {done.stderr.strip()}")


def verify_published(args):
    """Replace the build by the uploaded files, if the commit builds what they hold."""
    version = project()["version"]
    downloaded = {name: download(file) for name, file in indexed_files(version).items()}
    (built,) = args.dist.glob("*.whl")
    (published,) = [data for name, data in downloaded.items() if name.endswith(".whl")]
    if wheel_contents(built.read_bytes(), PACKAGE) != wheel_contents(published, PACKAGE):
        fail(
            f"{version} is on the package index from other contents than this commit's. "
            "Re-run the failed jobs of the run that uploaded it, or push the tag "
            f"v{version} on the commit it was built from"
        )
    for file in args.dist.iterdir():
        file.unlink()
    for name, data in downloaded.items():
        (args.dist / Path(name).name).write_bytes(data)


def upload_check(args):
    """Whether to upload; asked after the approval, which a re-run can reach late."""
    version = project()["version"]
    check_not_lower(version)
    if not is_tag_ref(args.ref):
        runs = runs_of_publish(args.repo, "branch=master&per_page=50")
        if any(run["run_number"] > args.run_number for run in runs):
            fail("a newer merge into master has its own run: approve that one instead")
    indexed = indexed_files(version)
    missing = False
    for file in sorted(args.dist.iterdir()):
        if file.name not in indexed:
            missing = True
        elif not matches(file.read_bytes(), indexed[file.name]):
            fail(f"the package index has another build of {file.name}")
    write_outputs(upload="true" if missing else "false")


def remote_tag(repo, tag):
    """The commit the tag points to on GitHub, or None without that tag."""
    path = f"repos/{repo}/git/ref/tags/{tag}"
    done = gh("api", path)
    if done.returncode:
        if "HTTP 404" in done.stderr:
            return None
        fail(f"cannot read the tag {tag}: {done.stderr.strip()}")
    target = json.loads(done.stdout)["object"]
    while target["type"] == "tag":
        target = get(f"repos/{repo}/git/tags/{target['sha']}")["object"]
    return target["sha"]


def finish_by_hand(repo, version, sha):
    """How the maintainer completes a release whose upload happened (ADR 0005)."""
    tag = f"v{version}"
    run = os.environ.get("GITHUB_RUN_ID", "<run id>")
    return f"""## {version} is on PyPI, but its tag or GitHub Release is missing

Nothing needs to be uploaded again. Re-run the failed jobs first: that is enough after a
passing error. If it fails again, GitHub may be refusing to let the workflow token create the
tag because the workflows on master changed since this commit. Then:

1. Push the tag with your own credentials, if it does not exist yet. The Publish run this
   starts creates the Release:

       git tag {tag} {sha} && git push origin {tag}

2. If the Release is still missing after that run, re-run the failed jobs of this one. With
   the tag in place, it creates only the Release:

       gh run rerun {run} --repo {repo} --failed
"""


def after_upload(guidance, *command):
    """Run a gh command that follows the upload; say how to finish by hand if it fails."""
    done = gh(*command)
    if done.returncode:
        print(guidance)
        summarize(guidance)
        fail(f"gh {command[0]} {command[1]} failed: {done.stderr.strip()}")


def github_release(args):
    version = project()["version"]
    tag = f"v{version}"
    section = changelog_section(version)
    if section is None:
        fail(missing_section(version))
    guidance = finish_by_hand(args.repo, version, args.sha)
    commit = remote_tag(args.repo, tag)
    if commit is None:
        new_tag = ("-f", f"ref=refs/tags/{tag}", "-f", f"sha={args.sha}")
        after_upload(guidance, "api", f"repos/{args.repo}/git/refs", *new_tag)
    elif commit != args.sha:
        fail(f"the tag {tag} points to another commit than the one released")
    Path("notes.md").write_text(f"{section}\n", encoding="utf-8")
    notes = ["--title", tag, "--notes-file", "notes.md"]
    if parse_version(version).is_prerelease:
        notes.append("--prerelease")
    files = {file.name: str(file) for file in sorted(args.dist.iterdir())}
    releases = releases_of(args.repo, tag)

    def release_command(*command):
        after_upload(guidance, "release", *command, "--repo", args.repo)

    if not releases:
        release_command("create", tag, *files.values(), "--verify-tag", *notes)
        return
    present = uploaded_assets(releases[0])
    if missing := [path for name, path in files.items() if name not in present]:
        release_command("upload", tag, *missing, "--clobber")
    if releases[0]["draft"]:
        release_command("edit", tag, "--draft=false", *notes)


def main():
    options = {
        "--repo": {"required": True},
        "--ref": {"required": True},
        "--sha": {"required": True},
        "--number": {"required": True, "type": int},
        "--run-number": {"required": True, "type": int},
        "--master": {"default": "origin/master"},
        "--attempt": {"default": 1, "type": int},
        "dist": {"type": Path},
    }
    commands = {
        plan: ("--repo", "--ref", "--sha", "--master", "--attempt"),
        pull_request: ("--repo", "--number"),
        supersede: ("--repo", "--ref", "--run-number"),
        verify_published: ("dist",),
        upload_check: ("--repo", "--ref", "--run-number", "dist"),
        github_release: ("--repo", "--sha", "dist"),
    }
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    subparsers = parser.add_subparsers(required=True)
    for run, names in commands.items():
        subparser = subparsers.add_parser(run.__name__.replace("_", "-"))
        for name in names:
            subparser.add_argument(name, **options[name])
        subparser.set_defaults(run=run)
    args = parser.parse_args()
    try:
        args.run(args)
    except IndexUnavailableError as error:
        fail(error)


if __name__ == "__main__":
    main()
