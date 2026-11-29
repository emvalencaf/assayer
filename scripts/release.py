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
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tomllib
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from factory_github import BOT, api, comment, get, pages, write_outputs
from packaging.version import InvalidVersion, Version

DISTRIBUTION = "llm-assayer-eval"
PACKAGE = "assayer"
WARNING_MARKER = "<!-- release-warning -->"
# the jobs of publish.yml that change something outside the run
PUBLISHING = ("Publish to PyPI", "GitHub Release")


def fail(message):
    print(f"::error::{message}")
    sys.exit(f"release: {message}")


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
            found.append((Version(tag[1:]), tag))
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


def parsed(version):
    try:
        return Version(version)
    except InvalidVersion:
        fail(f"the version {version!r} in pyproject.toml is not a valid version")


def check_not_lower(version):
    tags = version_tags()
    if tags and parsed(version) < tags[-1][0]:
        fail(f"the version {version} is lower than the latest tag {tags[-1][1]}")


def changelog_section(version):
    """The body of the ``## [version]`` section of CHANGELOG.md, or None without one."""
    text = Path("CHANGELOG.md").read_text()
    found = re.search(
        rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL
    )
    return found[1].strip() if found else None


def missing_section(version):
    return f"CHANGELOG.md has no '## [{version}]' section for the version in pyproject.toml"


def fetch(url):
    """The bytes at ``url``, or None when there is nothing there."""
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        fail(f"cannot ask the package index: HTTP {error.code} for {url}")
    except OSError as error:
        fail(f"cannot ask the package index: {error} for {url}")


def indexed_files(version):
    """The files the package index holds for the version, by name."""
    base = os.environ.get("PYPI_URL", "https://pypi.org")
    found = fetch(f"{base}/pypi/{DISTRIBUTION}/{version}/json")
    if found is None:
        return {}
    return {file["filename"]: file for file in json.loads(found)["urls"]}


def has_distribution(names):
    """Whether the file names hold both a wheel and an sdist."""
    return all(any(name.endswith(end) for name in names) for end in (".whl", ".tar.gz"))


def uploaded_assets(release):
    return {asset["name"] for asset in release["assets"] if asset["state"] == "uploaded"}


def releases_of(repo, tag):
    """The GitHub Releases of the tag, drafts included when the token may see them."""
    found = pages(f"repos/{repo}/releases?per_page=100")
    return [release for release in found if release["tag_name"] == tag]


def unreleased_changes():
    """What differs from the latest tag while the version is still the tag's, or None."""
    tags = version_tags()
    if not tags:
        return None
    latest, tag = tags[-1]
    now = project()
    if parsed(now["version"]) != latest:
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


def mode_of(repo, version, tag, sha, from_tag, attempt):
    tagged = tag_commit(tag)
    if tagged and not from_tag and tagged != sha:
        return "none"
    published = has_distribution(indexed_files(version))
    if not tagged:
        if not published:
            return "publish"
        # only a re-run can be the run that uploaded it
        if attempt == 1:
            fail(
                f"{version} is on the package index but has no tag. Re-run the failed jobs of "
                f"the run that uploaded it, or push the tag {tag} on the commit it was built from"
            )
        return "complete"
    if published:
        released = any(
            not release["draft"] and has_distribution(uploaded_assets(release))
            for release in releases_of(repo, tag)
        )
        return "none" if released else "complete"
    # the push of a tag publishes it; a merge whose version is tagged never does
    return "publish" if from_tag else "none"


def plan(args):
    version = project()["version"]
    tag = f"v{version}"
    from_tag = args.ref.startswith("refs/tags/")
    pushed = args.ref.removeprefix("refs/tags/")
    if from_tag and pushed != tag:
        fail(f"the tag {pushed} does not match the version {version} in pyproject.toml")
    mode = mode_of(args.repo, version, tag, args.sha, from_tag, args.attempt)
    if mode != "none":
        on_master = ["git", "merge-base", "--is-ancestor", args.sha, args.master]
        if subprocess.run(on_master).returncode:
            fail(f"the commit {args.sha} is not on master")
        if changelog_section(version) is None:
            fail(missing_section(version))
        check_not_lower(version)
    if not from_tag and (warning := unreleased_changes()):
        print(f"::warning::{warning}")
        summarize(f"> [!WARNING]\n> {warning}")
    write_outputs(mode=mode, version=version)


def pull_request(args):
    warning = unreleased_changes()
    found = [
        one
        for one in pages(f"repos/{args.repo}/issues/{args.number}/comments?per_page=100")
        if one["user"]["login"] == BOT and one["body"].startswith(WARNING_MARKER)
    ]
    if warning:
        print(f"::warning file=pyproject.toml::{warning}")
        body = f"{WARNING_MARKER}\n> [!WARNING]\n> {warning}"
        if found:
            path = f"repos/{args.repo}/issues/comments/{found[0]['id']}"
            api(path, "-X", "PATCH", "-f", f"body={body}")
        else:
            comment(args.repo, args.number, body)
    elif found:
        api(f"repos/{args.repo}/issues/comments/{found[0]['id']}", "-X", "DELETE")
    version = project()["version"]
    if not tag_commit(f"v{version}") and changelog_section(version) is None:
        fail(missing_section(version))


def publishing(jobs):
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
    """Cancel older runs, so that nobody can approve a stale build.

    A merge does not replace the run of a hand-pushed tag of its own version: the merge
    publishes nothing for a tagged version, so nothing else would.
    """
    tag = f"v{project()['version']}"
    spared = tag if not args.ref.startswith("refs/tags/") and tag_commit(tag) else None
    for run in runs_of_publish(args.repo, "per_page=50"):
        if run["status"] == "completed" or run["run_number"] >= args.run_number:
            continue
        if spared and run["head_branch"] == spared:
            continue
        jobs = get(f"repos/{args.repo}/actions/runs/{run['id']}/jobs?per_page=100")["jobs"]
        if publishing(jobs):
            continue
        print(f"Cancelling the older run {run['id']}")
        path = f"repos/{args.repo}/actions/runs/{run['id']}/cancel"
        done = subprocess.run(["gh", "api", "-X", "POST", path], capture_output=True, text=True)
        # 409: the run ended in the meantime
        if done.returncode and "HTTP 409" not in done.stderr:
            fail(f"cannot cancel the older run {run['id']}: {done.stderr.strip()}")


def download(file):
    data = fetch(file["url"])
    if data is None or hashlib.sha256(data).hexdigest() != file["digests"]["sha256"]:
        fail(f"cannot download {file['filename']} from the package index")
    return data


def wheel_contents(data):
    """What the wheel installs and depends on, without what changes between two builds."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        installed = {
            name: archive.read(name)
            for name in archive.namelist()
            if name.startswith(f"{PACKAGE}/")
        }
        (metadata,) = [n for n in archive.namelist() if n.endswith(".dist-info/METADATA")]
        headers = archive.read(metadata).decode().split("\n\n")[0].splitlines()
    kept = ("Requires-Dist:", "Provides-Extra:", "Requires-Python:", "Version:")
    return installed, sorted(line for line in headers if line.startswith(kept))


def verify_published(args):
    """Replace the build by the uploaded files, if the commit builds what they hold."""
    version = project()["version"]
    indexed = indexed_files(version)
    downloaded = {name: download(file) for name, file in indexed.items()}
    (built,) = args.dist.glob("*.whl")
    (published,) = [data for name, data in downloaded.items() if name.endswith(".whl")]
    if wheel_contents(built.read_bytes()) != wheel_contents(published):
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
    if not args.ref.startswith("refs/tags/"):
        runs = runs_of_publish(args.repo, "branch=master&per_page=50")
        if any(run["run_number"] > args.run_number for run in runs):
            fail("a newer merge into master has its own run: approve that one instead")
    indexed = indexed_files(version)
    missing = False
    for file in sorted(args.dist.iterdir()):
        if file.name not in indexed:
            missing = True
            continue
        if hashlib.sha256(file.read_bytes()).hexdigest() != indexed[file.name]["digests"]["sha256"]:
            fail(f"the package index has another build of {file.name}")
    write_outputs(upload="true" if missing else "false")


def remote_tag(repo, tag):
    """The commit the tag points to on GitHub, or None without that tag."""
    path = f"repos/{repo}/git/ref/tags/{tag}"
    done = subprocess.run(["gh", "api", path], capture_output=True, text=True)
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
    create = f"gh release create {tag} --repo {repo} --verify-tag --title {tag} "
    create += "--notes-file notes.md dist/*"
    if parsed(version).is_prerelease:
        create += " --prerelease"
    return f"""## {version} is on PyPI, but its tag or GitHub Release is missing

Nothing needs to be uploaded again. Re-run the failed jobs first: that is enough after a
passing error. If it fails again, GitHub may be refusing the workflow token because the
workflows on master changed since this commit. Then, with your own credentials:

1. Push the tag, if it does not exist yet. The Publish run it starts tries to create the Release:

       git tag {tag} {sha} && git push origin {tag}

2. If the Release is still missing, put the '## [{version}]' section of CHANGELOG.md in
   notes.md, then:

       gh run download {run} --repo {repo} --name dist --dir dist
       {create}

   If a Release of {tag} already exists as a draft, publish that one instead.
"""


def after_upload(guidance, *command):
    """Run a gh command that follows the upload; say how to finish by hand if it fails."""
    done = subprocess.run(["gh", *command], capture_output=True, text=True)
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
    if parsed(version).is_prerelease:
        notes.append("--prerelease")
    files = {file.name: str(file) for file in sorted(args.dist.iterdir())}
    found = releases_of(args.repo, tag)

    def gh_release(*command):
        after_upload(guidance, "release", *command, "--repo", args.repo)

    if not found:
        gh_release("create", tag, *files.values(), "--verify-tag", *notes)
        return
    present = uploaded_assets(found[0])
    if missing := [path for name, path in files.items() if name not in present]:
        gh_release("upload", tag, *missing, "--clobber")
    if found[0]["draft"]:
        gh_release("edit", tag, "--draft=false", *notes)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(required=True)

    command = commands.add_parser("plan")
    command.add_argument("--repo", required=True)
    command.add_argument("--ref", required=True)
    command.add_argument("--sha", required=True)
    command.add_argument("--master", default="origin/master")
    command.add_argument("--attempt", type=int, default=1)
    command.set_defaults(run=plan)

    command = commands.add_parser("pull-request")
    command.add_argument("--repo", required=True)
    command.add_argument("--number", required=True, type=int)
    command.set_defaults(run=pull_request)

    command = commands.add_parser("supersede")
    command.add_argument("--repo", required=True)
    command.add_argument("--run-number", required=True, type=int)
    command.add_argument("--ref", required=True)
    command.set_defaults(run=supersede)

    command = commands.add_parser("verify-published")
    command.add_argument("dist", type=Path)
    command.set_defaults(run=verify_published)

    command = commands.add_parser("upload-check")
    command.add_argument("--repo", required=True)
    command.add_argument("--ref", required=True)
    command.add_argument("--run-number", required=True, type=int)
    command.add_argument("dist", type=Path)
    command.set_defaults(run=upload_check)

    command = commands.add_parser("github-release")
    command.add_argument("--repo", required=True)
    command.add_argument("--sha", required=True)
    command.add_argument("dist", type=Path)
    command.set_defaults(run=github_release)

    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
