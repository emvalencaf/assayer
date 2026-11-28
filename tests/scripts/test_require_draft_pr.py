"""The PreToolUse hook that makes agents open pull requests as draft, run as Claude Code runs it."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "require_draft_pr.py"


def hook_input(command):
    return json.dumps(
        {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}
    )


def run(args, payload, env, **options):
    """Run a hook outside CI unless ``env`` says otherwise, wherever the tests run."""
    environment = {k: v for k, v in os.environ.items() if k != "GITHUB_ACTIONS"} | env
    return subprocess.run(
        args, input=payload, env=environment, capture_output=True, text=True, **options
    )


def run_hook(command, **env):
    return run([sys.executable, str(SCRIPT)], hook_input(command), env)


def denial(result):
    """The denial reason, or None when the hook lets the command through."""
    assert result.returncode == 0, result.stderr
    if not result.stdout:
        return None
    output = json.loads(result.stdout)["hookSpecificOutput"]
    assert output["hookEventName"] == "PreToolUse"
    assert output["permissionDecision"] == "deny"
    return output["permissionDecisionReason"]


@pytest.mark.parametrize("command", ["gh pr create", "gh pr new --base development --title t"])
def test_a_ready_pull_request_is_denied_with_both_instructions(command):
    reason = denial(run_hook(command))

    assert "--draft" in reason
    assert "gh pr ready" in reason


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --draft",
        "gh pr create -d --title t",
        "gh pr new --title t --draft",
        "gh pr create --draft=true",
        "gh pr create -fd",
        "gh pr create -dt title",
        "gh pr create -dB development",
        "gh pr create 2>&1 --draft",
        "gh pr create &>log --draft",
        "gh pr create >| log --draft",
        "timeout 60 gh pr create --draft",
        "gh pr create --help",
    ],
)
def test_a_draft_pull_request_passes(command):
    assert denial(run_hook(command)) is None


@pytest.mark.parametrize(
    "command",
    [
        "git push -u origin HEAD && gh pr create --title t",
        "git fetch; gh pr create",
        "git push\ngh pr create",
        "false || gh pr create",
        "echo body | gh pr create --body-file -",
        "(cd sub && gh pr create)",
        "if true; then gh pr create; fi",
        'url="$(gh pr create --title t)"',
        "echo `gh pr create`",
        "GH_PAGER= gh pr create",
        "rtk gh pr create",
        "timeout 60 gh pr create",
        "timeout -s KILL 5m gh pr create",
        "gh pr create 2>&1 | tail -1",
        "gh pr create -Bdevelopment",
        "diff <(gh pr create) out",
        "rtk proxy gh pr create",
        "/usr/bin/gh pr create",
        "gh -R owner/repo pr create",
        "gh pr -R owner/repo create",
        "gh pr create \\\n  --title t",
        "gh pr create --draft=false",
        "gh pr create --draft && gh pr create --base development",
        "gh pr create --title t && ls -d .",
        "gh pr create --title 'add --draft support'",
        'gh pr create --body "$(cat <<\'EOF\'\nUse --draft (it\'s "safer")\nEOF\n)"',
        "# don't forget the title\ngh pr create",
    ],
)
def test_the_command_is_found_inside_compound_commands(command):
    assert denial(run_hook(command)) is not None


@pytest.mark.parametrize(
    "command",
    [
        "gh pr view 1",
        "gh pr ready",
        "gh issue create --title t",
        "ls -la",
        "grep -rn 'gh pr create' docs",
        'git commit -m "docs: run gh pr create"',
        "echo gh pr create",
        "echo done # then gh pr create",
        "echo 'a && gh pr create'",
        "cat <<'EOF' > notes.md\ngh pr create\nEOF",
        "cat <<-EOF\n\tgh pr create\n\tEOF\nls",
        'gh issue create --body "$(cat <<EOF\ngh pr create\nEOF\n)"',
        "gh pr create --draft --body \"$(cat <<'EOF'\nthen gh pr create\nEOF\n)\"",
        "echo 'unclosed",
        "",
    ],
)
def test_other_commands_pass(command):
    assert denial(run_hook(command)) is None


def test_everything_passes_in_ci():
    assert denial(run_hook("gh pr create", GITHUB_ACTIONS="true")) is None


@pytest.mark.parametrize("payload", ["", "not json", "[]", '{"tool_input": null}'])
def test_unexpected_input_is_reported_without_blocking(payload):
    result = run([sys.executable, str(SCRIPT)], payload, {})

    # Exit status 2 is what blocks a tool call; 1 only reports.
    assert result.returncode == 1
    assert result.stdout == ""
    assert "require_draft_pr" in result.stderr


def run_registered_hook(command, project_dir):
    """Run what .claude/settings.json registers for Bash, the way Claude Code does."""
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    (matcher,) = [m for m in settings["hooks"]["PreToolUse"] if m["matcher"] == "Bash"]
    (hook,) = matcher["hooks"]
    env = {"CLAUDE_PROJECT_DIR": str(project_dir)}
    return run(hook["command"], hook_input(command), env, shell=True)


def test_the_project_settings_register_the_hook():
    assert denial(run_registered_hook("gh pr create", ROOT)) is not None


def test_a_checkout_without_the_script_does_not_block(tmp_path):
    assert denial(run_registered_hook("gh pr create", tmp_path)) is None


def test_a_here_string_is_not_a_heredoc():
    assert denial(run_hook("cat <<<word\ngh pr create")) is not None
