# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Push the transcripts of an agent run to the private runs repository.

Every session found under the projects folder is saved as
``<task>/<date>-<run_id>-<session_id>.jsonl``, with its subagent transcripts under
``<task>/<date>-<run_id>-<session_id>/subagents/``. The session id is taken from the file
name, because a failed run does not report one.

The deploy key is read from ``ASSAYER_RUNS_DEPLOY_KEY`` when set; it is written to a
temporary file only while this script runs.
"""

import argparse
import datetime
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KEY_VARIABLE = "ASSAYER_RUNS_DEPLOY_KEY"
PUSH_ATTEMPTS = 5
AUTHOR_NAME = "assayer agent runs"
AUTHOR_EMAIL = "agent-runs@invalid"


def find_sessions(projects):
    return sorted(projects.glob("*/*.jsonl"))


def copy_session(transcript, folder, prefix):
    name = f"{prefix}-{transcript.stem}"
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(transcript, folder / f"{name}.jsonl")
    subagents = transcript.with_suffix("") / "subagents"
    if subagents.is_dir():
        shutil.copytree(subagents, folder / name / "subagents", dirs_exist_ok=True)


def git(*args, cwd, env):
    done = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"save_transcripts: git {args[0]} failed: {done.stderr.strip()}")
    return done.stdout


def push(clone, env):
    """Push, rebasing on what another run pushed in the meantime."""
    for attempt in range(1, PUSH_ATTEMPTS + 1):
        done = subprocess.run(
            ["git", "push", "-q", "origin", "HEAD"],
            cwd=clone,
            env=env,
            capture_output=True,
            text=True,
        )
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
    parser.add_argument("--known-hosts")
    args = parser.parse_args()

    sessions = find_sessions(args.projects)
    if not sessions:
        if args.execution_file and Path(args.execution_file).is_file():
            sys.exit(f"save_transcripts: the agent ran and left no transcript in {args.projects}")
        print("save_transcripts: the agent did not run, nothing to save")
        return

    with tempfile.TemporaryDirectory() as temporary:
        scratch = Path(temporary)
        env = ssh_environment(scratch, args.known_hosts)
        clone = scratch / "runs"
        git("clone", "-q", "--depth=1", args.remote, str(clone), cwd=scratch, env=env)
        for transcript in sessions:
            copy_session(transcript, clone / args.task, f"{args.date}-{args.run_id}")
        git("add", "--all", cwd=clone, env=env)
        if not git("status", "--porcelain", cwd=clone, env=env):
            print("save_transcripts: already saved")
            return
        for role in ("AUTHOR", "COMMITTER"):
            env |= {f"GIT_{role}_NAME": AUTHOR_NAME, f"GIT_{role}_EMAIL": AUTHOR_EMAIL}
        git("commit", "-q", "-m", f"{args.task}: run {args.run_id}", cwd=clone, env=env)
        push(clone, env)
    print(f"save_transcripts: saved {len(sessions)} session(s)")


if __name__ == "__main__":
    main()
