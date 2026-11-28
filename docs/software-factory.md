# Software factory

Design agreed on 2026-11-28. Implemented so far: the repository access settings and the
protection of `master` and `development`.

## Services

| Slot | Product |
| --- | --- |
| Ticket tracker | GitHub Issues |
| Ticket source | the maintainer; the retro task |
| Git host | GitHub |
| Orchestrator | GitHub Actions |
| Runner | GitHub Actions hosted runner |
| Observability platform | Actions run pages; transcripts in the private `emvalencaf/assayer-runs` |

Agent runs use the maintainer's Claude subscription: a token from `claude setup-token`,
stored as the `CLAUDE_CODE_OAUTH_TOKEN` secret.

## Session transcripts

Runners are disposable, so every agent run saves its transcript to the private repository
`emvalencaf/assayer-runs`. The `assayer` repository stays public.

- Saved by a step after the agent, with `if: always()`, so failed runs are kept.
- Path: `<task>/<date>-<run_id>-<session_id>.jsonl`.
- Written with a deploy key that can only write to `assayer-runs` and is given only to that
  step. The retro task reads with a read-only credential.
- `show_full_output` stays off and the `ACTIONS_STEP_DEBUG` secret stays unset: logs of a
  public repository are public.

## Public repository rules

- Pull requests: collaborators only (`pull_request_creation_policy`), permanent.
- Issues and comments: collaborators only through an interaction limit, which expires
  after six months at most and must be renewed:
  `gh api -X PUT repos/emvalencaf/assayer/interaction-limits -f limit=collaborators_only -f expiry=six_months`
- No `pull_request_target`.
- Agent runs start only for the maintainer's actions on branches of this repository.
  Fork PRs receive no secrets and get the deterministic checks only.
- Bots allowed to trigger a run are listed by name, never `*`.

## Comment lint

| Layer | When | Finds | Result |
| --- | --- | --- | --- |
| Script (like `scripts/check_unicode.py`) | pre-commit and CI | `noqa` or `type: ignore` without a rule code or a reason | blocks |
| Same script | pre-commit and CI | comments addressed to agents, long comment blocks | warns |
| Review task | PR | comments that work around an instruction, or record a decision that belongs in an ADR | review comment |
| Retro task | after a release | recurring patterns, to turn into a new rule | issue |

The criterion for "this comment should be an ADR" lives in `CODE_STANDARDS.md`.
The vendored `retro` skill is not edited.

## Tasks

### Review

- **Trigger:** the maintainer opens or updates a PR into `development`; also the
  documentation task's PR.
- **Does:** runs `code-review`, including the comment criterion. Reads the diff and the
  ticket; writes PR comments.
- **Triggers next:** nothing.
- **Human re-enters:** before merging.
- **No duplicate work:** a new push cancels the run in progress for the same PR.

### Documentation

- **Trigger:** a PR from `development` is merged into `master`.
- **Does:** runs `okf` (maintain) and `validate` over the release diff (the merge commit
  against its first parent); records missing ADRs and glossary terms. Opens a PR into
  `development`.
- **Triggers next:** CI and the review task; then the retro task.
- **Human re-enters:** reviewing the PR.
- **No duplicate work:** one branch per merge commit SHA; runs are serialised.

This task replaces the `.wiki/` update in `.githooks/pre-commit`. The hook keeps
validating a staged bundle. The wiki may lag between releases.

### Retro

- **Trigger:** the documentation task finishes.
- **Does:** runs `retro` over the release's PRs, review comments, run logs and transcripts.
- **Writes:** one issue.
- **Triggers next:** nothing.
- **Human re-enters:** choosing what to apply.
- **No duplicate work:** comments on the open retro issue instead of filing another.

A failed run is not retried automatically: the maintainer re-runs it.

## Skills

| Automation | Skills |
| --- | --- |
| Now | `code-review`, `okf`, `validate`, `retro` |
| Later, started by a label the maintainer adds | `triage`, `implement` |
| Manual only | `grilling`, `grill-me`, `grill-with-docs`, `wayfinder`, `to-spec`, `teach`, `wait-what`, `handoff` |

## Build order

1. Done: `master` and `development` protected by `scripts/protect-master.sh` (PRs only, CI checks required, 0
   required approvals, since a solo maintainer cannot approve their own PR).
2. Comment lint. One existing violation: `assayer/runner/compare.py:79`
   (`type: ignore[misc]` with no reason).
3. Review task.
4. Documentation task; remove the pre-commit wiki update only after its first good run.
5. Retro task.

## To verify while building

- Where the runner writes the full transcript, and whether `execution_file` is enough.
- The runner sees only committed skills.
- A PR opened with the default `GITHUB_TOKEN` does not start CI; the documentation task
  needs an identity whose PRs do.
- Whether skills marked `disable-model-invocation` (`retro`) run from the action's prompt.
- Anthropic's consumer terms on automated use of a subscription (not checked).
