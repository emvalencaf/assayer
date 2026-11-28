#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.11"
# ///
"""Lint the comments of the given Python files.

Fails on a coded `noqa` or `type: ignore` without a reason; the reason is a second
comment on the same line. Code-less suppressions are left to ruff (PGH003, PGH004).
Warns, without failing, on comments that read like an instruction to agents, a
workaround or a decision, and on long comment blocks;
in GitHub Actions the warnings are annotations. Skips files that are not
`.py`/`.pyi`, and the vendored `.agents/` and `.claude/`.
Usage: check_comments.py FILE...
"""

import os
import re
import sys
import tokenize
from pathlib import Path
from typing import NamedTuple

VENDORED = (".agents", ".claude")
MAX_BLOCK = 6
SUPPRESSION = re.compile(r"(?:(?:ruff|flake8)\s*:\s*)?noqa\b|type:\s*ignore\b", re.I)
CODED = re.compile(r"(?:noqa\s*:\s*[A-Z]+[0-9]+|type:\s*ignore\s*\[)", re.I)
OTHER_DIRECTIVE = re.compile(r"(?:fmt|pyright|pragma)\b", re.I)
AGENT = re.compile(r"\b(?:agents?|claude|llms?)\b", re.I)
ORDER = re.compile(r"\b(?:must|never|do not)\b", re.I)
PHRASE = re.compile(
    r"\b(?:(?:do not|don't) (?:change|remove)|workaround|hack|for now|we decided|instead of)\b",
    re.I,
)


class Finding(NamedTuple):
    path: Path
    line: int
    column: int
    message: str


def reads_like_a_note_to_agents(comment: str) -> bool:
    return bool(PHRASE.search(comment) or (AGENT.search(comment) and ORDER.search(comment)))


def unexplained_suppression(comment: str) -> bool:
    parts = [p.strip() for p in comment.split("#") if p.strip()]
    directives = [p for p in parts if SUPPRESSION.match(p)]
    reasons = [p for p in parts if p not in directives and not OTHER_DIRECTIVE.match(p)]
    return any(CODED.search(p) for p in directives) and not reasons


def long_blocks(comments: list[tokenize.TokenInfo]) -> list[tuple[tokenize.TokenInfo, int]]:
    """Return (first comment, length) of each too long run of full-line comments."""
    full_line = [t for t in comments if not t.line[: t.start[1]].strip()]
    metadata: set[int] = set()
    opening = None
    previous = None
    for token in full_line:
        row, text = token.start[0], token.string.rstrip()
        if previous is not None and row != previous + 1:
            opening = None
        if opening is None and text == "# /// script":
            opening = row
        elif opening is not None and text == "# ///":
            metadata.update(range(opening, row + 1))
            opening = None
        previous = row

    runs: list[list[tokenize.TokenInfo]] = []
    for token in full_line:
        if token.start[0] in metadata:
            continue
        if runs and token.start[0] == runs[-1][-1].start[0] + 1:
            runs[-1].append(token)
        else:
            runs.append([token])
    return [(run[0], len(run)) for run in runs if len(run) > MAX_BLOCK]


def check(path: Path) -> tuple[list[Finding], list[Finding]]:
    """Return the (errors, warnings) of one file."""
    if path.suffix not in (".py", ".pyi") or path.parts[0] in VENDORED:
        return [], []
    if path.is_symlink() or not path.is_file():
        return [], []
    try:
        with path.open("rb") as handle:
            comments = [t for t in tokenize.tokenize(handle.readline) if t.type == tokenize.COMMENT]
    except (SyntaxError, tokenize.TokenError, UnicodeDecodeError) as exc:
        return [Finding(path, 1, 1, f"cannot read comments: {exc}")], []

    def at(token: tokenize.TokenInfo, message: str) -> Finding:
        return Finding(path, token.start[0], token.start[1] + 1, message)

    errors, warnings = [], []
    for token in comments:
        if unexplained_suppression(token.string):
            errors.append(
                at(
                    token,
                    "suppression without a reason "
                    "(add a second comment: '# type: ignore[code]  # reason')",
                )
            )
        if reads_like_a_note_to_agents(token.string):
            warnings.append(
                at(
                    token,
                    "comment reads like an instruction, workaround or decision "
                    "(see CODE_STANDARDS.md, Comments)",
                )
            )
    for first, length in long_blocks(comments):
        warnings.append(at(first, f"comment block of {length} lines"))
    return errors, warnings


def warn(finding: Finding) -> None:
    path, line, column, message = finding
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::warning file={path},line={line},col={column}::{message}")
    else:
        print(f"{path}:{line}:{column}: warning: {message}", file=sys.stderr)


def main(files: list[str]) -> int:
    failed = False
    for name in files:
        errors, warnings = check(Path(name))
        for path, line, column, message in errors:
            print(f"{path}:{line}:{column}: {message}", file=sys.stderr)
        for warning in warnings:
            warn(warning)
        failed = failed or bool(errors)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
