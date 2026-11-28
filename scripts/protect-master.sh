#!/usr/bin/env bash
# Protects master and development on GitHub: PRs only, CI checks required, no force pushes. Requires gh auth.
# The contexts are the job names in .github/workflows/ci.yml.
set -euo pipefail
repo="$(gh repo view --json nameWithOwner -q .nameWithOwner)"
for branch in master development; do
  gh api -X PUT "repos/${repo}/branches/${branch}/protection" --silent --input - <<JSON
{
  "required_status_checks": {
    "strict": false,
    "contexts": [
      "PR target",
      "Unicode, ruff, wiki",
      "Changed paths",
      "Tests (core only)",
      "Tests (all extras)",
      "Commit messages"
    ]
  },
  "enforce_admins": true,
  "required_pull_request_reviews": { "required_approving_review_count": 0 },
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
  echo "${branch} is now protected on ${repo}"
done
