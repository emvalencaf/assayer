# Contributing

The project does not take outside contributions: only repository collaborators can open
issues, comment or open pull requests. This guide is for collaborators and their agents.

> Pull requests are restricted permanently. The restriction on issues and comments is an
> interaction limit that expires (currently on 2027-05-28). Renew it with
> `gh api -X PUT repos/emvalencaf/assayer/interaction-limits -f limit=collaborators_only -f expiry=six_months`.

> First time here? Run `scripts/setup.sh` to enable the git hooks: `pre-commit`
> (Unicode check, ruff lint/format, comment lint, and strict validation of a staged
> `.wiki/`) and `commit-msg` (enforces the format below). A commit does not update
> `.wiki/`: the documentation task does it when a release is prepared.

## Branch strategy

```
master  ◄── PR ── development ◄── PR ── <tag>/<short-description>
(protected)        (protected)           (work branches)
```

- **`master`** is protected. No direct pushes, no direct work. It only receives
  PRs from `development`.
- **`development`** is the integration branch. It only receives PRs from work
  branches and is the base for all new work. No direct pushes.
- Both branches are protected, administrators included: a PR merges only once every CI
  check passes. `scripts/protect-master.sh` applies the protection to both; renaming a CI
  job means updating it there.
- **Work branches** are always cut from an up-to-date `development`, and merged
  back into it by PR when finished.

Workflow:

1. `git switch development && git pull`
2. `git switch -c <tag>/<short-description>` (e.g. `feat/query-skill`)
3. Commit following the convention below.
4. Open a PR **into `development`**. Work branches are kept after merge.
5. To release, follow [Releasing](#releasing).

Branch names use the same `tag` list as commits, lowercase, words separated by
`-`. The software factory delivers a spec on `feat/factory-spec-<number>`.

## Releasing

Releases are published to PyPI as `llm-assayer-eval` by `.github/workflows/publish.yml`, through
trusted publishing (no token is stored). Set that up once with `scripts/setup-pypi-publishing.sh`.

1. On a branch named `chore/release-X.Y.Z` (no `v`), set `version` in `pyproject.toml`, update
   `uv.lock` and move `Unreleased` in [CHANGELOG.md](CHANGELOG.md) under the new version.
2. Open a PR from it into `development`. This release preparation may change only
   `pyproject.toml`, `uv.lock`, `CHANGELOG.md`, `README.md` and `.wiki/`: it gets CI and the
   documentation task, and neither the code review nor the prompt review. With any other file
   it is an ordinary PR, reviewed as usual, with no documentation.
3. Mark it ready and wait for the documentation commit, which updates `.wiki/` and `README.md`
   (a run with nothing to document commits nothing). Read it and merge. Until the PR of the
   next step is merged, merge nothing else into `development`; this is a convention that
   nothing enforces.
4. Open a PR from `development` into `master` and merge it.
5. `git switch master && git pull`, then `git tag vX.Y.Z && git push origin vX.Y.Z`.
   The workflow refuses a tag that differs from the `pyproject.toml` version.

A PyPI release cannot be overwritten, only yanked, so the tag is the point of no return.

## Commit convention

Commits are **always written in English**.

### Title

```
tag(subject/subsubject): short summary
```

- `tag` — one of:

  | Tag | Use for |
  |---|---|
  | `feat` | new capability or skill |
  | `fix` | bug fix |
  | `docs` | documentation only |
  | `refactor` | restructuring without behavior change |
  | `style` | formatting, wording, no behavior change |
  | `test` | adding or changing tests |
  | `chore` | tooling, lockfiles, housekeeping |
  | `build` / `ci` | build system / CI configuration |
  | `perf` | performance |
  | `revert` | reverting an earlier commit |

- `subject/subsubject` — the area touched, from broad to narrow, e.g.
  `skills/query`, `docs/contributing`. `subsubject` is optional:
  `feat(skills): ...` is valid.
- `summary` — imperative mood, lowercase, no trailing period. There is no
  length limit, but keep the title readable.

### Body

Separated from the title by a blank line. Brief, in English:

- **Why** the change was made.
- **What** changed, in a few lines.

### Trailers

Every commit ends with, in this order (`Session-Id` is optional):

```
Session-Id: <session uuid>
Co-Authored-By: <model name> <noreply@anthropic.com>
```

- `Session-Id` (optional) is the id of the Claude Code session that produced the
  change. It is the UUID in the session's scratchpad path and transcript
  filename. Omit the line when the commit was not made in a Claude Code session.
- `Co-Authored-By` (required) names the model that co-authored the commit, exactly as given
  in the session's attribution instructions. The software factory's documentation task
  is given only a model alias and no attribution, so its commits name the family:
  `Claude Sonnet`.

### Example

```
feat(skills/query): add metadata filters

Agents needed to narrow OKF searches by trust and lifecycle, not only by text.
Adds --type, --tag, --status, --stale and related flags, applied before the
text search.

Session-Id: 85ecceb1-1a51-4217-abfb-ed57d385b0b5
Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
```

## Pull requests

- Target `development` (or `master` only when releasing from `development`).
- Agents open pull requests as draft (`gh pr create --draft`) and run `gh pr ready` once
  the work is complete (for a spec: all tickets merged and the review findings fixed),
  because marking it ready is what starts the automated review. A Claude Code hook
  (`scripts/require_draft_pr.py`, registered in `.claude/settings.json`) denies a
  non-draft `gh pr create`; it does not cover `gh api`, the web UI or a command nested in
  `bash -c` or `eval`, and does nothing in CI.
- The software factory is the exception: it marks its pull request ready once no ticket is
  left and CI is green, so that the review starts. Fix the findings before merging it.
- A PR from the maintainer into `development` gets automated review comments when it is
  opened ready, marked ready or reopened: a code review for code, configuration and
  `docs/adr/` (`.github/workflows/review.yml`), and a prompt review for agent
  instructions and the repository's own skills (`.github/workflows/prompt-review.yml`).
  A release preparation gets neither (see [Releasing](#releasing)).
  A push alone starts none: turn the PR into a draft and mark it ready to ask again. The
  reviews are informative, not required checks. Their prompts, and the `prompt-review`
  skill, are those merged into `development`, so a PR that changes one is not reviewed
  with its own version. Cite the issue the PR implements: it is the spec the reviews use.
  Which files each one reads, agent limits and transcripts are described in
  [docs/software-factory.md](docs/software-factory.md).
- Title follows the commit title format; description explains why and what.
- Follow [CODE_STANDARDS.md](CODE_STANDARDS.md).
- Add an entry to [CHANGELOG.md](CHANGELOG.md) under `Unreleased`.
