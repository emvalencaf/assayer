"""What keeps the subscription token from the commands and file tools of the agents."""

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[2]
SESSIONS = ("implement-session.yml", "fix-review-session.yml")
SANDBOX = "Install bubblewrap"
NO_ROOT = "Remove sudo and Docker"


def agent_steps(name):
    loaded = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text())
    return loaded["jobs"]["agent"]["steps"]


def step_key(step):
    return step.get("id", step.get("name"))


def step_names(name):
    return [step_key(s) for s in agent_steps(name)]


def named(name, step):
    (found,) = [s for s in agent_steps(name) if step_key(s) == step]
    return found


def run_step(tmp_path, step, failing=(), working=()):
    """Run a step's script with stub commands, none of which touches the machine.

    `sudo` only pretends to run what it is given. `sudo -n true` and `docker info`
    fail unless named in `working`; a command named in `failing` exits 1.
    """
    stubs = {
        "sudo": f'[ "$1" = -n ] && exit {0 if "sudo" in working else 1}\nexit 0',
        "docker": f"exit {0 if 'docker' in working else 1}",
        "bwrap": f"exit {1 if 'bwrap' in failing else 0}",
    }
    for command, body in stubs.items():
        path = tmp_path / command
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    script = named("implement-session.yml", step)["run"]
    return subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True).returncode


@pytest.mark.parametrize("name", SESSIONS)
def test_the_agent_commands_are_scrubbed_and_proc_is_denied(name):
    agent = named(name, "agent")

    assert agent["env"] == {"CLAUDE_CODE_SUBPROCESS_ENV_SCRUB": "1"}
    assert '--disallowedTools "Read(//proc/**)"' in agent["with"]["claude_args"].splitlines()


@pytest.mark.parametrize("name", SESSIONS)
def test_root_is_given_up_after_what_needs_it_and_right_before_the_agent(name):
    order = step_names(name)

    assert order[order.index(SANDBOX) :][:3] == [SANDBOX, NO_ROOT, "agent"]
    for step in agent_steps(name)[order.index("agent") :]:
        assert "sudo" not in step.get("run", "")


@pytest.mark.parametrize("name", SESSIONS)
def test_a_barrier_that_fails_stops_the_job(name):
    for step in (SANDBOX, NO_ROOT, "agent"):
        found = named(name, step)
        assert "continue-on-error" not in found
        assert "if" not in found


@pytest.mark.parametrize("step", [SANDBOX, NO_ROOT])
def test_both_sessions_raise_the_same_barriers(step):
    implement, fix = (named(name, step) for name in SESSIONS)

    assert implement == fix


def test_bubblewrap_must_work(tmp_path):
    assert run_step(tmp_path, SANDBOX) == 0
    assert run_step(tmp_path, SANDBOX, failing=["bwrap"]) != 0


@pytest.mark.parametrize("left", ["sudo", "docker"])
def test_neither_sudo_nor_docker_may_still_work(tmp_path, left):
    assert run_step(tmp_path, NO_ROOT) == 0
    assert run_step(tmp_path, NO_ROOT, working=[left]) != 0


@pytest.mark.parametrize("name", ["review.yml", "prompt-review.yml", "document.yml"])
def test_the_agents_without_a_shell_keep_proc_denied(name):
    text = (ROOT / ".github" / "workflows" / name).read_text()

    assert '--disallowedTools "Read(//proc/**),' in text
