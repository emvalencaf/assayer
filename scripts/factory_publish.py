# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Publish the work of an implement run, from the package its checks let through.

``deliver`` and ``ready`` are the only commands that run with the maintainer's token:
``deliver`` returns a ready pull request to draft, pushes the branch and opens or updates
the draft; ``ready`` marks it ready. ``ci`` waits for the CI run of the pushed commit, and
``report`` comments the outcome and the handoff on the spec.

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
from factory_github import DELIVERED, HANDOFF

FINAL = ("done", "wontfix")
STATUSES = ("pending", "done", "skipped", "wontfix")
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


def push(args, pull, head):
    ref = f"refs/heads/{args.branch}"
    if git("ls-remote", "origin", ref).split("\t")[0] == head:
        return
    if pull and not pull["draft"]:
        gh("pr", "ready", pull["number"], "--repo", args.repo, "--undo")
    # the token of GH_TOKEN, and no credential the checkout may hold
    git(
        *("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential"),
        *("push", "-q", "origin", f"{ref}:{ref}"),
    )


def body_of(args, pull, statuses, complete, report):
    earlier = DELIVERED.search((pull or {}).get("body") or "")
    delivered = {int(n) for n in earlier["tickets"].split(",") if n} if earlier else set()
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
    tickets = ",".join(map(str, sorted(delivered)))
    return (
        f"{written}\n\n<!-- factory-delivered tickets={tickets} "
        f"complete={'true' if complete else 'false'} -->\n"
    )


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


def outcome(args, report):
    if args.publish != "true":
        if args.why == "protected":
            return "Nothing was published: the run changed `.github/` or `scripts/`."
        if args.publish:
            return "Nothing from this run was published."
        return "Nothing was published: the run left no checked package."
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
    if handoff := read_text(args.package, "handoff.md"):
        parts.append(f"## Handoff\n\n{HANDOFF}\n{MARKERS.sub('', handoff)}")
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
    facts = ("owner", "agent", "publish", "why", "delivered", "pr", "ci", "ready", "run-url")
    added = command("report", report_on_spec, *facts)
    added.add_argument("--number", required=True, type=int)
    added.add_argument("--package", required=True, type=Path)

    args = parser.parse_args()
    args.action(args)


if __name__ == "__main__":
    main()
