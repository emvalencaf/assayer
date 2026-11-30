"""What the factory's scripts share: the calls to gh and the names they agree on.

The factory is the implement and fix review tasks of docs/software-factory.md.
"""

import json
import os
import re
import subprocess
import sys
from urllib.parse import quote

from review_comment import REVIEWS

IMPLEMENT = "ai-sdlc:implement"
FIX_REVIEW = "ai-sdlc:fix-review"
IN_PROGRESS = "ai-sdlc:in-progress"
# the author of the comments the workflows post with their own token
BOT = "github-actions[bot]"
# what follows it in a factory comment is the handoff for the next session
HANDOFF = "<!-- factory-handoff -->"
# in the body of the factory's pull request: what its merge closes
DELIVERED = re.compile(r"<!-- factory-delivered tickets=([\d,]*) complete=(\w+) -->")
# options of git: push with the token of GH_TOKEN, and no credential the checkout may hold
GH_CREDENTIALS = ("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential")
# a comment of GitHub is refused above 65536 characters
COMMENT_LENGTH = 60000


def branch_of(number):
    return f"feat/factory-spec-{number}"


def delivered_marker(tickets, complete):
    listed = ",".join(map(str, sorted(tickets)))
    return f"<!-- factory-delivered tickets={listed} complete={'true' if complete else 'false'} -->"


def read_delivered(body):
    """The delivered tickets and whether the spec is complete, or None without a marker."""
    found = DELIVERED.search(body)
    if not found:
        return None
    return {int(number) for number in found[1].split(",") if number}, found[2] == "true"


def spec_of(branch):
    """The spec that a branch of the factory delivers, or None for any other branch."""
    found = re.fullmatch(branch_of(r"(\d+)"), branch)
    return int(found[1]) if found else None


def skill_of(tickets):
    return "factory-implement-spec" if tickets else "factory-implement"


def api(path, *flags):
    """The response of ``gh api``; fails the step when the call does."""
    done = subprocess.run(["gh", "api", path, *flags], capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"factory: gh api {path} failed: {done.stderr.strip()}")
    return done.stdout


def get(path):
    return json.loads(api(path))


def pages(path):
    """Every item of a list, whatever the number of pages."""
    lines = api(path, "--paginate", "--jq", ".[] | @json")
    return [json.loads(line) for line in lines.splitlines()]


def sub_issues(repo, number):
    """The sub-issues of the spec that belong to this repository."""
    found = pages(f"repos/{repo}/issues/{number}/sub_issues?per_page=100")
    return [issue for issue in found if issue["repository_url"].endswith(f"/repos/{repo}")]


def latest_reviews(comments):
    """The latest comment of each review task, by the name of the task."""
    found = {}
    for task, (title, *_) in REVIEWS.items():
        for comment in comments:
            body = comment["body"] or ""
            if comment["user"]["login"] == BOT and body.startswith(f"## {title} of "):
                found[task] = comment
    return found


def instructions(repo, number, owner, comments):
    """What the maintainer wrote on a pull request, oldest first.

    Args:
        repo: Owner and name of the repository.
        number: The pull request.
        owner: The maintainer, the only author kept.
        comments: Its conversation comments, as already read.

    Returns:
        Conversation comments, comments on the diff and review bodies, each with the
        time it was written under ``at``.
    """
    inline = pages(f"repos/{repo}/pulls/{number}/comments?per_page=100")
    reviews = pages(f"repos/{repo}/pulls/{number}/reviews?per_page=100")
    found = [
        said | {"at": said.get("created_at") or said.get("submitted_at") or ""}
        for said in [*comments, *inline, *reviews]
        if said["user"]["login"] == owner and (said["body"] or "").strip()
    ]
    return sorted(found, key=lambda said: said["at"])


def labels_of(issue):
    return [label["name"] for label in issue["labels"]]


def comment(repo, number, body):
    if len(body) > COMMENT_LENGTH:
        body = body[:COMMENT_LENGTH] + "\n\n*Cut: the rest does not fit in a comment.*"
    api(f"repos/{repo}/issues/{number}/comments", "-f", f"body={body}")


def add_label(repo, number, label):
    api(f"repos/{repo}/issues/{number}/labels", "-f", f"labels[]={label}")


def remove_label(repo, number, label):
    """Remove the label; one that is already gone is not an error."""
    path = f"repos/{repo}/issues/{number}/labels/{quote(label, safe='')}"
    done = subprocess.run(["gh", "api", "-X", "DELETE", path], capture_output=True, text=True)
    if done.returncode and "HTTP 404" not in done.stderr:
        sys.exit(f"factory: cannot remove {label} from #{number}: {done.stderr.strip()}")


def write_outputs(**values):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        for name, value in values.items():
            output.write(f"{name}={value}\n")
