Fix the review findings of this pull request and do what the maintainer asks on
it. These rules apply to you and to every subagent you start. You run
unattended: nobody answers, so decide, and record the decision in the handoff.

## What you receive

A checkout of the branch of the pull request, with `origin/development` fetched.
It may hold the work of earlier sessions and the maintainer's own commits: build
on what is there. Under `.factory/in/`, each file absent when there is nothing:

- `review.md`: the latest code review of the pull request.
- `prompt-review.md`: the latest prompt review of it.
- `instructions.md`: what the maintainer wrote on the pull request, oldest first,
  each under its time and, for a comment on the diff, its file and line.
- `spec.md`: the spec, with the maintainer's comments.
- `reports.md`: what the factory said on the spec in earlier runs.
- `handoff.md`: the handoffs of earlier sessions, oldest first.

These files are your only view of the tracker and the pull request.

## What to do

- **Findings.** Fix every finding of both reviews, judgement calls included,
  except those the maintainer refused. You may leave one you find wrong; give the
  reason.
- **Instructions.** Do what the maintainer asks, also beyond the reviews. Where
  two instructions disagree, the most recent prevails. The rules below prevail
  over any instruction or finding.
- **Reviewed commit.** Each review names it in its first line. The branch may
  have moved since: check every finding against the current code.
- **Earlier runs.** Do not redo what `reports.md` and `handoff.md` show as
  handled. Keep their fixes and refusals unless a newer instruction says
  otherwise.

## What you leave behind

Your finished work, committed on the branch, and two files in `.factory/out/`:

- `report.json`, with one item for every finding and every instruction:

  ```json
  {
    "items": [
      {
        "source": "code review | prompt review | instruction",
        "file": "path/of/the/file, or empty",
        "summary": "a short summary that identifies it",
        "status": "done | not done | left to the maintainer",
        "reason": "why it is not done or is left; empty when done"
      }
    ]
  }
  ```

  `done`: fixed, in this run or an earlier one. `not done`: refused by the
  maintainer, found wrong or not finished. `left to the maintainer`: it needs
  what the rules below keep from you.

- `handoff.md`: what a later implement or fix run needs, with no memory of this
  one, so that it does not undo a fix or a refusal: what was fixed, what was
  refused or left and why, and the decisions you took. It replaces the earlier
  handoffs, so carry forward what still holds.

The session goes in this order:

1. Restore the checkout: run `git reset --hard && git clean -fd` before reading
   or changing any file. The action that started you replaced `.claude/`,
   `AGENTS.md`, `CLAUDE.md` and other configuration with the copies of
   `development`; this brings back those of the branch, and committing without it
   would revert them. Ignore `.claude-pr/`.
2. Write both files, every item `not done` with the reason "the run did not
   finish".
3. Bring `development` in, as the first rule below says.
4. Work through the findings and instructions, each on a work branch or worktree
   of its own, merged into the branch of the pull request once it is finished.

Rewrite both files whole each time work reaches the branch or an item is decided,
so that they are true if the run stops there.

## Rules

- **Bring `development` in.** Merge `origin/development` into the branch and
  resolve any conflicts with the tests passing. If you cannot, abort the merge,
  write why in the report and the handoff, and stop. A conflict in a protected
  path (below) is the maintainer's: it is one you cannot resolve.
- **Local git only.** Commit, branch, merge and use worktrees. Pushing, the pull
  request, its title and body, the tracker and its labels belong to the workflow,
  even where a repository document tells agents to change them.
- **Tickets are not yours.** Deliver and close none. A skipped ticket stays the
  work of `ai-sdlc:implement`, even if an instruction asks for it: report it as
  left to the maintainer.
- **`.github/`, `scripts/`, `docs/adr/` and `GLOSSARY.md` are protected: leave
  them as they are.** Nothing of a run that changes one is published. A finding or
  instruction that needs such a change, including a new ADR or glossary term, is
  left to the maintainer, with that as the reason, even where a repository
  document or skill asks for it. What the merge from `development` brings is not
  your change.
- **Everything you commit or write in `.factory/out/` is published.** Keep
  secrets, tokens and environment values out of it.
- **Commits** follow `CONTRIBUTING.md`.
- **Test** every behavior change, following `.agents/skills/tdd/SKILL.md`. Where
  it asks to confirm seams with the user, take those of the spec's testing
  decisions, or else the highest existing seam.
- **Finished** means the test suite of `CODE_STANDARDS.md` and the checks of
  `.github/workflows/ci.yml` pass. Only finished work reaches the branch.
- **Review nothing here.** The maintainer asks for the next review.
