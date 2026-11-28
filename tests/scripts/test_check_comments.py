"""The comment lint, through its command line."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "check_comments.py"


@pytest.fixture
def lint(tmp_path):
    """Run the lint on one file with the given source."""

    def run(source, name="sample.py", env=None):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(SCRIPT), name],
            cwd=tmp_path,
            env=env or {},
            capture_output=True,
            text=True,
        )

    return run


@pytest.mark.parametrize(
    "comment",
    [
        "# type: ignore[misc]",
        "# noqa: E501",
        "# NOQA:E501, F401",
        "# ruff: noqa: E501",
        "# type: ignore[misc]  #",
        "# type: ignore[misc]  # noqa: E501",
        "# noqa: E501 the line is long",
        "# type: ignore [misc]",
        "# type: ignore[misc]  # fmt: skip",
        "# type: ignore[misc]  # pragma: no cover",
        "# pyright: ignore  # noqa: E501",
    ],
)
def test_coded_suppression_without_a_reason_fails_naming_file_and_line(lint, comment):
    result = lint(f"x = 1\ny = 2  {comment}\n")

    assert result.returncode == 1
    assert "sample.py:2:" in result.stderr


@pytest.mark.parametrize(
    "source",
    [
        "y = 2  # type: ignore[misc]  # the stub is wrong\n",
        "y = 2  # noqa: E501  # a URL cannot be wrapped\n",
        "# ruff: noqa: E501  # generated file\n",
        "y = 2  # noqa\n",
        "y = 2  # type: ignore\n",
        "# the noqa comments need a reason\n",
        's = "# noqa: E501"\n',
        '"""Docstring.\n\n# type: ignore[misc]\n"""\n',
    ],
)
def test_explained_suppressions_code_less_ones_and_strings_pass(lint, source):
    result = lint(source)

    assert result.returncode == 0
    assert result.stdout + result.stderr == ""


@pytest.mark.parametrize(
    "comment",
    [
        "# Agents must keep this order",
        "# an LLM should never reorder these",
        "# Claude: do not touch",
        "# DO NOT CHANGE the order",
        "# don't remove this call",
        "# workaround for the stub",
        "# a hack until 3.12",
        "# skipped for now",
        "# we decided to cache it",
        "# a list instead of a set",
    ],
)
def test_comment_addressed_to_agents_warns_without_failing(lint, comment):
    result = lint(f"x = 1\n{comment}\ny = 2\n")

    assert result.returncode == 0
    assert "sample.py:2:1: warning:" in result.stderr


@pytest.mark.parametrize(
    "source",
    [
        "# the agent returns a trajectory\n",
        "# the value must be positive\n",
        "# hackathon scores for nowhere\n",
        "# userAgent must be set\n",
        'x = "workaround, for now"\n',
        '"""We decided: agents must never do this."""\n',
    ],
)
def test_ordinary_comments_and_strings_do_not_warn(lint, source):
    result = lint(source)

    assert result.returncode == 0
    assert result.stdout + result.stderr == ""


def test_warnings_are_github_annotations_in_actions(lint):
    result = lint("x = 1  # for now\n", env={"GITHUB_ACTIONS": "true"})

    assert result.returncode == 0
    assert "::warning file=sample.py,line=1,col=8::" in result.stdout


def block(lines, indent=""):
    return "".join(f"{indent}# line {i}\n" for i in range(lines))


def test_a_block_of_seven_comment_lines_warns_once_at_its_first_line(lint):
    result = lint("x = 1\n" + block(7) + "y = 2\n")

    assert result.returncode == 0
    assert result.stderr.count("warning:") == 1
    assert "sample.py:2:1: warning: comment block of 7 lines" in result.stderr


def test_a_block_of_indented_comments_at_the_end_of_a_file_warns(lint):
    result = lint("def f():\n    pass\n" + block(8, indent="    "))

    assert "sample.py:3:5: warning: comment block of 8 lines" in result.stderr


@pytest.mark.parametrize(
    "source",
    [
        block(6),
        block(4) + "\n" + block(4),
        block(4) + "x = 1\n" + block(4),
        "".join(f"x{i} = 1  # trailing\n" for i in range(8)),
        "# /// script\n" + block(8) + "# ///\n",
        "#!/usr/bin/env -S uv run\n# /// script\n" + block(8) + "# ///\n",
        's = """\n' + block(8) + '"""\n',
    ],
)
def test_short_blocks_script_metadata_and_strings_do_not_warn(lint, source):
    result = lint(source)

    assert result.stdout + result.stderr == ""


def test_only_script_metadata_is_exempt_from_the_block_length(lint):
    result = lint("# /// notes\n" + block(8) + "# ///\n")

    assert "comment block of 10 lines" in result.stderr


def test_an_unclosed_metadata_block_is_still_a_long_block(lint):
    result = lint("# /// script\n" + block(8))

    assert "comment block of 9 lines" in result.stderr


@pytest.mark.parametrize(
    "name", [".agents/skills/x.py", ".claude/hooks/x.py", "notes.md", "setup.sh"]
)
def test_vendored_and_non_python_files_are_skipped(lint, name):
    result = lint("x = 1  # noqa: E501\n", name=name)

    assert result.returncode == 0
    assert result.stdout + result.stderr == ""


def test_stub_files_are_checked(lint):
    result = lint("x: int  # type: ignore[misc]\n", name="sample.pyi")

    assert result.returncode == 1


def test_a_file_that_cannot_be_tokenized_fails(lint):
    result = lint('s = """never closed\n')

    assert result.returncode == 1
    assert "sample.py" in result.stderr
    assert "Traceback" not in result.stderr
