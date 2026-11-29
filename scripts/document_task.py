# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""The plain steps of the documentation task of docs/software-factory.md.

``scope`` says whether the pull request prepares a release, and ``inputs`` writes what the
agent reads: the changes since the latest release tag. ``pack`` commits what the agent left
and packages it; ``unpack`` examines the package again in the publishing job, and ``push``,
the only command that runs with the maintainer's token, pushes it to the release branch.

Only ``.wiki/`` and ``README.md`` are published. Nothing is published when a secret is
found, which is not announced, because the logs of a public repository are public.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from factory_check import new_objects, secrets_in
from factory_github import GH_CREDENTIALS, write_outputs
from release_pr import BRANCH, WIKI, is_release_preparation
from secret_detector import redact

TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
PUBLISHED = ("README.md",)
# what the Claude action itself writes on a pull request: the base branch's copies of these,
# and the pull request's under .claude-pr/. The agent may not write there, and none is added.
ACTION_FOLDERS = (".claude/", ".claude-pr/", ".husky/")
ACTION_FILES = (
    ".claude.json",
    ".gitmodules",
    ".mcp.json",
    ".ripgreprc",
    "AGENTS.md",
    "CLAUDE.md",
    "CLAUDE.local.md",
)
IDENTITY = (
    "-c",
    "user.name=github-actions[bot]",
    "-c",
    "user.email=41898282+github-actions[bot]@users.noreply.github.com",
)


def git(*args):
    done = subprocess.run(["git", *args], capture_output=True)
    if done.returncode:
        sys.exit(f"document_task: git {args[0]} failed: {done.stderr.decode().strip()}")
    return done.stdout.decode("utf-8", "surrogateescape")


def names_of(output):
    return [name for name in output.split("\0") if name]


def publishable(path):
    return path in PUBLISHED or path.startswith(WIKI)


def scope(args):
    changes = f"{args.base}...{args.head}"
    names = names_of(git("diff", "--no-renames", "--name-only", "-z", changes))
    release = is_release_preparation(args.head_ref, names)
    write_outputs(release="true" if release else "false")


def latest_release():
    """The highest ``vX.Y.Z`` tag, whether or not it is an ancestor of the head."""
    found = [match for tag in git("tag", "--list").split() if (match := TAG.fullmatch(tag))]
    if not found:
        sys.exit("document_task: no release tag vX.Y.Z to compare with")
    return max(found, key=lambda match: tuple(map(int, match.groups())))[0]


def inputs(args):
    tag = latest_release()
    args.out.mkdir(parents=True, exist_ok=True)
    written = {
        "since.txt": f"{tag}\n",
        "files.txt": git("diff", "--no-renames", "--name-status", tag, args.head),
        "diff.patch": git("diff", "--no-ext-diff", tag, args.head),
        "commits.txt": git("log", "--format=%h %s%n%n%b", f"{tag}..{args.head}"),
    }
    for name, text in written.items():
        (args.out / name).write_text(text, errors="surrogateescape")


def links(parent, commit):
    """Published paths that the commit makes a symlink or a submodule."""
    fields = names_of(git("diff-tree", "-r", "--no-renames", "-z", parent, commit))
    return [
        path
        for meta, path in zip(fields[::2], fields[1::2], strict=True)
        if meta.split()[1] in ("120000", "160000")
    ]


def refused_paths(parent, commit):
    """Why the commit may not be published: paths outside the documentation, or links."""
    listed = git("diff-tree", "-r", "--no-renames", "--name-only", "-z", parent, commit)
    outside = [path for path in names_of(listed) if not publishable(path)]
    return outside + links(parent, commit)


def agent_changes():
    status = git("status", "--porcelain", "--no-renames", "--untracked-files=all", "-z")
    paths = [entry[3:] for entry in names_of(status)]
    return [p for p in paths if p not in ACTION_FILES and not p.startswith(ACTION_FOLDERS)]


def stop(paths):
    listed = ", ".join(redact(path)[0] for path in paths)
    sys.exit(f"document_task: nothing is published, the run may not change: {listed}")


def record_secrets(commit, head, findings):
    """Write to ``findings`` the secrets the commit adds to the head, and return them."""
    found = secrets_in(new_objects(commit, head, head))
    findings.write_text(json.dumps(found))
    return found


def pack(args):
    args.findings.write_text("[]")
    left = agent_changes()
    if outside := [path for path in left if not publishable(path)]:
        stop(outside)
    if not left:
        print("document_task: nothing to document")
        write_outputs(publish="false")
        return
    git("add", "--all", "--", *left)
    version = BRANCH.fullmatch(args.head_ref)[1]
    message = (
        f"docs(release): document the changes of {version}\n\n"
        "The documentation task updated the wiki and the README with what changed since\n"
        "the latest release.\n\n"
        "Co-Authored-By: Claude Sonnet <noreply@anthropic.com>\n"
    )
    git(*IDENTITY, "commit", "-q", "--no-verify", "-m", message)
    commit = git("rev-parse", "HEAD").strip()
    if bad := refused_paths(args.head, commit):
        stop(bad)
    found = record_secrets(commit, args.head, args.findings)
    write_outputs(publish="false" if found else "true")
    if found:
        return
    args.package.mkdir(parents=True)
    (args.package / "head").write_text(commit)
    git("bundle", "create", str(args.package / "commits.bundle"), "HEAD", f"^{args.head}")


def unpack(args):
    """Fetch the packed commit, without checking it out, and examine it again."""
    git("fetch", "-q", str(args.package / "commits.bundle"), "HEAD")
    packed = (args.package / "head").read_text().strip()
    commit = git("rev-parse", "--verify", f"{packed}^{{commit}}").strip()
    parents = git("rev-list", "--parents", "-n", "1", commit).split()[1:]
    found = record_secrets(commit, args.head, args.findings)
    head = git("rev-parse", "--verify", f"{args.head}^{{commit}}").strip()
    # a secret is withheld in silence; any other refusal fails the job
    if not found:
        if parents != [head]:
            sys.exit("document_task: nothing is published, not one commit on the pull request")
        if bad := refused_paths(head, commit):
            stop(bad)
    write_outputs(publish="false" if found else "true", commit=commit)


def push(args):
    if not BRANCH.fullmatch(args.branch):
        sys.exit("document_task: only a release branch is pushed to")
    # never a forced push: a branch that moved is left as it is
    git(*GH_CREDENTIALS, "push", "-q", "origin", f"{args.commit}:refs/heads/{args.branch}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(required=True)

    def command(action, *flags, paths=()):
        added = commands.add_parser(action.__name__)
        added.set_defaults(action=action)
        for flag in flags:
            added.add_argument(f"--{flag}", required=True)
        for flag in paths:
            added.add_argument(f"--{flag}", required=True, type=Path)

    command(scope, "base", "head", "head-ref")
    command(inputs, "head", paths=("out",))
    command(pack, "head", "head-ref", paths=("package", "findings"))
    command(unpack, "head", paths=("package", "findings"))
    command(push, "commit", "branch")

    args = parser.parse_args()
    args.action(args)


if __name__ == "__main__":
    main()
