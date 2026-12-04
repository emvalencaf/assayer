# The factory's agent never shares a job with the maintainer's token

The implement task needs a shell, writes and the network to run tests and install dependencies, and in its first version none of them is restricted (#89). The agent therefore runs in a job with a read-only token, and publication runs in another job, on a clean runner, which holds the maintainer's token in its publishing steps only. What goes from one to the other is a package that both jobs examine and neither runs. A run that changes `.github/` or `scripts/` is not published, or the agent could change its own barriers, and neither CI nor any workflow that holds a credential or publishes uses a cache, which the agent could write to. This does not stop data from leaving over the network, and the agent job still holds the Claude subscription token and, in a later step, the deploy key of the transcript repository.

## Probe of the subscription token (#109)

On a GitHub-hosted runner, with a disposable token (#134, closed without merge), an agent with a shell and no barrier read the token from `/proc`, directly, with `sudo` and with Docker. With `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1`, `bubblewrap`, a `Read(//proc/**)` deny rule and `sudo` and Docker removed, none of those paths read it, and the agent's process was not visible to its commands. The CI checks and the whole test suite passed without `sudo` and Docker.

| Path | Without barriers | With barriers |
|---|---|---|
| Environment of a command | not readable | not readable |
| `/proc` from a command | readable | not readable |
| Process memory from a command | not readable | not readable |
| Through `sudo` | readable | blocked |
| Through Docker | readable | blocked |
| `Read` on `/proc`, directly and through a symlink | not readable | denied by permission |
| `Glob` on `/proc` | lists paths with a shell, denied without | denied by permission |
| `Grep` on `/proc` | not readable | not readable |

The review setup has no shell, so only the last three rows apply to it. The results do not show:

- that the deny rule covers `Grep`: it failed with the same unexplained error with and without the rule;
- what the scrub alone does: the environment of a command held no token without it either, and the barriers were only turned on together;
- that memory is protected, since it was not read without barriers either.

