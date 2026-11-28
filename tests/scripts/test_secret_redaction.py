"""Secrets in what a run reads or produces, through the saving command line."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "save_transcripts.py"
RUN_URL = "https://github.invalid/assayer/actions/runs/42"

# Built by concatenation, so that no tracked file matches the detector.
DASHES = "-" * 5
BODY = ["b3BlbnNzaC1rZXktdjEAfake" + "A" * 46, "QyNTUxOQAAACBfake" + "B" * 53]
BEGIN = f"{DASHES}BEGIN OPENSSH " + f"PRIVATE KEY{DASHES}"
END = f"{DASHES}END OPENSSH " + f"PRIVATE KEY{DASHES}"
DEPLOY_KEY = "\n".join([BEGIN, *BODY, END])
# no known format, so only the comparison of values can find it
JOB_TOKEN = "job-token-" + "7f3a9c" * 6

FORMATS = {
    "subscription token format": "sk-ant-" + "oat01-" + "A" * 40,
    "GitHub token format": "ghs" + "_" + "B" * 36,
    "private key format": DEPLOY_KEY.replace("fake", "other"),
}
# each exact value, with what the step holds for the comparison
VALUES = {"ASSAYER_RUNS_DEPLOY_KEY value": DEPLOY_KEY, "GITHUB_TOKEN value": JOB_TOKEN}
SECRETS = FORMATS | VALUES
PLACES = {
    "main transcript": "review/2026-11-28-42-abc.jsonl",
    "subagent transcript": "review/2026-11-28-42-abc/subagents/agent-1.jsonl",
    "subagent metadata": "review/2026-11-28-42-abc/subagents/agent-1.meta.json",
}


def git(*args, cwd):
    done = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    return done.stdout


@pytest.fixture
def runs(tmp_path):
    path = tmp_path / "runs.git"
    git("init", "-q", "--bare", "--initial-branch=main", str(path), cwd=tmp_path)
    return path


def line(text):
    return json.dumps({"type": "user", "content": text}) + "\n"


@pytest.fixture
def save(tmp_path, runs):
    """Run the saving script over a session whose files hold the given texts."""

    def run(main="hello", subagent="hello", meta="hello", answer=None, session=True, raw=None):
        projects = tmp_path / "projects"
        project = projects / "-home-runner-work-assayer"
        if session:
            subagents = project / "abc" / "subagents"
            subagents.mkdir(parents=True, exist_ok=True)
            (project / "abc.jsonl").write_text(line(main))
            (subagents / "agent-1.jsonl").write_text(line(subagent))
            (subagents / "agent-1.meta.json").write_text(line(meta))
        execution = tmp_path / "execution.json"
        if answer is not None:
            result = {"type": "result", "subtype": "success", "result": answer}
            execution.write_text(json.dumps([result]))
        if raw is not None:
            execution.write_text(raw)
        return subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                *("--task", "review", "--run-id", "42", "--date", "2026-11-28"),
                *("--projects", str(projects), "--remote", str(runs)),
                *("--execution-file", str(execution), "--run-url", RUN_URL),
                *("--known-hosts", str(tmp_path / "known_hosts")),
            ],
            env={
                "PATH": os.environ["PATH"],
                "HOME": str(tmp_path),
                "GITHUB_TOKEN": JOB_TOKEN,
                # git does not use ssh against a local remote
                "ASSAYER_RUNS_DEPLOY_KEY": DEPLOY_KEY + "\n",
            },
            capture_output=True,
            text=True,
        )

    return run


def pushed(runs):
    names = git("ls-tree", "-r", "--name-only", "main", cwd=runs).split()
    return {name: git("show", f"main:{name}", cwd=runs) for name in names}


def alerts(runs):
    return [text for name, text in pushed(runs).items() if name.startswith("alerts/")]


def assert_absent(secret, text):
    escaped = json.dumps(secret)[1:-1]
    for form in [secret, escaped, *secret.splitlines()]:
        if "KEY" + DASHES not in form:
            assert form not in text


@pytest.mark.parametrize("name", SECRETS)
@pytest.mark.parametrize("place", ["main", "subagent", "meta"])
def test_a_secret_in_a_saved_file_is_redacted_and_recorded(save, runs, name, place):
    secret = SECRETS[name]

    result = save(**{place: f"before {secret} after"})

    assert result.returncode == 0, result.stderr
    path = dict(zip(["main", "subagent", "meta"], PLACES.values(), strict=True))[place]
    saved = pushed(runs)[path]
    assert json.loads(saved)["content"] == f"before [REDACTED: {name}] after"
    (alert,) = alerts(runs)
    assert f"- {name} in `{path}`" in alert
    assert "task: review" in alert
    assert RUN_URL in alert
    for text in [saved, alert, result.stdout, result.stderr]:
        assert_absent(secret, text)


@pytest.mark.parametrize("name", SECRETS)
def test_a_secret_in_the_answer_is_recorded(save, runs, name):
    secret = SECRETS[name]

    result = save(answer=f"## Standards\n\n{secret}")

    assert result.returncode == 0, result.stderr
    (alert,) = alerts(runs)
    assert f"- {name} in `the agent's answer`" in alert
    assert_absent(secret, alert + result.stdout + result.stderr)


@pytest.mark.parametrize("name", SECRETS)
def test_a_secret_in_an_execution_file_cut_short_is_recorded(save, runs, name):
    secret = SECRETS[name]
    # what a cancelled run may leave: not valid JSON, so there is no answer to decode
    cut = json.dumps([{"type": "assistant", "content": f"read {secret}"}])[:-3]

    result = save(raw=cut)

    assert result.returncode == 0, result.stderr
    (alert,) = alerts(runs)
    assert f"- {name} in `the execution file`" in alert
    assert "answer" not in alert
    assert_absent(secret, alert + result.stdout + result.stderr)


@pytest.mark.parametrize(
    "read",
    [
        "".join(f"{n}\t{text}\n" for n, text in enumerate(DEPLOY_KEY.splitlines(), 1)),
        "\n".join(DEPLOY_KEY.splitlines()[:2]),
        "found: " + BODY[1],
        json.dumps({"stdout": DEPLOY_KEY}),
    ],
    ids=["numbered-lines", "cut-before-the-end", "one-line-of-it", "json-inside-json"],
)
def test_the_deploy_key_is_redacted_however_the_agent_read_it(save, runs, read):
    result = save(main=read)

    assert result.returncode == 0, result.stderr
    saved = pushed(runs)[PLACES["main transcript"]]
    json.loads(saved)
    for text in BODY:
        assert text not in saved
    assert alerts(runs)


def test_without_a_finding_the_transcript_is_unchanged_and_nothing_is_recorded(save, runs):
    result = save(main="BEGIN [A-Z ]*PRIVATE KEY and sk-ant- are only mentions", answer="fine")

    assert result.returncode == 0, result.stderr
    assert sorted(pushed(runs)) == sorted(PLACES.values())
    assert pushed(runs)[PLACES["main transcript"]] == line(
        "BEGIN [A-Z ]*PRIVATE KEY and sk-ant- are only mentions"
    )


def test_a_finding_does_not_change_what_the_job_prints(save):
    clean = save()
    found = save(main=JOB_TOKEN + " again")

    assert (found.returncode, found.stdout, found.stderr) == (0, clean.stdout, clean.stderr)


def test_saving_the_same_finding_twice_records_it_once(save, runs):
    assert save(main=JOB_TOKEN).returncode == 0

    result = save(main=JOB_TOKEN)

    assert result.returncode == 0, result.stderr
    assert len(alerts(runs)) == 1


def test_an_answer_is_recorded_even_without_a_transcript(save, runs):
    result = save(answer=JOB_TOKEN, session=False)

    assert result.returncode == 1
    assert "no transcript" in result.stderr
    assert len(alerts(runs)) == 1
    assert "GITHUB_TOKEN" not in result.stdout + result.stderr


def test_a_failed_push_fails_without_mentioning_the_finding(save, runs):
    assert save().returncode == 0
    hook = runs / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)

    result = save(main=JOB_TOKEN)

    assert result.returncode == 1
    assert "push failed" in result.stderr
    for word in ["REDACTED", "alert", "secret", "GITHUB_TOKEN", JOB_TOKEN]:
        assert word not in result.stdout + result.stderr


def test_no_tracked_file_matches_the_detector(monkeypatch):
    root = Path(__file__).parents[2]
    monkeypatch.syspath_prepend(str(root / "scripts"))
    from secret_detector import redact

    for name in git("ls-files", "-z", "--cached", "--others", "--exclude-standard", cwd=root).split(
        "\0"
    ):
        if name and (root / name).is_file():
            assert not redact((root / name).read_text(errors="replace"))[1], name


# a key that is not ours, so that only its format can find it
OTHER_BODY = "MIIEfake" + "C" * 56
OTHER_BEGIN = f"{DASHES}BEGIN RSA " + f"PRIVATE KEY{DASHES}"


@pytest.mark.parametrize(
    "read, left",
    [
        (f"1:{OTHER_BEGIN}\n2:{OTHER_BODY}\n", "1:"),
        (f"{OTHER_BEGIN}\nProc-Type: 4,ENCRYPTED\nDEK-Info: AES-128-CBC,0F\n\n{OTHER_BODY}", ""),
    ],
    ids=["grep-prefixes", "encrypted"],
)
def test_a_cut_key_that_is_not_ours_leaves_no_body_behind(save, runs, read, left):
    result = save(main=read)

    assert result.returncode == 0, result.stderr
    saved = pushed(runs)[PLACES["main transcript"]]
    assert json.loads(saved)["content"] == f"{left}[REDACTED: private key format]"


def test_a_fine_grained_github_token_is_redacted(save, runs):
    token = "github" + "_pat_" + "D" * 22 + "_" + "E" * 59

    assert save(main=f"before {token} after").returncode == 0

    saved = pushed(runs)[PLACES["main transcript"]]
    assert json.loads(saved)["content"] == "before [REDACTED: GitHub token format] after"


@pytest.mark.parametrize(
    "token",
    ["gh" + "p_" + "F" * 36, "gh" + "s_" + "eyJ" + "G" * 40 + ".H_H-H." + "I" * 20],
    ids=["after-a-newline", "app-token-without-an-id"],
)
def test_a_github_token_is_redacted_whole(save, runs, token):
    assert save(main=f"line\n{token} after").returncode == 0

    saved = pushed(runs)[PLACES["main transcript"]]
    assert json.loads(saved)["content"] == "line\n[REDACTED: GitHub token format] after"


@pytest.mark.parametrize(
    "text",
    [
        "test_the_right_files_are_read_by_each_review_of_a_pull_request",
        "syntax_highlight_of_the_code_blocks_in_the_rendered_page",
        "the BEGIN OPENSSH PRIVATE " + "KEY header is what the detector looks for",
    ],
    ids=["right", "highlight", "header-mentioned"],
)
def test_ordinary_text_is_not_a_finding(save, runs, text):
    assert save(main=text).returncode == 0

    assert pushed(runs)[PLACES["main transcript"]] == line(text)
    assert not alerts(runs)
