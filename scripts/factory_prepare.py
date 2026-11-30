# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Prepare what a run of the implement or fix review task works on.

``refs`` writes the ``branch``, ``start`` and ``dev`` step outputs: the integration branch,
the commit it starts from and the commit of development it receives. They are taken before
the agent runs, and publication is checked against them.

``inputs`` writes the files `.github/prompts/implement.md` describes: the skill, from the
stable branch, and under ``in/`` the spec, its tickets and the earlier handoffs. Only text
the maintainer wrote goes in, besides the handoffs the factory itself posted.

``fix-inputs`` writes under ``in/`` what `.github/prompts/fix-review.md` describes: the
latest review of each kind, what the maintainer wrote on the pull request, the spec, and the
earlier reports and handoffs of the factory. No text of another author goes in.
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


def folders(args):
    folder = args.out / "in"
    folder.mkdir(parents=True, exist_ok=True)
    (args.out / "out").mkdir(exist_ok=True)
    return folder


def write_parts(file, parts):
    """Write the parts that hold text; with none, no file."""
    if parts := [part for part in parts if part]:
        file.write_text("\n\n".join(parts) + "\n")


def spec_and_handoffs(args, folder):
    """Write ``spec.md`` and ``handoff.md``; returns the comments of the spec."""
    spec = github.get(f"repos/{args.repo}/issues/{args.number}")
    if spec["user"]["login"] == args.owner:
        heading = f"# Issue #{args.number}: {spec['title']}\n\n{spec['body'] or ''}"
    else:
        withheld = "Its text is withheld: it was not written by the maintainer."
        heading = f"# Issue #{args.number}\n\n{withheld}"
    text, comments = with_comments(args, args.number, heading)
    (folder / "spec.md").write_text(text)

    handoffs = [
        found["body"].split(HANDOFF, 1)[1].strip()
        for found in comments
        if found["user"]["login"] == BOT and HANDOFF in found["body"]
    ]
    write_parts(folder / "handoff.md", handoffs)
    return comments


def instruction_heading(said):
    """The time of an instruction and, for a comment on the diff, its place."""
    if not (path := said.get("path")):
        return said["at"]
    line = said.get("line") or said.get("original_line")
    return f"{said['at']}, on {path}" + (f" line {line}" if line else "")


def fix_inputs(args):
    folder = folders(args)
    spec_comments = spec_and_handoffs(args, folder)
    reports = [
        found["body"].split(HANDOFF, 1)[0].strip().removesuffix("## Handoff").strip()
        for found in spec_comments
        if found["user"]["login"] == BOT
    ]
    write_parts(folder / "reports.md", reports)

    comments = github.pages(f"repos/{args.repo}/issues/{args.pr}/comments?per_page=100")
    reviews = github.latest_reviews(comments)
    for task, name in (("code", "review.md"), ("prompt", "prompt-review.md")):
        if task in reviews:
            (folder / name).write_text(reviews[task]["body"].strip() + "\n")
    said = github.instructions(args.repo, args.pr, args.owner, comments)
    write_parts(
        folder / "instructions.md",
        [f"## {instruction_heading(found)}\n\n{found['body'].strip()}" for found in said],
    )


def inputs(args):
    folder = folders(args)
    spec_and_handoffs(args, folder)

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
    for action in (refs, inputs, fix_inputs):
        command = commands.add_parser(action.__name__.replace("_", "-"))
        command.set_defaults(action=action)
        command.add_argument("--number", required=True, type=int, help="the spec")
        if action is fix_inputs:
            command.add_argument("--pr", required=True, type=int)
        if action is not refs:
            command.add_argument("--repo", required=True)
            command.add_argument("--owner", required=True)
            command.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.action(args)


if __name__ == "__main__":
    main()
