# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Push the transcripts of an agent run to the private runs repository.

Every session found under the projects folder is saved as
``<task>/<date>-<run_id>-<session_id>.jsonl``, with its subagent transcripts under
``<task>/<date>-<run_id>-<session_id>/subagents/``. The session id is taken from the file
name, because a failed run does not report one.

What is pushed, and the execution file of the agent, are examined for secrets. A secret is
redacted before it is committed, and the same push adds a record under ``alerts/`` that
names it and where it was, never its value. Nothing printed here tells a finding apart,
because the log of a public repository is public.

The output of ``rtk gain --format json``, when given, is saved as
``<task>/<date>-<run_id>-rtk-gain-<digest>.json``. It was written where the agent ran, so
only the known numbers of its summary are kept.

The deploy key is read from ``ASSAYER_RUNS_DEPLOY_KEY`` when set; it is written to a
temporary file only while this script runs.
"""

import argparse
import datetime
import hashlib
import json
import math
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from secret_detector import redact

KEY_VARIABLE = "ASSAYER_RUNS_DEPLOY_KEY"
# the secrets the saving step already holds, compared by value
HELD_VARIABLES = (KEY_VARIABLE, "GITHUB_TOKEN")
PUSH_ATTEMPTS = 5
AUTHOR_NAME = "assayer agent runs"
AUTHOR_EMAIL = "agent-runs@invalid"
GAIN_FIELDS = (
    "total_commands",
    "total_input",
    "total_output",
    "total_saved",
    "avg_savings_pct",
    "total_time_ms",
    "avg_time_ms",
    "oversized_excluded",
)


def copy_session(transcript, folder, name):
    """Copy the transcripts of one session and return the files written."""
    folder.mkdir(parents=True, exist_ok=True)
    main_copy = folder / f"{name}.jsonl"
    shutil.copyfile(transcript, main_copy)
    subagents = transcript.with_suffix("") / "subagents"
    if subagents.is_dir():
        shutil.copytree(subagents, folder / name / "subagents", dirs_exist_ok=True)
    return [main_copy, *sorted(p for p in (folder / name).rglob("*") if p.is_file())]


def redact_file(path, values, by_format=True):
    """Redact a file in place, keeping every other byte, and return what was found."""
    text = path.read_bytes().decode("utf-8", "surrogateescape")
    redacted, found = redact(text, values, by_format)
    if found:
        path.write_bytes(redacted.encode("utf-8", "surrogateescape"))
    return found


def examine_execution_file(path, values):
    """What was found in the execution file and in the answer it records."""
    if not path or not Path(path).is_file():
        return []
    text = Path(path).read_text(errors="replace")
    findings = [(name, "the execution file") for name in redact(text, values)[1]]
    try:
        results = [m for m in json.loads(text) if m.get("type") == "result"]
        answer = results[-1]["result"]
    except (ValueError, LookupError, AttributeError, TypeError):
        # a cancelled run leaves no answer; the raw file was examined above
        return findings
    return findings + [(name, "the agent's answer") for name in redact(str(answer), values)[1]]


def read_findings(path):
    """What an earlier step of the job found, outside what this one examines."""
    if not path or not Path(path).is_file():
        return []
    return [(name, where) for name, where in json.loads(Path(path).read_text())]


def read_gain(path):
    """The record to save of an RTK summary, or None when it holds no known number."""
    if not path or not Path(path).is_file():
        return None
    try:
        summary = json.loads(Path(path).read_bytes())["summary"]
        numbers = {
            name: summary[name]
            for name in GAIN_FIELDS
            # by exact type: a bool is an int too
            if type(summary.get(name)) in (int, float) and math.isfinite(summary[name])
        }
    except (ValueError, LookupError, TypeError, AttributeError, ArithmeticError, RecursionError):
        numbers = {}
    if not numbers:
        print("save_transcripts: RTK summary not saved", file=sys.stderr)
        return None
    return json.dumps({"summary": numbers}) + "\n"


def write_gain(clone, args, record):
    """Write the record, named after its content so that another attempt keeps its own."""
    digest = hashlib.sha256(record.encode()).hexdigest()[:12]
    folder = clone / args.task
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{args.date}-{args.run_id}-rtk-gain-{digest}.json").write_text(record)


def write_alert(clone, args, findings):
    """Add the record of the findings, named after its content so that it is added once."""
    lines = [f"task: {args.task}", f"run: {args.run_url or args.run_id}", ""]
    lines += [f"- {name} in `{where}`" for name, where in findings]
    record = "\n".join(lines) + "\n"
    digest = hashlib.sha256(record.encode()).hexdigest()[:12]
    folder = clone / "alerts"
    folder.mkdir(exist_ok=True)
    (folder / f"{args.date}-{args.run_id}-{args.task}-{digest}.md").write_text(record)


def git(*args, cwd, env, check=True):
    done = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True)
    if check and done.returncode:
        sys.exit(f"save_transcripts: git {args[0]} failed: {done.stderr.strip()}")
    return done


def push(clone, env):
    """Push, rebasing on what another run pushed in the meantime."""
    for attempt in range(1, PUSH_ATTEMPTS + 1):
        done = git("push", "-q", "origin", "HEAD", cwd=clone, env=env, check=False)
        if not done.returncode:
            return
        if attempt == PUSH_ATTEMPTS:
            sys.exit(f"save_transcripts: git push failed: {done.stderr.strip()}")
        git("pull", "-q", "--rebase", cwd=clone, env=env)


def ssh_environment(scratch, known_hosts):
    """The environment for git, with ssh limited to the deploy key when one is given."""
    env = dict(os.environ)
    key = env.pop(KEY_VARIABLE, "")
    if not key:
        return env
    if not known_hosts:
        sys.exit(f"save_transcripts: {KEY_VARIABLE} needs --known-hosts")
    key_file = scratch / "deploy-key"
    key_file.touch(mode=0o600)
    key_file.write_text(key.rstrip("\n") + "\n")
    options = {
        "IdentitiesOnly": "yes",
        "IdentityAgent": "none",
        "StrictHostKeyChecking": "yes",
        "UserKnownHostsFile": known_hosts,
    }
    command = ["ssh", "-F", "/dev/null", "-i", str(key_file)]
    for name, value in options.items():
        command += ["-o", f"{name}={value}"]
    env["GIT_SSH_COMMAND"] = shlex.join(command)
    return env


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--task", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--remote", required=True)
    parser.add_argument("--projects", type=Path, default=Path.home() / ".claude" / "projects")
    parser.add_argument("--date", default=datetime.datetime.now(datetime.UTC).date().isoformat())
    parser.add_argument("--execution-file", help="exists when the agent ran")
    parser.add_argument("--findings", help="a JSON list of [name, place] to add to the alert")
    parser.add_argument("--rtk-gain", help="output of rtk gain --format json")
    parser.add_argument("--known-hosts")
    parser.add_argument("--run-url", help="named in an alert record")
    args = parser.parse_args()

    values = {name: os.environ.get(name, "") for name in HELD_VARIABLES}
    sessions = sorted(args.projects.glob("*/*.jsonl"))
    found = examine_execution_file(args.execution_file, values) + read_findings(args.findings)
    # a sealed package already carries what the agent job found in the execution file
    findings = list(dict.fromkeys(found))
    gain = read_gain(args.rtk_gain)
    ran = args.execution_file and Path(args.execution_file).is_file()
    missing = f"save_transcripts: the agent ran and left no transcript in {args.projects}"
    # also what a job with no agent prints when it has findings to record
    idle = "save_transcripts: the agent did not run, nothing to save"
    if not sessions and not findings and not gain:
        if ran:
            sys.exit(missing)
        print(idle)
        return

    with tempfile.TemporaryDirectory() as temporary:
        scratch = Path(temporary)
        env = ssh_environment(scratch, args.known_hosts)
        clone = scratch / "runs"
        git("clone", "-q", "--depth=1", args.remote, str(clone), cwd=scratch, env=env)
        for transcript in sessions:
            name = f"{args.date}-{args.run_id}-{transcript.stem}"
            for copy in copy_session(transcript, clone / args.task, name):
                where = copy.relative_to(clone).as_posix()
                findings += [(name, where) for name in redact_file(copy, values)]
        if gain:
            write_gain(clone, args, gain)
        if findings:
            write_alert(clone, args, findings)
        git("add", "--all", cwd=clone, env=env)
        if git("status", "--porcelain", cwd=clone, env=env).stdout:
            for role in ("AUTHOR", "COMMITTER"):
                env |= {f"GIT_{role}_NAME": AUTHOR_NAME, f"GIT_{role}_EMAIL": AUTHOR_EMAIL}
            git("commit", "-q", "-m", f"{args.task}: run {args.run_id}", cwd=clone, env=env)
            push(clone, env)
            message = f"save_transcripts: saved {len(sessions)} session(s)"
        else:
            message = "save_transcripts: already saved"
    if not sessions and ran:
        sys.exit(missing)
    print(message if sessions else idle)


if __name__ == "__main__":
    main()
