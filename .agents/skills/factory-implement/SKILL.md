---
name: factory-implement
description: Implement a spec that has no tickets, in one shot, in an unattended software factory run.
disable-model-invocation: true
user-invocable: false
allowed-tools: Read, Write, Edit, Grep, Glob, Bash
---

# Factory: implement a spec without tickets

Deliver the whole spec onto the integration branch, in this one session, or none
of it. The task prompt, `.github/prompts/implement.md`, defines the input and
output files and the rules of the run.

## Steps

1. Read the spec and the handoff. Done when you can list what the spec asks for,
   and what of it the integration branch already holds.

2. On a **work branch** cut from the integration branch, build the rest. Done
   when it is all finished, or you can name what keeps it from being.

3. If the whole spec is finished, merge the work branch into the integration
   branch and set `complete` to true. Otherwise leave the integration branch
   without that work, and give the reason in the report and, in the handoff, what
   the next session needs to do better.

4. Update the files in `.factory/out/`. Done when they match the integration
   branch.
