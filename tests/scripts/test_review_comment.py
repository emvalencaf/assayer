"""The review comment built from the agent's answer, through the command line."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "review_comment.py"
BOTH = "## Standards\n\nNo findings.\n\n## Spec\n\nOne requirement is missing."


@pytest.fixture
def compose(tmp_path):
    def run(answer=BOTH, spec=True, messages=None, review="code"):
        execution = tmp_path / "execution.json"
        result_message = {"type": "result", "subtype": "success", "result": answer}
        execution.write_text(json.dumps(messages or [{"type": "system"}, result_message]))
        spec_file = tmp_path / "spec.md"
        if spec:
            spec_file.write_text("# Issue #7")
        out = tmp_path / "comment.md"
        done = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--review",
                review,
                "--execution-file",
                str(execution),
                "--head",
                "abc1234",
                "--spec-file",
                str(spec_file),
                "--out",
                str(out),
            ],
            capture_output=True,
            text=True,
        )
        return done, out

    return run


def test_the_comment_names_the_commit_and_keeps_both_sections(compose):
    done, out = compose()

    assert done.returncode == 0, done.stderr
    comment = out.read_text()
    assert comment.startswith("## Automated review of abc1234\n")
    assert BOTH in comment


def test_without_a_spec_the_comment_says_only_standards_ran(compose):
    done, out = compose("## Standards\n\nNo findings.", spec=False)

    assert done.returncode == 0, done.stderr
    assert "No issue by a maintainer is cited" in out.read_text()
    assert "## Spec" in out.read_text()


@pytest.mark.parametrize(
    "answer, spec",
    [("Looks good to me.", True), ("## Standards\n\nNo findings.", True), ("", False)],
)
def test_an_answer_without_the_expected_sections_is_refused(compose, answer, spec):
    done, out = compose(answer, spec=spec)

    assert done.returncode == 1
    assert not out.exists()


@pytest.mark.parametrize(
    "secret",
    [
        "sk-ant-oat01-" + "A" * 40,
        "ghs_" + "A" * 36,
        "ghs_123456_" + "eyJhbGci." + "A" * 30 + "." + "B" * 20,
        "-----BEGIN OPENSSH " + "PRIVATE KEY-----",
    ],
    ids=["subscription-token", "github-token", "github-app-token", "private-key"],
)
@pytest.mark.parametrize("answer", [BOTH, "Here it is:"], ids=["with-sections", "without-sections"])
def test_an_answer_with_a_credential_is_withheld_and_nothing_tells(compose, answer, secret):
    done, out = compose(f"{answer}\n\n{secret}")

    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    assert not out.exists()


@pytest.mark.parametrize(
    "messages",
    [
        [{"type": "system"}],
        [{"type": "result", "subtype": "error_max_turns"}],
        [{"type": "result", "subtype": "success", "is_error": True, "result": BOTH}],
    ],
    ids=["no-result", "error", "success-with-error"],
)
def test_a_run_without_a_successful_result_gives_no_comment(compose, messages):
    done, out = compose(messages=messages)

    assert done.returncode == 1
    assert not out.exists()


def test_an_answer_too_long_for_github_is_cut_and_says_so(compose):
    done, out = compose(f"{BOTH}\n\n{'x' * 80_000}")

    assert done.returncode == 0, done.stderr
    assert len(out.read_text()) <= 65_536
    assert "cut" in out.read_text()[-200:]


def test_the_prompt_review_comment_has_its_own_title_and_sections(compose):
    answer = "## Prompt\n\nNo findings.\n\n## Spec\n\nNo findings."

    done, out = compose(answer, review="prompt")

    assert done.returncode == 0, done.stderr
    assert out.read_text() == f"## Automated prompt review of abc1234\n\n{answer}\n"


def test_without_a_spec_the_prompt_review_has_no_spec_section_and_says_why(compose):
    done, out = compose("## Prompt\n\nNo findings.", spec=False, review="prompt")

    assert done.returncode == 0, done.stderr
    assert "No issue by a maintainer is cited" in out.read_text()
    assert "only the Prompt axis ran" in out.read_text()
    assert "## Spec" not in out.read_text()


@pytest.mark.parametrize(
    "answer", [BOTH, "## Prompt\n\nNo findings."], ids=["code-answer", "no-spec-section"]
)
def test_a_prompt_review_without_its_sections_is_refused(compose, answer):
    done, out = compose(answer, review="prompt")

    assert done.returncode == 1
    assert not out.exists()
