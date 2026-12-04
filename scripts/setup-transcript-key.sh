#!/usr/bin/env bash
# Create or replace the key pair that seals agent transcripts (docs/software-factory.md).
# The private half goes to the ASSAYER_RUNS_TRANSCRIPT_KEY secret and stays nowhere else;
# the certificate is written to .github/transcript-key.pem, to be committed.
set -euo pipefail

cd "$(dirname "$0")/.."
repo=emvalencaf/assayer

scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
umask 077

openssl req -x509 -newkey rsa:4096 -nodes -days 36500 -subj "/CN=assayer-runs transcripts" \
  -keyout "$scratch/key.pem" -out "$scratch/public.pem"
gh secret set ASSAYER_RUNS_TRANSCRIPT_KEY -R "$repo" < "$scratch/key.pem"
cp "$scratch/public.pem" .github/transcript-key.pem
chmod 644 .github/transcript-key.pem
echo "Secret set. Commit .github/transcript-key.pem."
