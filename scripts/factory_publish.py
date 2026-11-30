# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Publish the work of an implement or fix review run, from the package its checks let through.

``deliver`` and ``ready`` are the only commands that run with the maintainer's token:
``deliver`` returns a ready pull request to draft, pushes the branch and opens or updates
the draft; ``ready`` marks it ready. ``ci`` waits for the CI run of the pushed commit, and
``report`` comments the outcome and the handoff on the spec.

``deliver-fix`` and ``report-fix`` do it for a fix review run. The first pushes with the
maintainer's token and leaves the pull request as it is; a branch that moved during the run
gets nothing. The second reports on the spec, and on the pull request only for that case.

Nothing in the package is run: it is read as text, and the branch is pushed unchecked out.
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import factory_github as github
from factory_github import FIX_REVIEW, HANDOFF

FINAL = ("done", "wontfix")
STATUSES = ("pending", "done", "skipped", "wontfix")
FIX_STATUSES = ("done", "not done", "left to the maintainer")
# the commit title format of CONTRIBUTING.md
TITLE = re.compile(
    r"(feat|fix|docs|refactor|style|test|chore|build|ci|perf|revert)(\([^)]+\))?: \S.*"
)
MARKERS = re.compile(r"<!--\s*factory-.*?-->\n?", re.DOTALL)


def read_text(package, name):
    file = package / "out" / name
    return file.read_text(errors="replace").strip() if file.is_file() else ""


def read_report(package):
    """The agent's report, with only the fields that are as the prompt describes them."""
    try:
        found = json.loads(read_text(package, "report.json"))
        tickets = {
            ticket["number"]: ticket for ticket in found["tickets"] if ticket["status"] in STATUSES
        }
        return {
            "complete": found["complete"] is True,
            "reason": str(found.get("reason", "")),
            "tickets": tickets,
        }
    except (ValueError, LookupError, TypeError, AttributeError):
        # the run still publishes, and the comment says why it is not complete
        reason = "the report of the run is missing or unreadable"
        return {"complete": False, "reason": reason, "tickets": {}}


def assess(args):
    """The status of every ticket, whether the spec is complete, and the report."""
    report = read_report(args.package)
    statuses = {}
    for ticket in github.sub_issues(args.repo, args.number):
        number = ticket["number"]
        if "wontfix" in github.labels_of(ticket):
            statuses[number] = "wontfix"
        elif ticket["state"] == "closed":
            statuses[number] = "done"
        else:
            statuses[number] = report["tickets"].get(number, {}).get("status", "pending")
    complete = (
        args.agent == "success"
        and report["complete"]
        and all(status in FINAL for status in statuses.values())
    )
    return statuses, complete, report


def git(*args):
    done = subprocess.run(["git", *args], capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"factory_publish: git {args[0]} failed: {done.stderr.strip()}")
    return done.stdout.strip()


def gh(*args):
    done = subprocess.run(["gh", *map(str, args)], capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"factory_publish: gh {args[0]} {args[1]} failed: {done.stderr.strip()}")


def open_pull_request(args):
    owner = args.repo.split("/")[0]
    found = github.get(
        f"repos/{args.repo}/pulls?state=open&base=development&head={owner}:{args.branch}"
    )
    return found[0] if found else None


def remote_head(ref):
    return git("ls-remote", "origin", ref).split("\t")[0]


def push_branch(ref):
    git(*github.GH_CREDENTIALS, "push", "-q", "origin", f"{ref}:{ref}")


def push(args, pull, head):
    ref = f"refs/heads/{args.branch}"
    if remote_head(ref) == head:
        return
    if pull and not pull["draft"]:
        gh("pr", "ready", pull["number"], "--repo", args.repo, "--undo")
    push_branch(ref)


def body_of(args, pull, statuses, complete, report):
    delivered, _ = github.read_delivered((pull or {}).get("body") or "") or (set(), False)
    delivered |= {
        number
        for number, ticket in report["tickets"].items()
        if ticket["status"] == "done" and number in statuses
    }
    written = read_text(args.package, "pr-body.md")
    if not written:
        # a run that left no body keeps the one there is
        written = (pull or {}).get("body") or "The factory run left no description."
    written = MARKERS.sub("", written).strip()
    spec = f"Spec: #{args.number}"
    if not written.endswith(spec):
        written += f"\n\n{spec}"
    return f"{written}\n\n{github.delivered_marker(delivered, complete)}\n"


def deliver(args):
    statuses, complete, report = assess(args)
    head = git("rev-parse", f"refs/heads/{args.branch}")
    if not git("rev-list", head, f"^{args.dev}"):
        github.write_outputs(pr="", sha="", complete="false")
        return
    pull = open_pull_request(args)
    push(args, pull, head)

    title = read_text(args.package, "pr-title.txt").split("\n")[0]
    if not TITLE.fullmatch(title):
        title = "" if pull else f"feat(factory): implement spec #{args.number}"
    with tempfile.TemporaryDirectory() as folder:
        body = Path(folder) / "body.md"
        body.write_text(body_of(args, pull, statuses, complete, report))
        fields = ["-F", f"body=@{body}"]
        if title:
            fields += ["-f", f"title={title}"]
        if pull:
            number = pull["number"]
            github.api(f"repos/{args.repo}/pulls/{number}", "-X", "PATCH", *fields)
        else:
            created = github.api(
                f"repos/{args.repo}/pulls",
                *fields,
                *("-f", "base=development", "-f", f"head={args.branch}", "-F", "draft=true"),
            )
            number = json.loads(created)["number"]
    github.write_outputs(pr=number, sha=head, complete="true" if complete else "false")


def push_unless_moved(args):
    """``pushed``, ``nothing``, ``moved`` or ``closed``, and the commit that was pushed."""
    if github.get(f"repos/{args.repo}/pulls/{args.pr}")["state"] != "open":
        return "closed", ""
    ref = f"refs/heads/{args.branch}"
    if remote_head(ref) != args.start:
        return "moved", ""
    head = git("rev-parse", ref)
    if head == args.start:
        return "nothing", ""
    try:
        # never forced, so that a push landing after the check above is refused
        push_branch(ref)
    except SystemExit:
        if remote_head(ref) == args.start:
            raise
        return "moved", ""
    return "pushed", head


def deliver_fix(args):
    result, sha = push_unless_moved(args)
    github.write_outputs(result=result, sha=sha)


def ci(args):
    path = f"repos/{args.repo}/actions/workflows/ci.yml/runs?head_sha={args.sha}&event=pull_request"
    deadline = time.monotonic() + args.timeout
    while True:
        runs = github.get(path)["workflow_runs"]
        if runs and runs[0]["status"] == "completed":
            result = "success" if runs[0]["conclusion"] == "success" else "failure"
            break
        if time.monotonic() >= deadline:
            result = "timeout"
            break
        time.sleep(args.interval)
    github.write_outputs(ci=result)


def ready(args):
    gh("pr", "ready", args.pr, "--repo", args.repo)


def why_draft(args, report):
    if args.agent != "success":
        return "the run did not finish"
    if args.ci == "failure":
        return "CI did not pass"
    if args.ci == "timeout":
        return "CI did not finish in time"
    if args.ready == "failure":
        return "marking it ready failed"
    return report["reason"] or "not every ticket is done"


def withheld(args):
    """Why the checks let nothing through."""
    if args.why == "protected":
        return "Nothing was published: the run changed `.github/` or `scripts/`."
    if args.publish:
        return "Nothing from this run was published."
    return "Nothing was published: the run left no checked package."


def outcome(args, report):
    if args.publish != "true":
        return withheld(args)
    if args.delivered != "success":
        return "Publishing failed. The work is in the artifact of the run."
    if not args.pr:
        return "There is nothing to deliver: the branch holds no work beyond development."
    if args.ready == "success":
        return f"Pull request #{args.pr} is ready for review."
    return f"Pull request #{args.pr} stays a draft: {why_draft(args, report)}"


def report_on_spec(args):
    statuses, _, report = assess(args)
    parts = [f"@{args.owner} {outcome(args, report)}", f"Run: {args.run_url}"]
    # what the agent wrote is repeated only when it was cleared for publication
    if args.publish != "true":
        github.comment(args.repo, args.number, "\n\n".join(parts))
        return
    left = []
    for number, status in sorted(statuses.items()):
        if status not in FINAL:
            reason = report["tickets"].get(number, {}).get("reason") or "no reason given"
            left.append(f"- #{number} ({status}): {reason}")
    if left:
        parts.append("Tickets left:\n\n" + "\n".join(left))
    if handoff := handoff_part(args.package):
        parts.append(handoff)
    github.comment(args.repo, args.number, "\n\n".join(parts))


def line_of(text):
    return "" if text is None else " ".join(str(text).split())


def item_line(item):
    """The line of one finding or instruction, or None when it is not as the prompt says."""
    try:
        if item["status"] not in FIX_STATUSES:
            return None
        line = (
            f"- {item['status']} ({line_of(item['source'])}) "
            f"`{line_of(item['file']) or 'no file'}`: {line_of(item['summary'])}"
        )
        if reason := line_of(item.get("reason", "")):
            line += f". Reason: {reason}"
        return line
    except (LookupError, TypeError, AttributeError):
        return None


def read_items(package):
    """What the report says of the findings and instructions, as parts of a comment."""
    try:
        items = list(json.loads(read_text(package, "report.json"))["items"])
    except (ValueError, LookupError, TypeError):
        return ["The report of the run is missing or unreadable."]
    lines = [line for item in items if (line := item_line(item))]
    parts = [MARKERS.sub("", "\n".join(lines))] if lines else []
    if bad := len(items) - len(lines):
        parts.append(f"Items of the report that could not be read: {bad}.")
    return parts


def handoff_part(package):
    """The handoff as later runs read it, or None when the run left none."""
    if handoff := read_text(package, "handoff.md"):
        return f"## Handoff\n\n{HANDOFF}\n{MARKERS.sub('', handoff)}"
    return None


def fix_outcome(args):
    """The outcome, and whether the branch is as the agent left it."""
    if args.publish != "true":
        return withheld(args), False
    if args.delivered != "success":
        return "Publishing failed. The work is in the artifact of the run.", False
    if args.result == "moved":
        return (
            f"Nothing was published: the branch received a push during the run. The work is in "
            f"the artifact of the run. Apply `{FIX_REVIEW}` to #{args.pr} again.",
            False,
        )
    if args.result == "closed":
        return f"Nothing was published: #{args.pr} is no longer open.", False
    if args.result == "pushed":
        said = [f"The fixes of #{args.pr} were pushed."]
    else:
        said = [f"There was nothing to push to #{args.pr}."]
    if args.agent != "success":
        said.append("The run did not finish.")
    if args.ci == "failure":
        said.append("CI did not pass.")
    elif args.ci == "timeout":
        said.append("CI did not finish in time.")
    return " ".join(said), True


def report_fix(args):
    said, published = fix_outcome(args)
    parts = [f"@{args.owner} {said}", f"Run: {args.run_url}"]
    if args.result == "moved":
        github.comment(args.repo, args.pr, "\n\n".join(parts))
    # what the agent wrote describes the branch only when its work is there
    if published:
        parts += read_items(args.package)
        if handoff := handoff_part(args.package):
            parts.append(handoff)
    github.comment(args.repo, args.number, "\n\n".join(parts))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(required=True)

    def command(name, action, *flags):
        added = commands.add_parser(name)
        added.set_defaults(action=action)
        added.add_argument("--repo", required=True)
        for flag in flags:
            added.add_argument(f"--{flag}", required=True)
        return added

    added = command("deliver", deliver, "branch", "dev", "agent")
    added.add_argument("--number", required=True, type=int)
    added.add_argument("--package", required=True, type=Path)
    added = command("ci", ci, "sha")
    added.add_argument("--timeout", type=int, default=1500)
    added.add_argument("--interval", type=int, default=30)
    command("ready", ready, "pr")
    command("deliver-fix", deliver_fix, "pr", "branch", "start")
    flags = ("pr", "owner", "agent", "publish", "why", "delivered", "result", "ci", "run-url")
    added = command("report-fix", report_fix, *flags)
    added.add_argument("--number", required=True, type=int, help="the spec")
    added.add_argument("--package", required=True, type=Path)
    flags = ("owner", "agent", "publish", "why", "delivered", "pr", "ci", "ready", "run-url")
    added = command("report", report_on_spec, *flags)
    added.add_argument("--number", required=True, type=int)
    added.add_argument("--package", required=True, type=Path)

    args = parser.parse_args()
    args.action(args)


if __name__ == "__main__":
    main()
