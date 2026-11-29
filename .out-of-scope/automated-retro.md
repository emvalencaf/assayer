# Automated retrospective

The software factory does not run retrospectives. No workflow runs the `retro` skill or
files a retrospective issue.

## Why this is out of scope

The retrospective is the maintainer's own step, run by hand in a local session after a
feature is delivered and before the release goes to `master`. It is where the maintainer
checks code quality and alignment, and revises ADRs and the glossary. Automating it would
let the project evolve without that oversight, which is also why no factory task writes
ADRs or `GLOSSARY.md`.

If only part of it is wanted later, such as collecting data from agent runs to feed the
maintainer's session, that is a different request.

## Prior requests

- #66: "Retrospective after each release"
