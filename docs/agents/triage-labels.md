# Triage Labels

The skills speak in terms of five canonical triage roles. This file maps those roles to the actual label strings used in this repo's issue tracker.

| Label in mattpocock/skills | Label in our tracker | Meaning                                  |
| -------------------------- | -------------------- | ---------------------------------------- |
| `needs-triage`             | `needs-triage`       | Maintainer needs to evaluate this issue  |
| `needs-info`               | `needs-info`         | Waiting on reporter for more information |
| `ready-for-agent`          | `ready-for-agent`    | Fully specified, ready for an AFK agent  |
| `ready-for-human`          | `ready-for-human`    | Requires human implementation            |
| `wontfix`                  | `wontfix`            | Will not be actioned                     |

When a skill mentions a role (e.g. "apply the AFK-ready triage label"), use the corresponding label string from this table.

Edit the "Label in our tracker" column to match whatever vocabulary you actually use.

## Local-only work

`local-only` marks work that the software factory cannot deliver. Apply it at triage,
beside the triage role, when either holds:

- the work changes `.github/`, `scripts/`, `docs/adr/` or `GLOSSARY.md`, which the factory
  does not publish. Work that only needs an ADR or glossary term first is not `local-only`:
  the maintainer adds it before handing the issue over;
- it needs a secret, a setting or a check that only the maintainer can provide.

Agents may apply it. The factory refuses an issue that has it.

## Factory labels

These classify specs, and hand an issue, or a pull request of the factory, to the
software factory.
They are separate from the triage roles above.

| Label                  | Meaning                                         | Applied by                  |
| ---------------------- | ----------------------------------------------- | --------------------------- |
| `spec`                 | The issue is a spec, with or without sub-issues | `/to-spec` or the maintainer |
| `ai-sdlc:implement`    | The factory may implement this issue            | The maintainer only         |
| `ai-sdlc:fix-review`   | The factory may fix the review findings of this pull request | The maintainer only |
| `ai-sdlc:in-progress`  | The factory has taken it: do not start work on this issue or pull request | The factory workflow |

Never apply or remove an `ai-sdlc:*` label. When an issue looks ready for the factory,
say so and let the maintainer label it. The same goes for a reviewed pull request.

Why only the maintainer may apply them, what the factory does with them and what is left
before it runs are in
[the software factory design](../software-factory.md#handing-a-spec-to-the-factory).
