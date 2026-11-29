---
type: Reference
title: Software factory safeguards
description: How the factory limits what an agent run can do, publish and leak, and where its transcripts go.
resource: docs/software-factory.md
tags: [factory, security]
status: draft
generated: { by: claude-code/claude-sonnet-5-5, at: '2026-11-29T12:00:00Z' }
sources:
  - id: design
    resource: docs/software-factory.md
    title: Software factory design
  - id: adr
    resource: docs/adr/0003-factory-agent-never-shares-a-job-with-the-maintainers-token.md
    title: ADR 0003
---

# Who can start a run

Only the maintainer's actions on branches of this repository start an agent. Fork
pull requests receive no secrets.[^design]

# Tokens and jobs

An agent never shares a job with the maintainer's token. Publishing runs in
another job, which examines the package again.[^adr] Review and documentation
agents have no shell.[^design]

# Secrets and transcripts

What an agent run reads or produces is examined for credential formats. A finding
is redacted from the saved transcript and raises an alert in the private
`assayer-runs` repository, where every transcript is saved. Nothing public
reports it.[^design]

[^design]: Software factory design
[^adr]: ADR 0003
