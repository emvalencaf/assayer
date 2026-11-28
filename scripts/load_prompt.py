# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Hand an agent task its prompt, as committed on the stable branch.

``.github/prompts/<name>.md`` is read from a ref, never from the working directory, so that
a pull request does not change the prompt that runs on it. The text, after the line the
workflow gives, is written as the ``prompt`` step output.
"""

import argparse
import os
import secrets
import subprocess
import sys
from pathlib import Path

# "Prompts" in docs/software-factory.md says when this becomes master.
STABLE_REF = "refs/remotes/origin/development"


def read_prompt(ref, path):
    done = subprocess.run(["git", "show", f"{ref}:{path}"], capture_output=True, encoding="utf-8")
    if done.returncode:
        sys.exit(f"load_prompt: cannot read {path} at {ref}: {done.stderr.strip()}")
    if not done.stdout.strip():
        sys.exit(f"load_prompt: {path} is empty at {ref}")
    return done.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--prompt", required=True, help="name of the file in .github/prompts/")
    parser.add_argument("--first-line", required=True, help="what changes on each run")
    parser.add_argument("--ref", default=STABLE_REF)
    parser.add_argument("--output", type=Path, default=os.environ.get("GITHUB_OUTPUT"))
    args = parser.parse_args()
    if not args.output:
        sys.exit("load_prompt: no --output and no GITHUB_OUTPUT")

    text = f"{args.first_line}\n{read_prompt(args.ref, f'.github/prompts/{args.prompt}.md')}"
    # random, so that no line of the prompt can end the output early
    delimiter = f"prompt-{secrets.token_hex(16)}"
    with args.output.open("a", encoding="utf-8") as output:
        output.write(f"prompt<<{delimiter}\n{text}\n{delimiter}\n")
    print(f"load_prompt: {args.prompt} from {args.ref}")


if __name__ == "__main__":
    main()
