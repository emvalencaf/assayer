# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Encrypt what the agent job saves, and decrypt it on a clean runner.

``seal`` runs where the agent had a shell and holds only the public certificate. It packs
the transcripts, the execution file, the findings of the packing step and the RTK summary
when there is one, redacts the one secret that job holds, its ``GITHUB_TOKEN``, from all but
that summary, of which the saving job keeps only numbers, and encrypts the whole. ``open`` runs
in the job that saves, with the private key in ``ASSAYER_RUNS_TRANSCRIPT_KEY``. Why:
docs/adr/0003-factory-agent-never-shares-a-job-with-the-maintainers-token.md

Nothing printed here tells a finding apart, because the log of a public repository is
public.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from save_transcripts import copy_session, examine_execution_file, read_findings, redact_file

KEY_VARIABLE = "ASSAYER_RUNS_TRANSCRIPT_KEY"
PACKAGE = "transcript.cms"
# a summary is a few hundred bytes
GAIN_LIMIT = 64 * 1024


def openssl(*args):
    done = subprocess.run(["openssl", "cms", *args], capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"seal_transcripts: openssl cms {args[0]} failed: {done.stderr.strip()}")


def copy_gain(source, target):
    """Copy the RTK summary, unless it would put the transcript at risk."""
    if not source or not source.is_file():
        return
    try:
        with source.open("rb") as file:
            content = file.read(GAIN_LIMIT + 1)
    except OSError:
        content = None
    if content is None or len(content) > GAIN_LIMIT:
        print("seal_transcripts: RTK summary left out", file=sys.stderr)
        return
    target.write_bytes(content)


def collect(args, tree):
    """Copy what the saving job reads into the tree, with the job token taken out."""
    values = {"GITHUB_TOKEN": os.environ.get("GITHUB_TOKEN", "")}
    findings = examine_execution_file(args.execution_file, values) + read_findings(args.findings)
    if args.execution_file.is_file():
        shutil.copyfile(args.execution_file, tree / "execution.json")
    copy_gain(args.rtk_gain, tree / "rtk-gain.json")
    for transcript in sorted(args.projects.glob("*/*.jsonl")):
        folder = tree / "projects" / transcript.parent.name
        for copy in copy_session(transcript, folder, transcript.stem):
            where = copy.relative_to(tree).as_posix()
            # formats are left to the job that saves, which names the file as it is saved
            findings += [(name, where) for name in redact_file(copy, values, by_format=False)]
    (tree / "findings.json").write_text(json.dumps(findings))


def seal(args):
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temporary:
        scratch = Path(temporary)
        tree = scratch / "tree"
        tree.mkdir()
        collect(args, tree)
        # uncompressed, so that the padding of tar hides the size of the findings
        with tarfile.open(scratch / "plain.tar", "w") as archive:
            archive.add(tree, arcname=".")
        openssl(
            *("-encrypt", "-binary", "-aes-256-gcm", "-outform", "DER"),
            *("-in", str(scratch / "plain.tar"), "-out", str(args.out / PACKAGE)),
            str(args.certificate),
        )
    print("seal_transcripts: sealed")


def open_package(args):
    key = os.environ.pop(KEY_VARIABLE, "")
    if not key:
        sys.exit(f"seal_transcripts: {KEY_VARIABLE} is not set")
    with tempfile.TemporaryDirectory() as temporary:
        scratch = Path(temporary)
        key_file = scratch / "key.pem"
        key_file.touch(mode=0o600)
        key_file.write_text(key.rstrip("\n") + "\n")
        openssl(
            *("-decrypt", "-binary", "-inform", "DER", "-inkey", str(key_file)),
            *("-in", str(args.package / PACKAGE), "-out", str(scratch / "plain.tar")),
        )
        with tarfile.open(scratch / "plain.tar") as archive:
            # the package was written where the agent ran: plain files and folders only
            if not all(member.isfile() or member.isdir() for member in archive):
                sys.exit("seal_transcripts: the package holds something other than files")
            args.out.mkdir(parents=True, exist_ok=True)
            archive.extractall(args.out, filter="data")
    print("seal_transcripts: opened")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(required=True)
    command = commands.add_parser("seal")
    command.set_defaults(action=seal)
    command.add_argument("--projects", type=Path, default=Path.home() / ".claude" / "projects")
    command.add_argument("--execution-file", required=True, type=Path)
    command.add_argument("--findings", required=True, type=Path)
    command.add_argument("--certificate", required=True, type=Path)
    command.add_argument("--rtk-gain", type=Path, help="may not exist")
    command.add_argument("--out", required=True, type=Path)
    command = commands.add_parser("open")
    command.set_defaults(action=open_package)
    command.add_argument("--package", required=True, type=Path)
    command.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.action(args)


if __name__ == "__main__":
    main()
