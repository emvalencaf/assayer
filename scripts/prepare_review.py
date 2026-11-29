# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Write the files a review agent reads, so that it needs no shell and no network.

In CI, this script says which review reads a changed file; the ``prompt-review`` skill states
the same rules for a run by hand. A prompt, a file whose main reader is an agent, goes to the
prompt review, and any other file to the code review. Neither reads third-party skills (those
``skills-lock.json`` lists at the base or the head), the ``.claude/skills/`` symlinks or the
lock.

Neither review reads a release preparation (``release_pr.py``).

``diff.patch`` holds the files of the review asked for, and ``other-files.txt`` names those
of the other one. With no file to review, the ``has_files`` step output is ``false`` and
nothing else is written. The prompt review also gets ``skill.md``, its skill as committed
on the stable branch.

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

from load_prompt import STABLE_REF, read_prompt
from release_pr import is_release_preparation

PROMPT_SKILL = ".agents/skills/prompt-review/SKILL.md"
LOCK = "skills-lock.json"
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
REFERENCE = re.compile(r"(?<![\w/&])#(\d+)\b")
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


def git_output(*args):
    done = subprocess.run(["git", *args], capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"prepare_review: git {args[0]} failed: {done.stderr.strip()}")
    return done.stdout


def third_party_skills(*refs):
    names = set()
    for ref in refs:
        if git_output("ls-tree", ref, "--", LOCK):
            names |= set(json.loads(git_output("show", f"{ref}:{LOCK}"))["skills"])
    return names


def review_of(path, third_party):
    """``"code"`` or ``"prompt"``, the review that reads the file; None for neither."""
    parts = path.split("/")
    if path == LOCK or (parts[:2] == [".claude", "skills"] and len(parts) == 3):
        return None
    if parts[:2] == [".agents", "skills"] and len(parts) > 3:
        if parts[2] in third_party:
            return None
        return "code" if parts[3] == "scripts" else "prompt"
    if parts[:2] in ([".github", "prompts"], ["docs", "agents"]):
        return "prompt"
    return "prompt" if path in ("AGENTS.md", "CLAUDE.md") else "code"


def write_has_files(output, found):
    with output.open("a") as written:
        written.write(f"has_files={'true' if found else 'false'}\n")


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
    parser.add_argument("--review", required=True, choices=["code", "prompt"])
    parser.add_argument("--output", type=Path, default=os.environ.get("GITHUB_OUTPUT"))
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--head-ref", required=True, help="name of the head branch")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if not args.output:
        sys.exit("prepare_review: no --output and no GITHUB_OUTPUT")

    changes = f"{args.base}...{args.head}"
    # without rename detection, so that both names of a renamed file are classified
    names = git_output("diff", "--no-renames", "--name-only", "-z", changes).split("\0")[:-1]
    if not names:
        sys.exit(f"prepare_review: empty diff between {args.base} and {args.head}")
    if is_release_preparation(args.head_ref, names):
        write_has_files(args.output, False)
        print("prepare_review: a release preparation is not reviewed")
        return
    third_party = third_party_skills(args.base, args.head)
    reviews = {name: review_of(name, third_party) for name in names}
    mine = [name for name, review in reviews.items() if review == args.review]
    others = [name for name, review in reviews.items() if review not in (None, args.review)]
    write_has_files(args.output, mine)
    if not mine:
        print(f"prepare_review: nothing for the {args.review} review")
        return

    diff = git_output("--literal-pathspecs", "diff", "--no-ext-diff", changes, "--", *mine)
    span = f"{args.base}..{args.head}"
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "diff.patch").write_text(diff)
    (args.out / "other-files.txt").write_text("".join(f"{name}\n" for name in others))
    if args.review == "prompt":
        (args.out / "skill.md").write_text(read_prompt(STABLE_REF, PROMPT_SKILL))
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
