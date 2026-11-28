# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Take a labelled spec into the factory, and let it go when the run ends.

``admit`` runs when the maintainer's label is applied. It writes the ``admitted`` step
output: only an admitted spec is worked on. One run goes at a time and one waits for it, so
a third is refused here, before it reaches the queue of GitHub, which would cancel the
waiting one.

``finish`` runs when the run ends, however it ended.
"""

import argparse

import factory_github as github
from factory_github import IMPLEMENT, IN_PROGRESS

# one running and one waiting
RUNS_ADMITTED = 2


def refusal(args, issue):
    """Why this spec cannot be taken, or None."""
    if {args.sender, args.actor, args.triggering_actor} != {args.owner}:
        return f"only the maintainer may apply `{IMPLEMENT}` or re-run the factory"
    if issue["user"]["login"] != args.owner:
        return "this spec was not written by the maintainer"
    if "ready-for-agent" not in github.labels_of(issue):
        return "the spec does not have `ready-for-agent`"
    if IN_PROGRESS in github.labels_of(issue):
        return f"the factory has already taken this spec (`{IN_PROGRESS}`)"
    return None


def refuse(args, reason):
    github.remove_label(args.repo, args.number, IMPLEMENT)
    github.comment(
        args.repo,
        args.number,
        f"@{args.owner} the factory did not take this spec: {reason}. `{IMPLEMENT}` was removed.",
    )
    github.write_outputs(admitted="false")


def admit(args):
    issue = github.get(f"repos/{args.repo}/issues/{args.number}")
    if "spec" not in github.labels_of(issue):
        github.write_outputs(admitted="false")
        return
    if reason := refusal(args, issue):
        refuse(args, reason)
        return

    github.add_label(args.repo, args.number, IN_PROGRESS)
    try:
        label = IN_PROGRESS.replace(":", "%3A")
        # counted after adding the label, so that two admissions at once cannot both miss it
        held = github.pages(f"repos/{args.repo}/issues?labels={label}&state=all&per_page=100")
        others = [found["number"] for found in held if found["number"] != args.number]
        if len(others) >= RUNS_ADMITTED:
            github.remove_label(args.repo, args.number, IN_PROGRESS)
            holders = ", ".join(f"#{number}" for number in sorted(others))
            refuse(
                args,
                f"one run is going and one waiting already ({holders}); apply the label again "
                f"later, or remove `{IN_PROGRESS}` from one whose run is over",
            )
            return
        github.remove_label(args.repo, args.number, IMPLEMENT)
    except SystemExit:
        # not admitted, so no later job would free the spec
        github.remove_label(args.repo, args.number, IN_PROGRESS)
        raise
    github.write_outputs(admitted="true")
    tickets = github.sub_issues(args.repo, args.number)
    why = "the spec has sub-issues" if tickets else "the spec has no sub-issues"
    start = f"The factory took this spec. It runs `{github.skill_of(tickets)}`, since {why}."
    if others:
        start += f" It waits for the run of #{others[0]} to end."
    github.comment(args.repo, args.number, start)


def finish(args):
    github.remove_label(args.repo, args.number, IN_PROGRESS)
    if args.result != "success":
        github.comment(
            args.repo,
            args.number,
            f"@{args.owner} the factory run ended in {args.result}: {args.run_url}. "
            f"Apply `{IMPLEMENT}` again to resume.",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(required=True)
    for action in (admit, finish):
        command = commands.add_parser(action.__name__)
        command.set_defaults(action=action)
        command.add_argument("--repo", required=True)
        command.add_argument("--number", required=True, type=int)
        command.add_argument("--owner", required=True)
        if action is admit:
            for name in ("--sender", "--actor", "--triggering-actor"):
                command.add_argument(name, required=True)
        else:
            command.add_argument("--result", required=True)
            command.add_argument("--run-url", required=True)
    args = parser.parse_args()
    args.action(args)


if __name__ == "__main__":
    main()
