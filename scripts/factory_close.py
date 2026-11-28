# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Close what a merged pull request of the factory delivered.

``Closes`` does not do it, because development is not the default branch. The tickets are
those the factory wrote in the body, read from ``PR_BODY``. The spec is closed once no
ticket is left; without tickets, only when the run delivered the whole of it.
"""

import argparse
import os
import re

import factory_github as github
from factory_github import DELIVERED


def close(repo, number):
    github.api(
        f"repos/{repo}/issues/{number}",
        *("-X", "PATCH", "-f", "state=closed", "-f", "state_reason=completed"),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True)
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--branch", required=True)
    args = parser.parse_args()

    branch = re.fullmatch(github.branch_of(r"(\d+)"), args.branch)
    found = DELIVERED.search(os.environ.get("PR_BODY", ""))
    if not branch or not found:
        print("factory_close: not a pull request of the factory")
        return
    spec = int(branch[1])
    delivered = {int(n) for n in found["tickets"].split(",") if n}

    tickets = github.sub_issues(args.repo, spec)
    left = []
    for ticket in tickets:
        if ticket["state"] == "closed" or "wontfix" in github.labels_of(ticket):
            continue
        if ticket["number"] in delivered:
            github.comment(args.repo, ticket["number"], f"Delivered by #{args.pr}.")
            close(args.repo, ticket["number"])
        else:
            left.append(ticket["number"])
    if not left and (tickets or found["complete"] == "true"):
        github.comment(args.repo, spec, f"Delivered by #{args.pr}.")
        close(args.repo, spec)


if __name__ == "__main__":
    main()
