"""The workflow of assayer-runs that opens an issue for each new alert record."""

import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

SOURCE = Path(__file__).parents[2] / ".github" / "assayer-runs" / "secret-alert.yml"
FAKE_GH = """#!{python}
import json, sys
from pathlib import Path

arguments = sys.argv[1:]
body = Path(arguments[arguments.index("--body-file") + 1]).read_text()
with open({log!r}, "a") as log:
    log.write(json.dumps({{"arguments": arguments, "body": body}}) + "\\n")
"""


def workflow():
    loaded = yaml.safe_load(SOURCE.read_text())
    loaded["on"] = loaded.pop(True)  # YAML 1.1 reads `on` as true
    return loaded


def git(*args, cwd):
    identity = ["-c", "user.name=t", "-c", "user.email=t@invalid"]
    done = subprocess.run(
        ["git", *identity, *args], cwd=cwd, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


def commit(repository, name, text):
    path = repository / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    git("add", "--all", cwd=repository)
    git("commit", "-q", "-m", name, cwd=repository)
    return git("rev-parse", "HEAD", cwd=repository)


def run_alert(tmp_path, repository, before, after):
    log = tmp_path / "gh.log"
    tools = tmp_path / "bin"
    tools.mkdir()
    gh = tools / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable, log=str(log)))
    gh.chmod(0o755)
    (steps,) = [job["steps"] for job in workflow()["jobs"].values()]
    (script,) = [s["run"] for s in steps if "run" in s]
    env = {"PATH": f"{tools}:/usr/bin:/bin", "RUNNER_TEMP": str(tmp_path)}
    env |= {"BEFORE": before, "AFTER": after, "GITHUB_REPOSITORY": "owner/runs"}
    subprocess.run(["bash", "-c", script], cwd=repository, env=env, check=True)
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def test_each_new_record_opens_an_issue_that_repeats_it_and_says_what_to_do(tmp_path):
    repository = tmp_path / "runs"
    repository.mkdir()
    git("init", "-q", cwd=repository)
    before = commit(repository, "alerts/old.md", "old record\n")
    commit(repository, "review/transcript.jsonl", "{}\n")
    commit(repository, "alerts/first.md", "- GITHUB_TOKEN value in `review/a.jsonl`\n")
    after = commit(repository, "alerts/second.md", "- private key format in `b`\n")

    calls = run_alert(tmp_path, repository, before, after)

    assert len(calls) == 2
    first = calls[0]
    assert first["arguments"][:4] == ["issue", "create", "--repo", "owner/runs"]
    assert "@emvalencaf" in first["body"]
    assert "- GITHUB_TOKEN value in `review/a.jsonl`" in first["body"]
    for instruction in (
        "claude setup-token",
        "gh secret set CLAUDE_CODE_OAUTH_TOKEN -R emvalencaf/assayer",
        "gh repo deploy-key delete",
        "gh repo deploy-key add",
        "gh secret set ASSAYER_RUNS_DEPLOY_KEY -R emvalencaf/assayer",
    ):
        assert instruction in first["body"]


def test_it_runs_on_pushed_records_with_its_own_token_and_nothing_more():
    loaded = workflow()
    text = SOURCE.read_text()

    assert loaded["on"] == {"push": {"branches": ["main"], "paths": ["alerts/**"]}}
    assert loaded["permissions"] == {"contents": "read", "issues": "write"}
    assert "secrets." not in text
    for action in re.findall(r"uses:\s*(\S+)", text):
        assert re.fullmatch(r"[^@]+@[0-9a-f]{40}", action), action
