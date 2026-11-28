# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Build the pull request comment from the review agent's answer.

The answer is the result recorded in the action's execution file. The comment is posted
on a public repository, so an answer that looks like it holds a credential is refused.
"""

import argparse
import json
import re
import sys
from pathlib import Path

GITHUB_LIMIT = 65_536
CUT_NOTICE = (
    "\n\n_The review was cut here to fit a GitHub comment; the transcript has all of it._\n"
)
NO_SPEC = (
    "## Spec\n\nNo issue by a maintainer is cited in this pull request or its commits, "
    "so only the Standards axis ran."
)
CREDENTIALS = re.compile(
    r"sk-ant-[A-Za-z0-9_-]{20,}|gh[a-z]_[A-Za-z0-9_.-]{30,}|BEGIN [A-Z ]*PRIVATE KEY"
)


def refuse(reason):
    sys.exit(f"review_comment: {reason}")


def read_answer(execution_file):
    messages = json.loads(Path(execution_file).read_text())
    results = [m for m in messages if m.get("type") == "result"]
    if not results or results[-1].get("subtype") != "success" or results[-1].get("is_error"):
        refuse("the agent did not finish with a successful result")
    return results[-1].get("result", "").strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--execution-file", required=True)
    parser.add_argument("--head", required=True, help="the reviewed commit")
    parser.add_argument("--spec-file", required=True, type=Path, help="absent without a spec")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()

    answer = read_answer(args.execution_file)
    has_spec = args.spec_file.is_file()
    for heading in ["## Standards", "## Spec"] if has_spec else ["## Standards"]:
        if not re.search(rf"^{heading}\b", answer, re.MULTILINE):
            refuse(f"the answer has no '{heading}' section")
    if CREDENTIALS.search(answer):
        refuse("the answer looks like it holds a credential; nothing is posted")

    parts = [f"## Automated review of {args.head}", answer]
    if not has_spec:
        parts.append(NO_SPEC)
    comment = "\n\n".join(parts) + "\n"
    if len(comment) > GITHUB_LIMIT:
        comment = comment[: GITHUB_LIMIT - len(CUT_NOTICE)] + CUT_NOTICE
    args.out.write_text(comment)


if __name__ == "__main__":
    main()
