# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Prepare what a run of the implement task works on.

``refs`` writes the ``branch``, ``start`` and ``dev`` step outputs: the integration branch,
the commit it starts from and the commit of development it receives. They are taken before
the agent runs, and publication is checked against them.

``inputs`` writes the files `.github/prompts/implement.md` describes: the skill, from the
stable branch, and under ``in/`` the spec, its tickets and the earlier handoffs. Only text
the maintainer wrote goes in, besides the handoffs the factory itself posted.
"""

import argparse
import subprocess
import sys
from pathlib import Path

import factory_github as github
from factory_github import BOT, HANDOFF
from load_prompt import STABLE_REF, read_prompt

# where a run starts and what it merges, whichever branch the prompts come from
DEVELOPMENT = "refs/remotes/origin/development"


def rev_parse(ref):
    done = subprocess.run(
        ["git", "rev-parse", "--verify", "-q", f"{ref}^{{commit}}"], capture_output=True, text=True
    )
    return done.stdout.strip() or None


def refs(args):
    branch = github.branch_of(args.number)
    dev = rev_parse(DEVELOPMENT)
    if not dev:
        sys.exit("factory_prepare: no origin/development in this checkout")
    start = rev_parse(f"refs/remotes/origin/{branch}") or dev
    github.write_outputs(branch=branch, start=start, dev=dev)


def with_comments(args, number, text):
    """The text of an issue followed by the maintainer's comments, and every comment."""
    comments = github.pages(f"repos/{args.repo}/issues/{number}/comments?per_page=100")
    parts = [text]
    for found in comments:
        if found["user"]["login"] == args.owner:
            parts += ["## Comment", found["body"]]
    return "\n\n".join(parts) + "\n", comments


def blockers(args, number):
    found = github.pages(f"repos/{args.repo}/issues/{number}/dependencies/blocked_by?per_page=100")
    names = []
    for blocker in found:
        repository = blocker["repository_url"].split("/repos/")[-1]
        prefix = "" if repository == args.repo else repository
        names.append(f"{prefix}#{blocker['number']} ({blocker['state']})")
    return ", ".join(names) or "none"


def ticket_text(args, ticket):
    number = ticket["number"]
    trusted = ticket["user"]["login"] == args.owner
    labels = github.labels_of(ticket)
    title = ticket["title"]
    if not trusted:
        title = "(withheld)"
        labels = [label for label in labels if label != "ready-for-agent"]
    header = (
        f"# #{number}: {title}\nState: {ticket['state']}\nLabels: {', '.join(labels)}\n"
        f"Blocked by: {blockers(args, number)}"
    )
    if not trusted:
        return f"{header}\n\nIts text is withheld: it was not written by the maintainer.\n"
    return with_comments(args, number, f"{header}\n\n{ticket['body'] or ''}")[0]


def inputs(args):
    folder = args.out / "in"
    folder.mkdir(parents=True, exist_ok=True)
    (args.out / "out").mkdir(exist_ok=True)

    spec = github.get(f"repos/{args.repo}/issues/{args.number}")
    text, comments = with_comments(
        args, args.number, f"# Issue #{args.number}: {spec['title']}\n\n{spec['body'] or ''}"
    )
    (folder / "spec.md").write_text(text)

    handoffs = [
        found["body"].split(HANDOFF, 1)[1].strip()
        for found in comments
        if found["user"]["login"] == BOT and HANDOFF in found["body"]
    ]
    if handoffs:
        (folder / "handoff.md").write_text("\n\n".join(handoffs) + "\n")

    tickets = github.sub_issues(args.repo, args.number)
    if tickets:
        (folder / "tickets").mkdir(exist_ok=True)
    for ticket in tickets:
        (folder / "tickets" / f"{ticket['number']}.md").write_text(ticket_text(args, ticket))

    skill = github.skill_of(tickets)
    (args.out / "skill.md").write_text(read_prompt(STABLE_REF, f".agents/skills/{skill}/SKILL.md"))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(required=True)
    for action in (refs, inputs):
        command = commands.add_parser(action.__name__)
        command.set_defaults(action=action)
        command.add_argument("--number", required=True, type=int)
        if action is inputs:
            command.add_argument("--repo", required=True)
            command.add_argument("--owner", required=True)
            command.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.action(args)


if __name__ == "__main__":
    main()
