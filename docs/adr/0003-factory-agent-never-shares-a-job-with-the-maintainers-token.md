# The factory's agent never shares a job with the maintainer's token

The implement task needs a shell, writes and the network to run tests and install dependencies, and in its first version none of them is restricted (#89; the barriers around the subscription token, below, came later). The agent therefore runs in a job with a read-only token, and publication runs in another job, on a clean runner, which holds the token that can write in its publishing steps only (the factory's GitHub App's, before that the maintainer's). What goes from one to the other is a package that both jobs examine and neither runs. A run that changes `.github/` or `scripts/` is not published, or the agent could change its own barriers, and neither CI nor any workflow that holds a credential or publishes uses a cache, which the agent could write to. This does not stop data from leaving over the network, and the agent job still holds the Claude subscription token.

The deploy key of the transcript repository is not in the agent job either, in the tasks whose agent has a shell (implement and fix review), since something the agent leaves running could reach a later step (#111). That job encrypts the transcripts and the secret findings with a committed public key, and a third job, on a clean runner, holds the private key and the deploy key, decrypts and saves. Artifacts of a public repository can be downloaded, so nothing examined for secrets leaves in clear for the transcript. The review and documentation tasks keep one job for agent and saving: with no shell, no process survives the agent. The remaining risk is that code on the agent runner can alter, forge or drop the transcript before it is encrypted: what is saved is only as trustworthy as that runner.

The same two tasks run a third-party binary, `rtk-oss` of [rtk-ai/rtk](https://github.com/rtk-ai/rtk), in the job that holds the Claude subscription token, to shorten what shell commands print (#130). A hook hands it every shell command of the agent, which it may rewrite, so a malicious build could run anything there, read that token and send it out, or falsify what the agent sees. The version is pinned and the archive is checked against a SHA-256 written in the workflow, which keeps a replaced release asset out but says nothing about the code of the pinned one: nobody here audited it. Telemetry is disabled by variable, which relies on the binary honouring it. The risk is accepted for the output saved. The summary it reports is untrusted: the saving job keeps its known numbers only.
## Barriers around the subscription token (#110)

The two agents with a shell, implement and fix review, run with `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1`, a working `bubblewrap`, a `Read(//proc/**)` deny rule and neither `sudo` nor Docker. What needs root runs in earlier steps, and the job fails before the agent starts if `bubblewrap` does not work or `sudo` or Docker still do. The review, prompt review and document agents have no shell and keep the deny rule. A new system dependency therefore goes in a step before the removal, never in the agent's commands. The proxy that would inject the token was not built: the probe read the token by none of the tested paths with the barriers on. What stays unproven is listed below.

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

