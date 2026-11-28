# Software factory

Design agreed on 2026-11-28. Implemented so far: the repository access settings, the
protection of `master` and `development`, the comment lint, the draft pull request hook
and the review task.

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

- Saved by a step after the agent, with `if: always()`, so failed runs are kept. Every
  task uses `.github/actions/save-transcript` (`scripts/save_transcripts.py`).
- Path: `<task>/<date>-<run_id>-<session_id>.jsonl`, with subagent transcripts under
  `<task>/<date>-<run_id>-<session_id>/subagents/`.
- Read from `~/.claude/projects/` on the runner. The action's `session_id` output is empty
  when a run fails, so the id comes from the file name.
- The job fails when the agent ran and its transcript cannot be saved.
- GitHub's SSH host keys are fetched over HTTPS before the push, so that ssh never
  trusts a host on first use.
- Written with a deploy key that can only write to `assayer-runs` and is given only to that
  step. The retro task reads with a read-only credential.
- `show_full_output` stays off and the `ACTIONS_STEP_DEBUG` secret stays unset: logs of a
  public repository are public.

## Prompts

Each agent task's prompt is a file, `.github/prompts/<task>.md`, not text inside its
workflow. `scripts/load_prompt.py` reads it from the stable branch and passes it to the
action as a step output; the workflow adds the line that changes on each run. Model, tools
and permissions stay in the workflow.

- The stable branch is `development` until the factory is promoted to `master`, and
  `master` from then on: change `STABLE_REF` in the script, then this section and
  `CONTRIBUTING.md`, which name the branch.
- The pull request's copy is never used, so a prompt change takes effect once merged into
  the stable branch. A missing or empty file there fails the run before the agent starts.
- This keeps the prompt stable; it is not a protection. The workflow and the script still
  come from the pull request.
- A pull request that changes only a prompt gets no review until the prompt review (#80) exists.

## Public repository rules

- Pull requests: collaborators only (`pull_request_creation_policy`), permanent.
- Issues and comments: collaborators only through an interaction limit, which expires
  after six months at most and must be renewed:
  `gh api -X PUT repos/emvalencaf/assayer/interaction-limits -f limit=collaborators_only -f expiry=six_months`
- No `pull_request_target`.
- Agent runs start only for the maintainer's actions on branches of this repository.
  Fork PRs receive no secrets and get the deterministic checks only.
- Bots allowed to trigger a run are listed by name, never `*`.
- In a job that receives a secret, every third-party action is pinned to a commit SHA,
  and the agent gets only the tools its task needs.

## Comment lint

| Layer | When | Finds | Result |
| --- | --- | --- | --- |
| `scripts/check_comments.py`; ruff `PGH003`, `PGH004` | pre-commit and CI | `noqa` or `type: ignore` without a rule code or a reason | blocks |
| Same script | pre-commit and CI | comments addressed to agents, long comment blocks | warns |
| Review task | PR | comments that work around an instruction, or record a decision that belongs in an ADR | review comment |
| Retro task | after a release | recurring patterns, to turn into a new rule | issue |

The criterion for "this comment should be an ADR" lives in `CODE_STANDARDS.md`.
The vendored `retro` skill is not edited.

## Tasks

### Review

`.github/workflows/review.yml`. Informative: not a required check.

- **Trigger:** the maintainer opens, reopens or marks ready a PR into `development`;
  later, also the documentation task's PR. Drafts are skipped, and a push alone starts
  nothing.
- **Files:** the PR must change code, configuration or `docs/adr/`. Markdown elsewhere
  (skills included), `.wiki/` and `LICENSE` alone start no review. The filter applies to
  the whole PR, and a review reads the whole diff.
- **Does:** runs `code-review`, including the comment criterion, against the PR base.
  The spec is every issue of this repository cited in the PR or its commits and written
  by the owner or a collaborator; with none, only the Standards axis runs.
- **Writes:** one PR comment per run, naming the reviewed commit. No inline comments.
- **Agent limits:** reads files and starts subagents; no shell, no writes, no network.
  Plain steps prepare the diff and the spec, and post the answer. An answer that looks
  like it holds a credential is not posted.
- **Model and time:** Sonnet, subagents included; 15 minutes for the agent, 20 for the job,
  so that there is time left to save the transcript.
- **Which version of the repository:** the PR's own, except `.claude/`, `CLAUDE.md` and
  `AGENTS.md`, which the action takes from the base branch; the agent reviews against the
  PR's copies of the last two, which the action keeps in `.claude-pr/`. The skill text in
  `.agents/` and the other standards come from the PR. The prompt comes from the stable
  branch (see "Prompts").
- **Triggers next:** nothing.
- **Human re-enters:** before merging.
- **No duplicate work:** one review each time a PR becomes ready. For another one, the
  maintainer turns the PR back into a draft and marks it ready, which cancels a run still
  in progress. The concurrency group is on the job, so that a skipped run cancels nothing.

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
2. Done: comment lint.
3. Done: review task.
4. Documentation task; remove the pre-commit wiki update only after its first good run.
5. Retro task.

## Verified on a real run

The first review run (pull request #76) showed that:

- the transcript is at `~/.claude/projects/<project>/<session_id>.jsonl`, and each
  subagent adds a `.jsonl` and a `.meta.json` under `<session_id>/subagents/`;
- the default `GITHUB_TOKEN`, with `pull-requests: write` and no Claude GitHub App,
  posts the comment;
- the agent and its subagents ran on Sonnet, used only `Read`, `Grep`, `Glob` and
  `Agent`, and read the PR's copies in `.claude-pr/`.

## To verify while building

- A PR opened with the default `GITHUB_TOKEN` does not start CI; the documentation task
  needs an identity whose PRs do.
- Whether skills marked `disable-model-invocation` (`retro`) run from the action's prompt.
- Anthropic's consumer terms on automated use of a subscription were checked by the
  maintainer, who found this use allowed (#72).
