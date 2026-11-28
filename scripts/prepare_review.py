# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Write the files the review agent reads, so that it needs no shell and no network.

``diff.patch`` and ``commits.txt`` come from git. ``spec.md`` holds the issues cited in
the pull request or its commits, and is absent when there is none. Only text written by
the owner, a member or a collaborator goes into it.

The pull request's title and body are read from ``PR_TITLE`` and ``PR_BODY``.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
REFERENCE = re.compile(r"(?<![\w/&])#(\d+)\b")
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


def git_output(*args):
    done = subprocess.run(["git", *args], capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"prepare_review: git {args[0]} failed: {done.stderr.strip()}")
    return done.stdout


def api(path, *flags):
    """What ``gh api`` prints, or None when GitHub does not know the path."""
    done = subprocess.run(["gh", "api", path, *flags], capture_output=True, text=True)
    if done.returncode:
        if "HTTP 404" in done.stderr or "HTTP 410" in done.stderr:
            return None
        sys.exit(f"prepare_review: gh api {path} failed: {done.stderr.strip()}")
    return done.stdout


def cited_numbers(repo, *texts):
    """Issue numbers of this repository cited as #N, owner/name#N or the issue's URL."""
    qualified_reference = re.compile(
        rf"(?:https://github\.com/{re.escape(repo)}/issues/|(?<![\w/-]){re.escape(repo)}#)"
    )
    found = []
    for text in texts:
        text = qualified_reference.sub(" #", HTML_COMMENT.sub("", text))
        found += (int(number) for number in REFERENCE.findall(text))
    return list(dict.fromkeys(found))


def read_issue(repo, number):
    """The issue as markdown, or None for a pull request or a text we do not trust."""
    path = f"repos/{repo}/issues/{number}"
    found = api(path)
    issue = json.loads(found) if found else None
    if not issue or "pull_request" in issue or issue["author_association"] not in TRUSTED:
        return None
    parts = [f"# Issue #{number}: {issue['title']}", issue["body"] or ""]
    # one comment per line, whatever the number of pages
    lines = api(f"{path}/comments", "--paginate", "--jq", ".[] | @json") or ""
    for comment in map(json.loads, lines.splitlines()):
        if comment["author_association"] in TRUSTED:
            parts += ["## Comment", comment["body"]]
    return "\n\n".join(parts)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()

    diff = git_output("diff", "--no-ext-diff", f"{args.base}...{args.head}")
    if not diff:
        sys.exit(f"prepare_review: empty diff between {args.base} and {args.head}")
    span = f"{args.base}..{args.head}"
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "diff.patch").write_text(diff)
    (args.out / "commits.txt").write_text(git_output("log", "--format=%h %s%n%n%b", span))

    numbers = cited_numbers(
        args.repo,
        os.environ.get("PR_TITLE", ""),
        os.environ.get("PR_BODY", ""),
        git_output("log", "--no-merges", "--format=%B", span),
    )
    issues = [text for number in numbers if (text := read_issue(args.repo, number))]
    if issues:
        (args.out / "spec.md").write_text("\n\n".join(issues) + "\n")
    print(f"prepare_review: {len(issues)} cited issue(s)")


if __name__ == "__main__":
    main()
