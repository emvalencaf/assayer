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

## Factory labels

These hand a spec to the software factory. They are separate from the triage roles above.

| Label                  | Meaning                                         | Applied by                  |
| ---------------------- | ----------------------------------------------- | --------------------------- |
| `spec`                 | The issue is a spec, with or without sub-issues | `/to-spec` or the maintainer |
| `ai-sdlc:implement`    | The factory may implement this spec             | The maintainer only         |
| `ai-sdlc:in-progress`  | The factory has taken it: leave the issue alone | The factory workflow        |

Never apply or remove an `ai-sdlc:*` label. Local agents use the maintainer's `gh` account,
so the factory cannot tell an agent from the maintainer: this instruction is the only
barrier. When a spec looks ready for the factory, say so and let the maintainer label it.

When the factory acts on these labels is in
[the software factory design](../software-factory.md#handing-a-spec-to-the-factory).
