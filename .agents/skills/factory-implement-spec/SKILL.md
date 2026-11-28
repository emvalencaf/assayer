---
name: factory-implement-spec
description: Implement a spec that has tickets in an unattended software factory run, with one implementer subagent per ticket.
disable-model-invocation: true
user-invocable: false
allowed-tools: Read, Write, Edit, Grep, Glob, Bash, Agent
---

# Factory: implement a spec with tickets

Deliver every ticket that can be built onto the integration branch. The task
prompt, `.github/prompts/implement.md`, defines the input and output files and
the rules of the run.

The tickets are a **task graph** with blocking edges, not a list of steps. Its
**frontier** is the tickets ready to be built now.

## Which tickets

| Ticket | Status | Effect on the tickets it blocks |
| --- | --- | --- |
| labelled `wontfix` | `wontfix` | unblocks them |
| closed, or the handoff says it is done and its commits are on the branch | `done` | unblocks them |
| open without the `ready-for-agent` label | `skipped` | skipped too |
| blocked by an open issue that is not a ticket of this spec | `skipped` | skipped too |
| needs work that the rules of the run leave out | `skipped` | skipped too |
| any other | `pending` until built | blocked until it is `done` |

The first row that matches a ticket applies.

## Steps

1. Read the spec, the tickets and the handoff. Done when every ticket has a
   status from the table, written in the report.

2. Optionally, have an **exploration subagent** collect what several tickets need
   to know (code, external documentation) into notes saved outside the checkout.

3. Give each ticket of the frontier to a fresh **implementer subagent**, in its
   own worktree outside the checkout, on its own branch. Run independent tickets
   concurrently, and wait for them. Pass pointers (absolute paths of the spec,
   the ticket, the notes and the task prompt; previous commits) rather than
   their content: a worktree has no `.factory/`. Each implementer:
   - confirms its worktree is based on the integration branch, and resets onto it
     if not;
   - builds the ticket;
   - merges the integration branch tip into its branch before reporting whether
     the ticket is finished.

4. Merge each finished ticket into the integration branch with a **merger
   subagent**, one merge at a time. It resolves the conflicts and checks the
   merged branch against the prompt's definition of finished; if that fails, it
   resets the branch to the commit before the merge. A merged ticket is `done`.
   One that is unfinished or was reset is `skipped` with the reason, and so are
   the tickets it blocks. Rewrite the files in `.factory/out/` after each ticket,
   before the next merge.

5. Repeat from step 3 while the frontier has tickets.

6. Remove the subagents' worktrees. Done when no ticket is `pending`, and
   `complete` is true only if every ticket is `done` or `wontfix`.
