# Software factory

Design agreed on 2026-11-28. Implemented so far: the repository access settings, the
protection of `master` and `development`, the comment lint, the draft pull request hook,
the review task, the implement task with the labels that start it, the documentation task
and the fix review task.

> **Moved.** The Tasks of the factory (workflows, scripts, prompts, skills and the transcript
> action) live in the private `emvalencaf/software-foundry`; this repository keeps the
> callers in `.github/workflows/`, which pin a tag of it, and its own Check. The design below
> is kept as it was written here, and the foundry's copy is the one that is maintained.

## Services

| Slot | Product |
| --- | --- |
| Ticket tracker | GitHub Issues |
| Ticket source | the maintainer |
| Git host | GitHub |
| Orchestrator | GitHub Actions |
| Runner | GitHub Actions hosted runner |
| Observability platform | Actions run pages; transcripts in the private `emvalencaf/assayer-runs` |

Agent runs use the maintainer's Claude subscription: a token from `claude setup-token`,
stored as the `CLAUDE_CODE_OAUTH_TOKEN` secret.

## Session transcripts

Runners are disposable, so every agent run saves its transcript to the private repository
`emvalencaf/assayer-runs`. The `assayer` repository stays public.

- Saved also when the agent fails or is cancelled. Every task uses
  `.github/actions/save-transcript` (`scripts/save_transcripts.py`). Review and
  documentation run it as a step after the agent, with `if: always()`.
- Implement and fix review, whose agent has a shell, save from a separate job
  ([ADR 0003](adr/0003-factory-agent-never-shares-a-job-with-the-maintainers-token.md)).
  The agent job packs the transcripts, subagent metadata, execution file and answer and
  the packing step's findings, and encrypts them with `.github/transcript-key.pem`
  (`scripts/seal_transcripts.py`) into the `agent-transcript` artifact, kept 14 days.
  The `Save the transcript` job, on a clean runner, decrypts it with the
  `ASSAYER_RUNS_TRANSCRIPT_KEY` secret and saves it. The artifact is named after the
  run attempt. If only the save fails, re-run that job while the artifact lasts:
  re-running the agent job too saves the new attempt's transcript, not the old one.
- Remaining risk: code on the agent runner can alter, forge or drop the transcript
  before it is encrypted.
- Their agent's shell commands go through `rtk-oss` (a `PreToolUse` hook running
  `rtk hook claude`), a pinned release checked by SHA-256, with telemetry disabled
  (#130). The job writes `rtk gain --format json` after the agent, and it travels in the
  sealed package. Only the numbers of its summary are saved, as
  `<task>/<date>-<run_id>-rtk-gain-<digest>.json`. They are RTK's own estimate over
  command output, not a billing figure, and the agent can alter them.
- Path: `<task>/<date>-<run_id>-<session_id>.jsonl`, with subagent transcripts under
  `<task>/<date>-<run_id>-<session_id>/subagents/`.
- Read from `~/.claude/projects/` on the runner. The action's `session_id` output is empty
  when a run fails, so the id comes from the file name.
- The job fails when the agent ran and its transcript cannot be saved.
- GitHub's SSH host keys are fetched over HTTPS before the push, so that ssh never
  trusts a host on first use.
- Written with a deploy key that can only write to `assayer-runs` and is given only to that
  step.
- `scripts/setup-transcript-key.sh` creates or replaces the key pair: it sets the secret
  and writes the certificate, to be committed. A replaced key opens no older artifact.
- `show_full_output` stays off and the `ACTIONS_STEP_DEBUG` secret stays unset: logs of a
  public repository are public.

## Secrets in a run

`scripts/secret_detector.py` finds credential formats (subscription token, GitHub token,
private key), whether or not the value is ours, and the exact values a step already holds,
also as they appear inside JSON. No step gets a secret in order to detect it.

- **Sealing step:** in implement and fix review, redacts the agent job's `GITHUB_TOKEN`
  by value before encrypting, since the job that saves holds another one.
- **Saving step:** examines the main transcript, the subagent transcripts and their
  metadata, and the agent's execution file and answer. It compares the deploy key and the
  job's `GITHUB_TOKEN` by value. The subscription token is found by its format only, since
  no step but the agent's receives it. It runs when the agent step failed or was cancelled.
- **Publishing:** the implement, fix review and documentation tasks also examine
  what they are about to publish, and publish nothing on a finding (see "Tasks"). The finding goes to the
  alert.
- **On a finding:** what is pushed holds `[REDACTED: <name or format>]` in place of the
  value. The same push adds `alerts/<date>-<run_id>-<task>-<hash>.md`, naming the task,
  the run, what was found and in which file, never the value.
- **Nothing public:** the job succeeds and says nothing about the finding, and a review
  comment whose answer holds a credential format is not posted. A failed push still fails
  the job. No public job or issue reports a leak, which would announce it.
- **Alert:** a push under `alerts/` starts a workflow in `assayer-runs` that opens an issue
  there, mentioning the maintainer, with how to revoke and replace the credentials. It
  uses that repository's `GITHUB_TOKEN` and revokes nothing by itself. The email depends
  on notifications for mentions being on in the maintainer's account.
- **Limits:** it does not detect the use of a stolen token outside GitHub, a value encoded
  or split to disguise it, or the subscription token without its prefix. A missing review
  comment shows an attentive observer that something was withheld. Whoever holds the
  deploy key could change the alert workflow. The alert arrives when the run ends.

The source of the alert workflow is `.github/assayer-runs/secret-alert.yml`. After
changing it, copy it again from the repository root, with a token that has the `workflow`
scope (`gh auth refresh -s workflow`):

```bash
target=repos/emvalencaf/assayer-runs/contents/.github/workflows/secret-alert.yml
# empty on the first copy, when the file is not there yet
sha=$(gh api "$target" --jq .sha 2>/dev/null) || sha=
# stops here if the source cannot be read, instead of copying an empty file
content=$(base64 -w0 .github/assayer-runs/secret-alert.yml) &&
  gh api -X PUT "$target" -f message="Update the secret alert workflow" \
    -f content="$content" ${sha:+-f sha="$sha"}
# no output means the copy is identical
gh api "$target" --jq .content | base64 -d | diff - .github/assayer-runs/secret-alert.yml
```

## Prompts

Each agent task's prompt is a file, `.github/prompts/<task>.md`, not text inside its
workflow. `scripts/load_prompt.py` reads it from the stable branch and passes it to the
action as a step output; the workflow adds the line that changes on each run. Model, tools
and permissions stay in the workflow. The prompt review also reads its skill,
`prompt-review`, from the stable branch (`.review/skill.md`), so a pull request that changes
the skill is not reviewed by its own new instructions.

- The stable branch is `development` until the factory is promoted to `master`, and
  `master` from then on: change `STABLE_REF` in the script, then this section and
  `CONTRIBUTING.md`, which name the branch.
- The pull request's copy is never used, so a prompt change takes effect once merged into
  the stable branch. A missing or empty file there fails the run before the agent starts.
- This keeps the prompt stable; it is not a protection. The workflow and the script still
  come from the pull request.

## Public repository rules

- Pull requests: collaborators only (`pull_request_creation_policy`), permanent.
- Issues and comments: collaborators only through an interaction limit, which expires
  after six months at most and must be renewed:
  `gh api -X PUT repos/emvalencaf/assayer/interaction-limits -f limit=collaborators_only -f expiry=six_months`
- No `pull_request_target`.
- Agent runs start only for the maintainer's actions on branches of this repository, and
  the reviews also for the factory's App (see "The factory's identity"). Fork PRs
  receive no secrets and get the deterministic checks only.
- Bots allowed to trigger a run are listed by name, never `*`.
- In a job that receives a secret, every third-party action is pinned to a commit SHA,
  and the agent gets only the tools its task needs.

## The factory's identity

The factory publishes as a GitHub App, `assayer-factory`, installed on `assayer` only, with
Contents and Pull requests read and write and no access to Workflows.

- **Credentials:** the repository variable `FACTORY_APP_CLIENT_ID` and the secret
  `FACTORY_APP_PRIVATE_KEY`. The key exists nowhere else.
- **Token:** each publishing job generates one with `actions/create-github-app-token`,
  narrowed to those two permissions on this repository. It expires within an hour and is
  revoked when the job ends. Only the key's token step reads the key.
- **Does:** pushes branches, opens and edits pull requests and moves them between draft
  and ready. Comments and labels use the job's `GITHUB_TOKEN`.
- **Commits:** authored as `assayer-factory[bot]`. The agent job looks up the bot's
  public id and never holds the key.
- **Trust rule** (code review, prompt review, closing on merge): the pull request is
  from a `feat/factory-spec-<number>` branch of this repository and its author is the
  maintainer or the App. Where a review checks who acts, each of `actor` and
  `triggering_actor` is the maintainer or the App, and the Claude action lists the App
  in `allowed_bots`.
- **Setting it up:** `scripts/setup-factory-app.sh`.

The Claude action does not trust a pull request written by a bot: it disables git hooks
and denies commands that run code from the checkout. The reviews keep that. The fix
review turns it off (`restrict_untrusted_prs: false`), or its agent could not run the
tests: the branch is the factory's own, only the maintainer starts the run, and the
implement task already gives the agent an open shell on it.

## Comment lint

| Layer | When | Finds | Result |
| --- | --- | --- | --- |
| `scripts/check_comments.py`; ruff `PGH003`, `PGH004` | pre-commit and CI | `noqa` or `type: ignore` without a rule code or a reason | blocks |
| Same script | pre-commit and CI | comments addressed to agents, long comment blocks | warns |
| Review task | PR | comments that work around an instruction, or record a decision that belongs in an ADR | review comment |

The criterion for "this comment should be an ADR" lives in `CODE_STANDARDS.md`.
## Handing a spec to the factory

Manual work is the default. The labels, and who applies each, are in
[docs/agents/triage-labels.md](agents/triage-labels.md#factory-labels).

- The factory acts only on an issue written by the maintainer and labelled
  `ready-for-agent` and `ai-sdlc:implement`. The `spec` label only classifies the
  issue: it is not required.
- An issue that has a parent is refused, so that a ticket of a spec gets no pull
  request of its own. So is an issue labelled `local-only`, before any agent runs.
- An issue labelled when the conditions are not met loses `ai-sdlc:implement` and
  gets a comment with the reason.
- The label goes on an issue with no parent: a spec, or any other. Tickets get no
  `ai-sdlc:*` label. Below, "spec" also means the issue the factory took.
- The workflow checks that the maintainer applied `ai-sdlc:implement`. Local
  agents use the maintainer's `gh` account, so the check cannot tell them apart:
  agents are instructed never to apply or remove `ai-sdlc:*` labels. This is an
  instruction, not a technical barrier.
- On start, the workflow replaces `ai-sdlc:implement` with
  `ai-sdlc:in-progress`. It removes `ai-sdlc:in-progress` when it ends, on
  success or failure; a failure also gets a comment. To run again, the
  maintainer applies `ai-sdlc:implement` again.

`ai-sdlc:fix-review` goes on a pull request of the factory instead, and
`ai-sdlc:in-progress` replaces it there during the run (see "Fix review").

Triage stays manual, because it is where the maintainer decides how something
will be built. Review and documentation start from pull request events, with no
label.

## Tasks

### Implement

- **Trigger:** the maintainer applies `ai-sdlc:implement` to a spec (see "Handing a spec
  to the factory").
- **Workflows:** `implement.yml` is the launcher, which only calls `implement-run.yml` at
  `@development`, so a change to the task does not touch `master`
  ([ADR 0002](adr/0002-factory-launcher-on-the-default-branch.md)). That one admits the
  spec, runs `implement-session.yml` and frees the spec at the end.
  `implement-close.yml` runs when the pull request is merged.
- **One run at a time and one waiting**, counting implement and fix review runs together.
  Admission refuses a third with a comment, since GitHub would cancel the waiting run
  instead.
- **Does:** a spec with sub-issues runs `factory-implement-spec`, one without,
  `factory-implement`; a comment says which. The prompt,
  `.github/prompts/implement.md`, holds the rules of an unattended run and the files the
  agent gets and leaves under `.factory/`. The agent reads only what the maintainer wrote,
  plus the factory's earlier handoffs. There is no review inside the session.
- **Branch:** `feat/factory-spec-<number>`, cut from `development`. A resumed run uses the
  same branch and pull request, and merges `development` into it first.
- **Tokens:** the agent job holds a read-only token. The App's token (see "The factory's
  identity") goes only to the steps that push, open the pull request and mark it draft
  or ready, in another job on a clean runner. Comments and labels use the job's
  `GITHUB_TOKEN`. The launcher passes every secret on (`secrets: inherit`), so that a
  new one does not change it. Why two jobs and an open shell: [ADR
  0003](adr/0003-factory-agent-never-shares-a-job-with-the-maintainers-token.md).
- **Agent limits:** a shell, writes, subagents and an open network (restricting it: #89).
  Sonnet, subagents included; 2 hours for the agent, 150 minutes for its job.
- **Subscription token:** the agent's commands get a scrubbed environment
  (`CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1`, with `bubblewrap`), `Read(//proc/**)` is denied,
  and `sudo` and Docker are removed before the agent starts. The job fails before the agent
  if `bubblewrap` does not work or `sudo` or Docker still do, so system dependencies are
  installed in an earlier step. Unproven: that the deny rule covers `Grep`, what the scrub
  does alone, and that process memory is protected
  ([ADR 0003](adr/0003-factory-agent-never-shares-a-job-with-the-maintainers-token.md)).
- **Before publishing:** the secret detector examines every commit to be pushed and every
  text, in the agent job and again in the publishing one, which alone decides whether the
  agent's text is posted. Nothing is published on a
  finding, and the comment does not say why. Nothing is published either when the run
  changed a protected path (`.github/`, `scripts/`, `docs/adr/` or `GLOSSARY.md`), and the
  comment says which; what the branch already held and what comes from `development` do not
  count, but undoing it does. A conflict in these paths is therefore the maintainer's to
  resolve on the branch, and a spec that needs an ADR or a glossary term gets it from the
  maintainer before being handed to the factory.
- **Writes:** the branch; a draft pull request into `development` (a ready one returns to
  draft before a push); a comment on the spec that mentions the maintainer with the
  outcome, the tickets left and why, and the handoff. A failed or timed-out run still
  publishes what reached the branch.
- **Ready:** only when the agent finished, no ticket is left and CI is green. Marking it
  ready with the App's token starts the review.
- **On merge:** the factory closes the delivered tickets, and the spec once no ticket is
  left. `Closes` does not, because `development` is not the default branch.
- **Transcripts:** saved under `implement/`, sealed from a restored checkout and saved by
  a separate job (see "Session transcripts").
- **Limits:** the agent has a shell on its runner, where neither the App's key or token
  nor a key of `assayer-runs` ever is. It could alter its own transcript, and could
  also write cache entries that other workflows restore, so neither CI nor any workflow that
  holds a credential or publishes uses a cache (`tests/scripts/test_implement_workflows.py`).
- **Triggers next:** CI and the review task.
- **Human re-enters:** the review findings (fixed by hand or by "Fix review") and merging.
  Tickets done by hand go on the same branch, and the maintainer closes them.

### Review

Two reviews, each with its own workflow, run and comment: the code review
(`.github/workflows/review.yml`) and the prompt review
(`.github/workflows/prompt-review.yml`). Informative: not required checks.

- **Trigger:** the maintainer or the App opens, reopens or marks ready a PR into
  `development` from a `feat/factory-spec-<number>` branch. Drafts are skipped, and a
  push alone starts nothing. On any other branch the job is skipped: that work is
  reviewed in the local session that wrote it.
- **Which review reads a file:** in CI, `scripts/prepare_review.py` says; the
  `prompt-review` skill states the same rules for a run by hand.
  - Prompt review: `.github/prompts/`, `docs/agents/`, the root `AGENTS.md` and
    `CLAUDE.md`, and the repository's own skills under `.agents/skills/`, except their
    `scripts/`.
  - Neither: third-party skills (listed in `skills-lock.json` at the base or the head of
    the PR), the `.claude/skills/` symlinks and `skills-lock.json`.
  - Code review: every other file.

  Each review gets the diff of its own files and the list of the other review's. With no
  file of its own, its run succeeds without calling the agent.
- **What starts a run:** the `paths` filter of each workflow. The code review needs code,
  configuration or `docs/adr/`; the prompt review, a file where prompts live. Other
  Markdown, `.wiki/` and `LICENSE` start none. A third-party skill's scripts still start
  the code review, and a hand edit of `skills-lock.json` alone starts nothing.
- **Does:** the code review runs `code-review`, including the comment criterion, against
  the PR base; the prompt review runs `prompt-review`. The spec is every issue of this
  repository cited in the PR or its commits and written by the owner or a collaborator;
  with none, only the first axis (Standards or Prompt) runs. Each review judges the
  requirements its own files implement; one that nothing implements is the code review's,
  or the prompt review's when the code review has nothing to review.
- **Writes:** one PR comment per run of each review, naming the reviewed commit. No inline
  comments.
- **Agent limits:** reads files; no shell, no writes, no network. Only the code review
  starts subagents. Plain steps prepare the diff and the spec, and post the answer. An
  answer that holds a credential format is not posted (see "Secrets in a run").
- **Model and time:** Sonnet, subagents included; 15 minutes for the agent, 20 for the job,
  so that there is time left to save the transcript.
- **Which version of the repository:** the PR's own, except `.claude/`, `CLAUDE.md` and
  `AGENTS.md`, which the action takes from the base branch; the agent reviews against the
  PR's copies of the last two, which the action keeps in `.claude-pr/`. The skill text in
  `.agents/` and the other standards come from the PR. The prompts and the `prompt-review`
  skill come from the stable branch (see "Prompts").
- **Triggers next:** nothing.
- **Human re-enters:** before merging.
- **No duplicate work:** one run of each review each time a PR becomes ready. For another
  one, the maintainer turns the PR back into a draft and marks it ready, which cancels a
  run still in progress. Each concurrency group is on the job, so that a skipped run
  cancels nothing.

### Fix review

- **Trigger:** the maintainer applies `ai-sdlc:fix-review` to a pull request. Without it
  nothing happens. To refuse a finding, or to ask for more, the maintainer comments on the
  pull request, in the conversation or on the diff, before applying the label.
- **Admission:** only the maintainer's application or re-run, on an open pull request from a
  `feat/factory-spec-<number>` branch of this repository, with at least one review comment or
  one comment of the maintainer. Otherwise the label is removed and a comment on the pull
  request says why. A fork's pull request starts nothing, since its run could not remove the
  label.
- **Workflows:** `fix-review.yml` admits the pull request, runs `fix-review-session.yml` and
  frees it at the end. A `pull_request` event runs the workflow of the pull request's merge
  commit, so there is no launcher on `master`
  ([ADR 0006](adr/0006-fix-review-runs-from-the-pull-request-without-a-launcher.md)). The scripts and the prompt come from
  `development`. GitHub starts no `pull_request` run while the pull request conflicts with
  its base: the maintainer resolves the conflict first.
- **Queue:** the one of the implement task, one run going and one waiting, so that the two
  never write to a branch at once. `ai-sdlc:in-progress` is on the pull request meanwhile and
  is removed however the run ends.
- **The agent reads:** the latest code review and the latest prompt review that
  `github-actions[bot]` posted; the maintainer's comments on the pull request, inline ones
  and review texts included; the spec with the maintainer's comments; and what the factory
  said on the spec before, handoffs included. No text of another author.
- **Does:** merges `development` first; fixes every finding, judgement calls included,
  except those the maintainer refused, and may leave one it finds wrong, with the reason;
  does what the maintainer asks beyond the review, the most recent instruction prevailing;
  checks findings against the current code when the branch moved since the review. The
  prompt is `.github/prompts/fix-review.md`.
- **Writes:** the branch. The pull request keeps its draft or ready state, its title, its
  body and so what its merge closes. No ticket is delivered or closed: a skipped ticket
  stays the work of `ai-sdlc:implement`.
- **Report:** one comment on the spec that mentions the maintainer, lists each finding and
  instruction as done, not done (with the reason) or left to the maintainer, and holds the
  handoff that later implement and fix runs receive. A successful run says nothing on the
  pull request.
- **Not published:** as in implement, nothing on a secret finding or on a change to a
  protected path. Nothing either when the branch received a push during the run,
  which a comment on the pull request announces, or when the pull request is no longer open.
  The work stays in the run's artifact, unless the checks refused it; the maintainer applies
  the label again. A failed or timed-out agent still publishes what it committed, and the
  report says that the run did not finish. A failed or timed-out CI is only stated there.
- **Agent limits and tokens:** those of the implement task. Transcripts under `fix-review/`.
- **Which version of the repository:** on a `pull_request` event the Claude action replaces
  `.claude/`, `AGENTS.md`, `CLAUDE.md` and other configuration with the base branch's copies.
  The agent's first step restores the branch's own, since findings can be about them and a
  commit would otherwise revert them. This is an instruction, not a technical barrier.
- **Running again:** apply the label, or re-run all jobs. A session starts only in the
  attempt that admitted it, so "Re-run failed jobs", which skips admission, starts none.
- **Triggers next:** CI. No review: the maintainer asks for one by turning the pull request
  into a draft and marking it ready.
- **Human re-enters:** reads the report, asks for another review or merges.

### Documentation

- **Release preparation:** a PR from `chore/release-X.Y.Z` into `development` whose changed
  files are all among `pyproject.toml`, `uv.lock`, `CHANGELOG.md`, `README.md` and
  `.wiki/` (`scripts/release_pr.py`). With any other file it is an ordinary PR: this task does
  not run.
- **Trigger:** the maintainer opens, reopens or marks ready a release preparation.
  Unlike the reviews, it does not accept the App. Drafts are skipped and a push alone
  starts nothing; to run again, the maintainer turns the PR into a draft and marks it
  ready. No label and no launcher on `master`. PRs into `master` start no agent.
- **Workflow:** `.github/workflows/document.yml`.
- **Does:** reads the changes from the latest release tag `vX.Y.Z`, ancestor or not, to the
  head of the PR (the job fails when there is no such tag); maintains `.wiki/` with the `okf` skill, within the scope that
  `.wiki/index.md` declares; updates `README.md` only where the release made it wrong or
  incomplete, keeping the sections of `CODE_STANDARDS.md`. The prompt is
  `.github/prompts/document.md`.
- **Writes:** one commit on the PR's branch, or nothing when there is nothing to
  document. It is authored by the App's bot and pushed with the App's token, so that CI
  starts. It never writes ADRs or `GLOSSARY.md`, and lists no candidates for them.
- **Agent limits:** reads files and writes under `.wiki/` and to `README.md`; no shell, no
  network. Sonnet; 15 minutes for the agent, 20 for its job.
- **Before publishing:** a plain step validates the wiki with `--strict`. Nothing is
  published when that fails, when the run changed any other file (what the Claude action
  itself restores from the base branch aside, none of which is committed) or when the
  secret detector finds something; a finding is not announced. The push is in another job,
  on a clean runner, which examines the commit again
  ([ADR 0003](adr/0003-factory-agent-never-shares-a-job-with-the-maintainers-token.md)).
- **Transcripts:** saved under `document/`, from a restored checkout.
- **Triggers next:** CI.
- **Human re-enters:** waits for the commit, reads it, and merges before releasing.
- **No duplicate work:** one run each time the PR becomes ready; a new one cancels the run
  in progress. Not a required check.

This task replaces the `.wiki/` update that `.githooks/pre-commit` used to make: the hook
only validates a staged bundle. The wiki may lag between releases. If the task fails, the
maintainer can update the wiki by hand with the `okf` skill.

There is no retrospective task: the retrospective is the maintainer's own step
([why](../.out-of-scope/automated-retro.md)).

A failed run is not retried automatically: the maintainer re-runs it.

## Skills

| Automation | Skills |
| --- | --- |
| Now | `code-review`, `prompt-review`, `okf`, `validate` |
| Started by a label the maintainer adds | `factory-implement-spec`, `factory-implement` (the fix review task has a prompt and no skill of its own) |
| Manual only | `retro`, `triage`, `grilling`, `grill-me`, `grill-with-docs`, `wayfinder`, `to-spec`, `teach`, `wait-what`, `handoff` |

## Build order

1. Done: `master` and `development` protected by `scripts/protect-master.sh` (PRs only, CI checks required, 0
   required approvals, since a solo maintainer cannot approve their own PR).
2. Done: comment lint.
3. Done: review task (code and prompt reviews).
4. Done: implement task.
5. Done: documentation task, and the pre-commit wiki update removed with it.
6. Done: fix review task (#92).

## Verified on a real run

The first review run (pull request #76) showed that:

- the transcript is at `~/.claude/projects/<project>/<session_id>.jsonl`, and each
  subagent adds a `.jsonl` and a `.meta.json` under `<session_id>/subagents/`;
- the default `GITHUB_TOKEN`, with `pull-requests: write` and no Claude GitHub App,
  posts the comment;
- the agent and its subagents ran on Sonnet, used only `Read`, `Grep`, `Glob` and
  `Agent`, and read the PR's copies in `.claude-pr/`.

The first implement runs (pull requests #102, of a spec without sub-issues, and #103,
resumed after a skipped ticket) showed that:

- an issue event on `master` runs the reusable workflow at `@development`, and the Claude
  action works under that event;
- marking the pull request ready with the fine-grained token starts the review;
- the transcripts are saved under `implement/`;
- the second run of #103 used the same branch and pull request;
- merging closed the delivered tickets and the spec.

The first documentation run (pull request #115, the preparation of 0.2.0) showed that:

- the agent can write under `.wiki/` with the path rules of `--allowedTools`;
- the action left no file the check refused;
- the push to the release branch started CI and no review;
- the transcript is saved under `document/`.

## To verify while building

- The App, on the next real spec: that it opens the pull request, CI runs, marking it ready
  starts the review, the review works on a bot-authored pull request (the copies in
  `.claude-pr/` included) and the merge closes the tickets.
- Saving from a separate job (#111), on the first implement run after it: that the agent
  job's artifact is opened and the transcript saved under `implement/`.
- Fix review, on its first run: that the `pull_request` label event runs the workflow with
  no launcher on `master`; that the job's `GITHUB_TOKEN` labels and comments on the pull
  request; that the push starts CI and no review; that the agent restores the checkout and
  commits none of the action's replacements.
- Documentation, on a release that makes the README wrong or incomplete: that the agent can
  write to `README.md` with the path rules of `--allowedTools`.
- Implement, on a resumed run with something to merge: that the branch receives
  `development` first, and whether a push that brings workflow changes merged from
  `development` is accepted without the workflows permission.
- Anthropic's consumer terms on automated use of a subscription were checked by the
  maintainer, who found this use allowed (#72).
