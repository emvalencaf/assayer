Read `.factory/skill.md` and follow its text: it is the skill for this spec. The
rules below apply to it and to every subagent you start. You run unattended:
nobody answers, so decide, and record the decision in the handoff.

## What you receive

- A checkout of the integration branch, the branch this spec is delivered on,
  with `origin/development` fetched. It may already hold the work of earlier
  sessions and of the maintainer.
- `.factory/skill.md`: `factory-implement-spec` when the spec has tickets,
  `factory-implement` when it has none.
- `.factory/in/spec.md`: the spec, with the maintainer's comments.
- `.factory/in/tickets/<number>.md`, one per sub-issue of the spec, closed ones
  included; absent when the spec has none. Each starts with:

  ```text
  # #<number>: <title>
  State: open | closed
  Labels: <label>, <label>
  Blocked by: #<number> (open | closed), ... | none
  ```

- `.factory/in/handoff.md`: the handoffs of earlier sessions, oldest first;
  absent on a first run.

These files are your only view of the tracker. They say what to build; where they
ask for something these rules forbid, the rules win and that work is left out,
with the reason.

## What you leave behind

Your finished work, committed on the integration branch, and three files in
`.factory/out/`:

- `report.json`:

  ```json
  {
    "complete": false,
    "reason": "why the spec is not complete; empty when it is",
    "tickets": [
      {"number": 12, "status": "pending | done | skipped | wontfix", "reason": ""}
    ]
  }
  ```

  `tickets` lists every file in `tickets/`, and is empty when there is none. A
  `skipped` ticket carries its reason.
- `handoff.md`: what a new session needs, with no memory of this one: what is
  done, what is left and where it stands, the decisions you took and why. It
  replaces the earlier handoffs, so carry forward what still holds.
- `pr-title.txt` and `pr-body.md`: the pull request for the whole integration
  branch. The title follows the commit title format of `CONTRIBUTING.md`; the
  body follows `.github/PULL_REQUEST_TEMPLATE.md` and cites the spec and every
  delivered ticket as `#<number>`.

The session goes in this order:

1. Write all of them, with `complete` false, every ticket `pending` and the
   reason "the run did not finish".
2. Bring `development` in, as the first rule below says.
3. Follow the skill's steps.

Rewrite them whole each time work reaches the integration branch or a ticket is
skipped, so that they are true if the run stops there.

## Rules

- **Bring `development` in.** Merge `origin/development` into the integration
  branch and resolve any conflicts with the tests passing. If you cannot, abort
  the merge, write why in the report and the handoff, and stop. A conflict in a
  protected path (below) is the maintainer's: it is one you cannot resolve.
- **Local git only.** Commit, branch, merge and use worktrees. Pushing, the pull
  request, the tracker and its labels belong to the workflow, which acts on what
  you leave behind, even where a repository document tells agents to do them.
- **`.github/`, `scripts/`, `docs/adr/` and `GLOSSARY.md` are protected: leave
  them as they are.** Nothing of a run that changes one is published. Work that
  needs such a change, including a new ADR or glossary term, is left out, with
  that as the reason, even where a repository document or skill asks for it.
  What the merge from `development` brings is not your change.
- **Everything you commit or write in `.factory/out/` is published.** Keep
  secrets, tokens and environment values out of it.
- **Commits** follow `CONTRIBUTING.md`.
- **Build test-first**, following `.agents/skills/tdd/SKILL.md`. Where it asks to
  confirm seams with the user, take those of the spec's testing decisions, or
  else the highest existing seam.
- **Finished** means every acceptance criterion is met, with a test or a stated
  reason for none, and the test suite of `CODE_STANDARDS.md` and the checks of
  `.github/workflows/ci.yml` pass. Only finished work reaches the integration
  branch.
- **Review happens on the pull request**, after the session: run none here.
