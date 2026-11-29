---
type: Reference
title: Software factory tasks
description: What starts the factory's implement, review and documentation tasks, and what each one writes.
resource: docs/software-factory.md
tags: [factory, github-actions]
status: draft
generated: { by: claude-code/claude-sonnet-5-5, at: '2026-11-29T12:00:00Z' }
sources:
  - id: design
    resource: docs/software-factory.md
    title: Software factory design
  - id: contributing
    resource: CONTRIBUTING.md
    title: Contributing
---

# Overview

The software factory is a set of GitHub Actions workflows that run agents on the
maintainer's actions. Manual work is the default. The design document is the
reference.[^design]

| Task | Starts when | Writes |
| --- | --- | --- |
| Implement | the maintainer applies `ai-sdlc:implement` to a spec | the branch `feat/factory-spec-<number>`, a pull request, a comment on the spec |
| Review | a pull request into `development` becomes ready | one code review comment and one prompt review comment |
| Documentation | a release preparation pull request becomes ready | a commit to that pull request, with changes to `.wiki/` and `README.md` only |

None of the reviews is a required check, and neither is the documentation
task.[^design]

# Release preparation

A pull request from `chore/release-X.Y.Z` into `development` that changes only
`pyproject.toml`, `uv.lock`, `CHANGELOG.md`, `README.md` and `.wiki/`. It gets
CI and the documentation task, and no code or prompt review. With any other file
it is an ordinary pull request.[^contributing]

The documentation task reads the changes since the latest tag `vX.Y.Z`. It never
writes ADRs or the glossary, and there is no automated retrospective: the
retrospective is the maintainer's own step.[^design]

[^design]: Software factory design
[^contributing]: Contributing
