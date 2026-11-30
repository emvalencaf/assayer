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
trusted publishing (no token is stored). A merge into `master` whose version has no `vX.Y.Z` tag
starts a release; not every merge is one. Set up PyPI and the `pypi` environment, with its
required reviewer, once with `scripts/setup-pypi-publishing.sh`: without that reviewer nothing
waits for an approval.

1. On a branch named `chore/release-X.Y.Z` (no `v`), set `version` in `pyproject.toml`, update
   `uv.lock` and move `Unreleased` in [CHANGELOG.md](CHANGELOG.md) under the new version.
2. Open a PR from it into `development`. This release preparation may change only
   `pyproject.toml`, `uv.lock`, `CHANGELOG.md`, `README.md` and `.wiki/`: it gets CI and the
   documentation task. With any other file it is an ordinary PR, with no documentation. Neither
   gets the code review or the prompt review, which run only on the software factory's PRs.
3. Mark it ready and wait for the documentation commit, which updates `.wiki/` and `README.md`
   (a run with nothing to document commits nothing). Read it and merge. Until the PR of the
   next step is merged, merge nothing else into `development`; this is a convention that
   nothing enforces.
4. Open a PR from `development` into `master`. The `Release check` job reports a version with
   no `## [X.Y.Z]` section in the CHANGELOG. Merge it.
5. Wait for the `Publish` run: the tests pass, the built wheel installs and imports, and the
   commit, the CHANGELOG section and the version are checked. Then approve the `pypi`
   deployment. After PyPI accepts the upload, the run creates the tag `vX.Y.Z` and a GitHub
   Release with that CHANGELOG section, the wheel and the sdist. A pre-release version (such as
   `0.2.0rc1`) is marked as one. Do not create the tag yourself.

A PyPI release cannot be overwritten, only yanked, so the approval is the point of no return.

- **Rejected or never approved:** no tag is created, so the next merge into `master` offers the
  same version again, built from the newer commit. A newer run cancels one still waiting, and
  re-running the replaced one uploads nothing. A merge does not cancel the run of a tag pushed
  by hand for its own version.
- **The tag or the Release failed after the upload:** re-run the failed jobs of that run. It
  creates only what is missing and uploads nothing. A later merge fails rather than tag a commit
  that may not be the one uploaded.
- **Re-running keeps failing:** GitHub refuses to let the workflow token tag a commit whose
  `.github/workflows/` differ from those on `master`, which happens when a merge that changes a
  workflow lands before the tag is created. Push the tag yourself
  (`git tag vX.Y.Z <released sha> && git push origin vX.Y.Z`): the run this starts creates the
  Release. If it does not, re-run the failed jobs of the first run. The failed run's summary
  gives the exact commands.
- **A tag pushed by hand** (`git tag vX.Y.Z && git push origin vX.Y.Z` on a commit of `master`)
  still releases, with the same checks and approval, and must match the version. If that release
  is rejected, delete the tag: a merge whose version is tagged publishes nothing.
- **A version lower than the latest tag** is refused: fixes for older lines are not released.
- **Unreleased changes:** when the `assayer` package, the dependencies or the extras differ from
  the latest tag and the version is still that tag's, the PR into `master` gets a warning and a
  comment, and the run after the merge repeats it in its summary. It never blocks.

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
  because a ready pull request tells the maintainer that it can be merged. A Claude Code hook
  (`scripts/require_draft_pr.py`, registered in `.claude/settings.json`) denies a
  non-draft `gh pr create`; it does not cover `gh api`, the web UI or a command nested in
  `bash -c` or `eval`, and does nothing in CI.
- The software factory is the exception: it marks its pull request ready once no ticket is
  left and CI is green, so that the review starts. Fix the findings before merging it.
- Only the software factory's PRs (`feat/factory-spec-<number>` into `development`) get
  automated review comments, when opened ready, marked ready or reopened: a code review for code, configuration and
  `docs/adr/` (`.github/workflows/review.yml`), and a prompt review for agent
  instructions and the repository's own skills (`.github/workflows/prompt-review.yml`).
  Every other PR is reviewed in the local session that wrote it: run `code-review`, and
  `prompt-review` for prompt changes, before marking it ready.
  A push alone starts none: turn the PR into a draft and mark it ready to ask again. The
  reviews are informative, not required checks. Their prompts, and the `prompt-review`
  skill, are those merged into `development`, so a PR that changes one is not reviewed
  with its own version. Cite the issue the PR implements: it is the spec the reviews use.
  Which files each one reads, agent limits and transcripts are described in
  [docs/software-factory.md](docs/software-factory.md).
- The maintainer may have the factory fix those findings: comment on the pull request to
  refuse one or to ask for more, then apply `ai-sdlc:fix-review`. Do not push to the branch
  while that run holds `ai-sdlc:in-progress`, or it publishes nothing
  ([how it works](docs/software-factory.md#fix-review)).
- Title follows the commit title format; description explains why and what.
- Follow [CODE_STANDARDS.md](CODE_STANDARDS.md).
- Add an entry to [CHANGELOG.md](CHANGELOG.md) under `Unreleased`.
