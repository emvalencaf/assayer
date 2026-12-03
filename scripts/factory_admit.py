# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Take a labelled issue into the factory, and let it go when the run ends.

``admit`` runs when the maintainer's label is applied. It writes the ``admitted`` step
output: only an admitted spec is worked on. One run goes at a time and one waits for it, so
a third is refused here, before it reaches the queue of GitHub, which would cancel the
waiting one.

``finish`` runs when the run ends, however it ended.

``admit-fix`` and ``finish-fix`` do the same for a pull request labelled for the fix of its
review findings. Implement and fix runs share the one queue.
"""

import argparse

import factory_github as github
from factory_github import FIX_REVIEW, IMPLEMENT, IN_PROGRESS

# one running and one waiting
RUNS_ADMITTED = 2


def by_maintainer(args):
    return {args.sender, args.actor, args.triggering_actor} == {args.owner}


def refusal(args, issue):
    """Why this spec cannot be taken, or None."""
    if not by_maintainer(args):
        return f"only the maintainer may apply `{IMPLEMENT}` or re-run the factory"
    if issue["user"]["login"] != args.owner:
        return "this spec was not written by the maintainer"
    if parent := issue.get("parent_issue_url"):
        number = parent.rsplit("/", 1)[-1]
        return f"it is a sub-issue of #{number}, and only an issue without a parent is taken"
    if "local-only" in github.labels_of(issue):
        return "it has `local-only`, so only a local session can deliver it"
    if "ready-for-agent" not in github.labels_of(issue):
        return "the spec does not have `ready-for-agent`"
    if IN_PROGRESS in github.labels_of(issue):
        return f"the factory has already taken this spec (`{IN_PROGRESS}`)"
    return None


def refuse(args, label, what, reason):
    github.remove_label(args.repo, args.number, label)
    github.comment(
        args.repo,
        args.number,
        f"@{args.owner} the factory did not take this {what}: {reason}. `{label}` was removed.",
    )
    github.write_outputs(admitted="false")


def take(args, label, what):
    """Swap the label for a place among the runs; None when both places are taken.

    Returns:
        The numbers of the other issues and pull requests that hold a place.
    """
    github.add_label(args.repo, args.number, IN_PROGRESS)
    try:
        held_label = IN_PROGRESS.replace(":", "%3A")
        # counted after adding the label, so that two admissions at once cannot both miss it
        held = github.pages(f"repos/{args.repo}/issues?labels={held_label}&state=all&per_page=100")
        others = [found["number"] for found in held if found["number"] != args.number]
        if len(others) >= RUNS_ADMITTED:
            github.remove_label(args.repo, args.number, IN_PROGRESS)
            holders = ", ".join(f"#{number}" for number in sorted(others))
            refuse(
                args,
                label,
                what,
                f"one run is going and one waiting already ({holders}); apply the label again "
                f"later, or remove `{IN_PROGRESS}` from one whose run is over",
            )
            return None
        github.remove_label(args.repo, args.number, label)
    except SystemExit:
        # not admitted, so no later job would free it
        github.remove_label(args.repo, args.number, IN_PROGRESS)
        raise
    return others


def admit(args):
    issue = github.get(f"repos/{args.repo}/issues/{args.number}")
    if reason := refusal(args, issue):
        refuse(args, IMPLEMENT, "spec", reason)
        return
    others = take(args, IMPLEMENT, "spec")
    if others is None:
        return
    github.write_outputs(admitted="true")
    tickets = github.sub_issues(args.repo, args.number)
    why = "the spec has sub-issues" if tickets else "the spec has no sub-issues"
    start = f"The factory took this spec. It runs `{github.skill_of(tickets)}`, since {why}."
    if others:
        start += f" It waits for the run of #{others[0]} to end."
    github.comment(args.repo, args.number, start)


def fix_refusal(args, pull):
    """Why the findings of this pull request cannot be fixed, or None."""
    if not by_maintainer(args):
        return f"only the maintainer may apply `{FIX_REVIEW}` or re-run the factory"
    head = pull["head"]
    # a deleted fork leaves no repository
    ours = (head["repo"] or {}).get("full_name") == args.repo
    if not ours or not github.spec_of(head["ref"]):
        return "this is not a pull request of the factory"
    if pull["state"] != "open":
        return "the pull request is not open"
    if IN_PROGRESS in github.labels_of(pull):
        return f"the factory has already taken this pull request (`{IN_PROGRESS}`)"
    comments = github.pages(f"repos/{args.repo}/issues/{args.number}/comments?per_page=100")
    if not github.latest_reviews(comments) and not github.instructions(
        args.repo, args.number, args.owner, comments
    ):
        return "there is neither a review comment nor an instruction of the maintainer"
    return None


def admit_fix(args):
    pull = github.get(f"repos/{args.repo}/pulls/{args.number}")
    if reason := fix_refusal(args, pull):
        refuse(args, FIX_REVIEW, "pull request", reason)
        return
    if take(args, FIX_REVIEW, "pull request") is None:
        return
    github.write_outputs(admitted="true", spec=github.spec_of(pull["head"]["ref"]))


def finish(args):
    github.remove_label(args.repo, args.number, IN_PROGRESS)
    if args.result != "success":
        github.comment(
            args.repo,
            args.number,
            f"@{args.owner} the factory run ended in {args.result}: {args.run_url}. "
            f"Apply `{IMPLEMENT}` again to resume.",
        )


def finish_fix(args):
    github.remove_label(args.repo, args.number, IN_PROGRESS)
    if args.result != "success":
        github.comment(
            args.repo,
            args.spec,
            f"@{args.owner} the fix run of #{args.number} ended in {args.result}: "
            f"{args.run_url}. Apply `{FIX_REVIEW}` to the pull request to run it again.",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(required=True)
    for name, action in (
        ("admit", admit),
        ("finish", finish),
        ("admit-fix", admit_fix),
        ("finish-fix", finish_fix),
    ):
        command = commands.add_parser(name)
        command.set_defaults(action=action)
        command.add_argument("--repo", required=True)
        command.add_argument("--number", required=True, type=int)
        command.add_argument("--owner", required=True)
        if action in (admit, admit_fix):
            for flag in ("--sender", "--actor", "--triggering-actor"):
                command.add_argument(flag, required=True)
        else:
            command.add_argument("--result", required=True)
            command.add_argument("--run-url", required=True)
        if action is finish_fix:
            command.add_argument("--spec", required=True, type=int)
    args = parser.parse_args()
    args.action(args)


if __name__ == "__main__":
    main()
