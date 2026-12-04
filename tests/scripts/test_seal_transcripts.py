"""Sealing what the agent job saves, and opening it on a clean runner."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "seal_transcripts.py"
KEY_VARIABLE = "ASSAYER_RUNS_TRANSCRIPT_KEY"
JOB_TOKEN = "job-token-of-the-agent-job-0123456789"
PROJECT = "-home-runner-work-assayer"


@pytest.fixture(scope="module")
def keys(tmp_path_factory):
    folder = tmp_path_factory.mktemp("keys")
    key, certificate = folder / "key.pem", folder / "public.pem"
    subprocess.run(
        [
            *("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1"),
            *("-subj", "/CN=test", "-keyout", str(key), "-out", str(certificate)),
        ],
        check=True,
        capture_output=True,
    )
    return key.read_text(), certificate


def run(*args, **env):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)],
        env={"PATH": os.environ["PATH"], **env},
        capture_output=True,
        text=True,
    )


def seal(tmp_path, certificate, extra=(), **env):
    return run(
        "seal",
        "--projects",
        tmp_path / "projects",
        "--execution-file",
        tmp_path / "execution.json",
        "--findings",
        tmp_path / "findings.json",
        "--certificate",
        certificate,
        "--out",
        tmp_path / "sealed",
        *extra,
        **env,
    )


def open_package(tmp_path, key):
    return run(
        "open",
        "--package",
        tmp_path / "sealed",
        "--out",
        tmp_path / "opened",
        **{KEY_VARIABLE: key},
    )


def opened(tmp_path, keys):
    result = open_package(tmp_path, keys[0])
    assert result.returncode == 0, result.stderr
    return tmp_path / "opened"


def findings(folder):
    return json.loads((folder / "findings.json").read_text())


@pytest.fixture
def agent(tmp_path, keys):
    """The files an agent run leaves, and a way to seal them."""
    session = tmp_path / "projects" / PROJECT / "abc"
    (session / "subagents").mkdir(parents=True)
    (session / "subagents" / "agent-1.jsonl").write_text("subagent words\n")
    (session / "subagents" / "agent-1.meta.json").write_text('{"meta": 1}')
    (tmp_path / "projects" / PROJECT / "abc.jsonl").write_text("main words\n")
    (tmp_path / "execution.json").write_text('[{"type": "result", "result": "answer words"}]')
    return lambda: seal(tmp_path, keys[1], GITHUB_TOKEN=JOB_TOKEN)


def test_everything_the_save_step_reads_travels(agent, tmp_path, keys):
    (tmp_path / "findings.json").write_text('[["private key format", "blob abc123"]]')
    assert agent().returncode == 0

    folder = opened(tmp_path, keys)

    session = folder / "projects" / PROJECT
    assert (session / "abc.jsonl").read_text() == "main words\n"
    assert (session / "abc/subagents/agent-1.jsonl").read_text() == "subagent words\n"
    assert (session / "abc/subagents/agent-1.meta.json").read_text() == '{"meta": 1}'
    assert "answer words" in (folder / "execution.json").read_text()
    assert findings(folder) == [["private key format", "blob abc123"]]


def test_nothing_in_the_package_is_in_clear(agent, tmp_path):
    (tmp_path / "findings.json").write_text('[["private key format", "blob abc123"]]')
    assert agent().returncode == 0

    (package,) = (tmp_path / "sealed").rglob("*")

    content = package.read_bytes()
    for clear in (b"main words", b"subagent words", b"answer words", b"blob abc123", b"abc.json"):
        assert clear not in content


def test_the_token_of_the_agent_job_is_redacted_by_value_before_sealing(agent, tmp_path, keys):
    transcript = tmp_path / "projects" / PROJECT / "abc.jsonl"
    transcript.write_text(f"saw {JOB_TOKEN}\n")
    assert agent().returncode == 0

    folder = opened(tmp_path, keys)

    assert (folder / "projects" / PROJECT / "abc.jsonl").read_text() == (
        "saw [REDACTED: GITHUB_TOKEN value]\n"
    )
    assert findings(folder) == [["GITHUB_TOKEN value", f"projects/{PROJECT}/abc.jsonl"]]
    # the original stays as it was
    assert JOB_TOKEN in transcript.read_text()


def test_a_secret_found_by_format_is_left_to_the_job_that_saves(agent, tmp_path, keys):
    token = "sk-ant-" + "x" * 30
    (tmp_path / "projects" / PROJECT / "abc.jsonl").write_text(token)
    assert agent().returncode == 0

    folder = opened(tmp_path, keys)

    # so that the alert names the file as assayer-runs holds it
    assert (folder / "projects" / PROJECT / "abc.jsonl").read_text() == token
    assert findings(folder) == []


def test_the_log_does_not_tell_a_finding_apart(agent, tmp_path):
    quiet = agent()
    (tmp_path / "projects" / PROJECT / "abc.jsonl").write_text(f"saw {JOB_TOKEN}\n")

    found = agent()

    assert quiet.returncode == found.returncode == 0
    assert quiet.stdout + quiet.stderr == found.stdout + found.stderr


def test_a_run_that_left_nothing_is_still_sealed(tmp_path, keys):
    result = seal(tmp_path, keys[1])
    assert result.returncode == 0, result.stderr

    folder = opened(tmp_path, keys)

    assert not (folder / "execution.json").exists()
    assert not list(folder.glob("projects/*/*.jsonl"))
    assert findings(folder) == []


def test_sealing_fails_without_the_public_key(agent, tmp_path):
    result = seal(tmp_path, tmp_path / "absent.pem")

    assert result.returncode == 1
    assert "absent.pem" in result.stderr
    assert not list((tmp_path / "sealed").glob("*"))


@pytest.mark.parametrize("key", ["", "not-a-key"])
def test_opening_fails_without_the_private_key(agent, tmp_path, key):
    assert agent().returncode == 0

    result = open_package(tmp_path, key)

    assert result.returncode == 1
    assert not list((tmp_path / "opened").rglob("*.jsonl"))


def test_a_link_in_the_package_is_refused(tmp_path, keys):
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "findings.json").symlink_to("/etc/hostname")
    subprocess.run(["tar", "-cf", tmp_path / "plain.tar", "-C", tree, "."], check=True)
    (tmp_path / "sealed").mkdir()
    subprocess.run(
        [
            *("openssl", "cms", "-encrypt", "-binary", "-aes-256-gcm", "-outform", "DER"),
            *("-in", tmp_path / "plain.tar"),
            *("-out", tmp_path / "sealed" / "transcript.cms", keys[1]),
        ],
        check=True,
    )

    result = open_package(tmp_path, keys[0])

    assert result.returncode == 1
    assert not (tmp_path / "opened" / "findings.json").is_symlink()


@pytest.mark.parametrize("content", ['{"summary": {"total_commands": 3}}', None])
def test_the_rtk_summary_travels_when_there_is_one(tmp_path, keys, content):
    summary = tmp_path / "rtk-gain.json"
    if content:
        summary.write_text(content)
    result = seal(tmp_path, keys[1], extra=["--rtk-gain", summary])
    assert result.returncode == 0, result.stderr

    copy = opened(tmp_path, keys) / "rtk-gain.json"

    assert (copy.read_text() if copy.exists() else None) == content


@pytest.mark.parametrize(("content", "mode"), [("{}", 0o000), ("x" * 100_000, 0o600)])
def test_an_rtk_summary_that_cannot_travel_does_not_stop_the_sealing(
    agent, tmp_path, keys, content, mode
):
    summary = tmp_path / "rtk-gain.json"
    summary.write_text(content)
    summary.chmod(mode)

    result = seal(tmp_path, keys[1], extra=["--rtk-gain", summary], GITHUB_TOKEN=JOB_TOKEN)

    assert result.returncode == 0, result.stderr
    folder = opened(tmp_path, keys)
    assert not (folder / "rtk-gain.json").exists()
    assert (folder / "projects" / PROJECT / "abc.jsonl").exists()
