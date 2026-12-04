"""Saving agent transcripts, through the command line, against a local repository."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "save_transcripts.py"


def git(*args, cwd):
    done = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    return done.stdout


@pytest.fixture
def runs(tmp_path):
    """An empty bare repository standing for assayer-runs."""
    path = tmp_path / "runs.git"
    git("init", "-q", "--bare", "--initial-branch=main", str(path), cwd=tmp_path)
    return path


@pytest.fixture
def projects(tmp_path):
    return tmp_path / "projects"


def transcript(projects, session, content="main\n", subagents=()):
    project = projects / "-home-runner-work-assayer"
    project.mkdir(parents=True, exist_ok=True)
    (project / f"{session}.jsonl").write_text(content)
    for name in subagents:
        folder = project / session / "subagents"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(f"{name}\n")


@pytest.fixture
def save(tmp_path, projects, runs):
    def run(*extra, remote=None, env=None):
        env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)} | (env or {})
        return subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--task",
                "review",
                "--run-id",
                "42",
                "--date",
                "2026-11-28",
                "--projects",
                str(projects),
                "--remote",
                str(remote or runs),
                *extra,
            ],
            env=env,
            capture_output=True,
            text=True,
        )

    return run


def saved_files(runs):
    return git("ls-tree", "-r", "--name-only", "main", cwd=runs).split()


def test_main_and_subagent_transcripts_are_pushed(save, projects, runs):
    transcript(projects, "abc", "hello\n", subagents=["agent-1.jsonl", "agent-2.jsonl"])

    result = save()

    assert result.returncode == 0, result.stderr
    assert saved_files(runs) == [
        "review/2026-11-28-42-abc.jsonl",
        "review/2026-11-28-42-abc/subagents/agent-1.jsonl",
        "review/2026-11-28-42-abc/subagents/agent-2.jsonl",
    ]
    assert git("show", "main:review/2026-11-28-42-abc.jsonl", cwd=runs) == "hello\n"


def test_every_session_of_the_run_is_saved_next_to_earlier_ones(save, projects, runs):
    transcript(projects, "first")
    assert save().returncode == 0

    transcript(projects, "second")
    result = save()

    assert result.returncode == 0, result.stderr
    assert saved_files(runs) == [
        "review/2026-11-28-42-first.jsonl",
        "review/2026-11-28-42-second.jsonl",
    ]


def test_saving_the_same_transcript_twice_succeeds(save, projects):
    transcript(projects, "abc")
    assert save().returncode == 0

    result = save()

    assert result.returncode == 0, result.stderr


def test_nothing_to_save_when_the_agent_never_started(save, tmp_path):
    result = save("--execution-file", str(tmp_path / "absent.json"), remote="/nowhere")

    assert result.returncode == 0, result.stderr


def test_fails_when_the_agent_ran_and_left_no_transcript(save, tmp_path):
    execution = tmp_path / "execution.json"
    execution.write_text("[]")

    result = save("--execution-file", str(execution))

    assert result.returncode == 1
    assert "no transcript" in result.stderr


def test_fails_when_the_repository_cannot_be_reached(save, projects, tmp_path):
    transcript(projects, "abc")

    result = save(remote=tmp_path / "missing.git")

    assert result.returncode == 1
    assert "missing.git" in result.stderr


def test_a_push_that_loses_a_race_is_rebased_and_retried(save, projects, runs, tmp_path):
    transcript(projects, "first")
    assert save().returncode == 0
    hook = runs / "hooks" / "pre-receive"
    hook.write_text(
        f"#!/bin/sh\n[ -e '{tmp_path}/rejected' ] && exit 0\n: > '{tmp_path}/rejected'\nexit 1\n"
    )
    hook.chmod(0o755)
    transcript(projects, "second")

    result = save()

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "rejected").exists()
    assert "review/2026-11-28-42-second.jsonl" in saved_files(runs)


def test_a_deploy_key_needs_known_hosts(save, projects):
    transcript(projects, "abc")

    result = save(env={"ASSAYER_RUNS_DEPLOY_KEY": "not-a-real-key"})

    assert result.returncode == 1
    assert "--known-hosts" in result.stderr
    assert "not-a-real-key" not in result.stdout + result.stderr


FAKE_SSH = """#!{python}
import json, os, shlex, stat, sys
from pathlib import Path

key = Path(sys.argv[sys.argv.index("-i") + 1])
call = {{
    "arguments": sys.argv[1:],
    "key": key.read_text(),
    "mode": stat.S_IMODE(key.stat().st_mode),
    "key_in_environment": "ASSAYER_RUNS_DEPLOY_KEY" in os.environ,
}}
with open({log!r}, "a") as log:
    log.write(json.dumps(call) + "\\n")
service = shlex.split(sys.argv[-1])[0]
os.execvp("git", ["git", service.removeprefix("git-"), {runs!r}])
"""


def test_a_deploy_key_is_the_only_identity_ssh_gets(save, projects, runs, tmp_path):
    transcript(projects, "abc")
    log = tmp_path / "ssh.log"
    tools = tmp_path / "bin"
    tools.mkdir()
    ssh = tools / "ssh"
    ssh.write_text(FAKE_SSH.format(python=sys.executable, log=str(log), runs=str(runs)))
    ssh.chmod(0o755)

    result = save(
        "--known-hosts",
        str(tmp_path / "known_hosts"),
        remote="git@example.invalid:runs.git",
        env={
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "ASSAYER_RUNS_DEPLOY_KEY": "not-a-real-key",
        },
    )

    assert result.returncode == 0, result.stderr
    assert saved_files(runs) == ["review/2026-11-28-42-abc.jsonl"]
    assert "not-a-real-key" not in result.stdout + result.stderr
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert calls
    for call in calls:
        arguments = " ".join(call["arguments"])
        assert arguments.startswith("-F /dev/null -i ")
        for option in (
            "IdentitiesOnly=yes",
            "IdentityAgent=none",
            "StrictHostKeyChecking=yes",
            f"UserKnownHostsFile={tmp_path / 'known_hosts'}",
        ):
            assert f"-o {option}" in arguments
        assert call["key"] == "not-a-real-key\n"
        assert call["mode"] == 0o600
        assert not call["key_in_environment"]
    key_file = Path(calls[0]["arguments"][calls[0]["arguments"].index("-i") + 1])
    assert not key_file.exists()


def test_findings_of_another_step_reach_the_alert(save, projects, runs, tmp_path):
    transcript(projects, "abc")
    findings = tmp_path / "findings.json"
    findings.write_text(json.dumps([["private key format", "blob abc123 work"]]))

    result = save("--findings", str(findings))

    assert result.returncode == 0, result.stderr
    (alert,) = [name for name in saved_files(runs) if name.startswith("alerts/")]
    assert "private key format in `blob abc123 work`" in git("show", f"main:{alert}", cwd=runs)
    assert "private key" not in result.stdout + result.stderr


@pytest.mark.parametrize("content", ["[]", None])
def test_no_alert_when_the_other_step_found_nothing(save, projects, runs, tmp_path, content):
    transcript(projects, "abc")
    findings = tmp_path / "findings.json"
    if content:
        findings.write_text(content)

    assert save("--findings", str(findings)).returncode == 0
    assert saved_files(runs) == ["review/2026-11-28-42-abc.jsonl"]


def test_a_job_with_no_agent_records_findings_and_prints_nothing_apart(save, runs, tmp_path):
    findings = tmp_path / "findings.json"
    findings.write_text("[]")
    quiet = save("--findings", str(findings))
    findings.write_text(json.dumps([["private key format", "handoff.md"]]))

    result = save("--findings", str(findings))

    assert result.returncode == 0, result.stderr
    assert result.stdout + result.stderr == quiet.stdout + quiet.stderr
    assert [name.split("/")[0] for name in saved_files(runs)] == ["alerts"]


def test_a_finding_reported_twice_is_recorded_once(save, projects, runs, tmp_path):
    transcript(projects, "abc")
    findings = tmp_path / "findings.json"
    findings.write_text(json.dumps([["private key format", "the execution file"]] * 2))

    assert save("--findings", str(findings)).returncode == 0

    (alert,) = [name for name in saved_files(runs) if name.startswith("alerts/")]
    assert git("show", f"main:{alert}", cwd=runs).count("private key format") == 1


SUMMARY = {
    "total_commands": 3,
    "total_input": 900,
    "total_output": 600,
    "total_saved": 300,
    "avg_savings_pct": 33.3,
    "total_time_ms": 12,
    "avg_time_ms": 4,
    "oversized_excluded": 0,
}
GAIN = "review/2026-11-28-42-rtk-gain-"


def gain_file(tmp_path, content):
    path = tmp_path / "rtk-gain.json"
    path.write_text(content)
    return str(path)


def saved_gains(runs):
    names = [name for name in saved_files(runs) if name.startswith(GAIN)]
    return [json.loads(git("show", f"main:{name}", cwd=runs)) for name in names]


def test_the_rtk_summary_is_saved_next_to_the_transcript(save, projects, runs, tmp_path):
    transcript(projects, "abc")

    result = save("--rtk-gain", gain_file(tmp_path, json.dumps({"summary": SUMMARY})))

    assert result.returncode == 0, result.stderr
    assert "review/2026-11-28-42-abc.jsonl" in saved_files(runs)
    assert saved_gains(runs) == [{"summary": SUMMARY}]


def test_only_the_known_numbers_of_the_rtk_summary_are_saved(save, projects, runs, tmp_path):
    transcript(projects, "abc")
    content = (
        '{"history": ["cat secret"], "summary": {"total_commands": 3, "total_saved": "cat x",'
        ' "total_input": true, "total_output": [1], "avg_savings_pct": NaN,'
        ' "avg_time_ms": Infinity, "command": "ls", "extra": 7}}'
    )

    assert save("--rtk-gain", gain_file(tmp_path, content)).returncode == 0

    assert saved_gains(runs) == [{"summary": {"total_commands": 3}}]


@pytest.mark.parametrize(
    "content",
    [
        None,
        "",
        "not json",
        "[1]",
        '{"summary": [1]}',
        '{"summary": {}}',
        '{"summary": {"total_commands": "3"}}',
        "[" * 100_000,
        '{"summary": {"total_commands": ' + "9" * 10_000 + "}}",
    ],
    ids=["absent", "empty", "text", "list", "list-summary", "no-field", "string", "deep", "huge"],
)
def test_a_bad_rtk_summary_stops_nothing(save, projects, runs, tmp_path, content):
    transcript(projects, "abc")
    findings = tmp_path / "findings.json"
    findings.write_text(json.dumps([["private key format", "handoff.md"]]))
    path = str(tmp_path / "absent.json") if content is None else gain_file(tmp_path, content)

    result = save("--findings", str(findings), "--rtk-gain", path)

    assert result.returncode == 0, result.stderr
    assert ("RTK summary not saved" in result.stderr) == (content is not None)
    assert saved_gains(runs) == []
    assert "review/2026-11-28-42-abc.jsonl" in saved_files(runs)
    assert any(name.startswith("alerts/") for name in saved_files(runs))


def test_the_rtk_summary_is_saved_even_when_the_transcript_is_missing(save, runs, tmp_path):
    execution = tmp_path / "execution.json"
    execution.write_text("[]")
    gain = gain_file(tmp_path, json.dumps({"summary": SUMMARY}))

    result = save("--execution-file", str(execution), "--rtk-gain", gain)

    assert result.returncode == 1
    assert "no transcript" in result.stderr
    assert saved_gains(runs) == [{"summary": SUMMARY}]
