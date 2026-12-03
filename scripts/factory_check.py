# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Decide whether the work of an implement run may be published.

Nothing is published when a secret is found in a commit to be pushed or in a text, or when
the run changed a protected path. The ``publish`` step output says which. ``why`` names the
protected paths the run changed, from the fixed list only: a finding is not announced, because
the logs and comments of a public repository are public. ``--findings`` receives it, for the
private alert.

``pack`` runs after the agent and writes the package that leaves its job. ``unpack`` runs in
the publishing job, which fetches the package and examines it again.
"""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import factory_github as github
from secret_detector import redact

# a folder ends in "/"
PROTECTED = (".github/", "scripts/", "docs/adr/", "GLOSSARY.md")
TEXTS = ("report.json", "handoff.md", "pr-title.txt", "pr-body.md")


def git(*args, ok=(0,)):
    done = subprocess.run(["git", *args], capture_output=True)
    if done.returncode not in ok:
        sys.exit(f"factory_check: git {args[0]} failed: {done.stderr.decode().strip()}")
    return done.stdout.decode("utf-8", "surrogateescape")


def new_objects(head, start, dev):
    """The objects that pushing the head would add, as (where, text)."""
    listed = git("rev-list", "--objects", head, f"^{start}", f"^{dev}").splitlines()
    for line in listed:
        name, _, path = line.partition(" ")
        kind = git("cat-file", "-t", name).strip()
        content = git("cat-file", kind, name)
        yield (f"{kind} {name[:12]} {path}".strip(), content)


def texts(folder):
    """The text files the agent left; a link is not followed."""
    for name in TEXTS:
        file = folder / name
        if file.is_file() and not file.is_symlink():
            yield name, file.read_text(errors="surrogateescape")


def secrets_in(sources):
    # the place is redacted too, in case a file name is the secret
    return [[name, redact(where)[0]] for where, text in sources for name in redact(text)[1]]


def changed(tree, head):
    """The protected paths that differ between the two, in the order of the list."""
    diff = ("diff-tree", "-r", "--no-renames", "--name-only", "-z", tree, head, "--")
    return [path for path in PROTECTED if git(*diff, path.rstrip("/"))]


def changed_by_the_run(head, start, dev):
    """Protected paths that are not as the branch had them or, once merged, as the merge does."""
    if git("rev-list", dev, f"^{head}").strip():
        return changed(start, head)
    # exit 1 means conflicts: the tree is still written
    merged = git("merge-tree", "--write-tree", start, dev, ok=(0, 1)).splitlines()[0]
    return changed(merged, head)


def examine(args, head, out):
    """The findings and whether the package may be published; writes the step outputs."""
    found = secrets_in([*new_objects(head, args.start, args.dev), *texts(out)])
    protected = changed_by_the_run(head, args.start, args.dev)
    publish = not found and not protected
    why = "" if found else ", ".join(f"`{path}`" for path in protected)
    github.write_outputs(publish="true" if publish else "false", why=why)
    return found, publish


def pack(args):
    ref = f"refs/heads/{args.branch}"
    head = git("rev-parse", ref).strip()
    found, publish = examine(args, head, args.out)
    args.findings.write_text(json.dumps(found))
    if not publish:
        return
    args.package.mkdir(parents=True)
    (args.package / "head").write_text(head)
    if git("rev-list", head, f"^{args.start}", f"^{args.dev}").strip():
        bundle = args.package / "commits.bundle"
        git("bundle", "create", str(bundle), ref, f"^{args.start}", f"^{args.dev}")
    (args.package / "out").mkdir()
    for name, _ in texts(args.out):
        shutil.copyfile(args.out / name, args.package / "out" / name)


def unpack(args):
    """Point the local branch at the packed head, without checking it out."""
    bundle = args.package / "commits.bundle"
    if bundle.is_file():
        git("fetch", "-q", str(bundle), f"refs/heads/{args.branch}")
    head = git("rev-parse", "--verify", f"{(args.package / 'head').read_text()}^{{commit}}")
    git("update-ref", f"refs/heads/{args.branch}", head.strip())
    found, _ = examine(args, head.strip(), args.package / "out")
    if args.findings:
        args.findings.write_text(json.dumps(found))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(required=True)
    for action in (pack, unpack):
        command = commands.add_parser(action.__name__)
        command.set_defaults(action=action)
        for name in ("--branch", "--start", "--dev"):
            command.add_argument(name, required=True)
        command.add_argument("--package", required=True, type=Path)
        command.add_argument("--findings", required=action is pack, type=Path)
        if action is pack:
            command.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.action(args)


if __name__ == "__main__":
    main()
