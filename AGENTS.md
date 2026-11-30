# AGENTS.md

Before committing, branching or opening a PR, read [CONTRIBUTING.md](CONTRIBUTING.md):
it defines the branch strategy (work branches → `development` → `master`, with
`master` protected) and the mandatory English commit format, including the
`Co-Authored-By` trailer (and `Session-Id` when the commit comes from a Claude
Code session).

Code and skill authoring rules are in [CODE_STANDARDS.md](CODE_STANDARDS.md).
Record notable changes in [CHANGELOG.md](CHANGELOG.md).

Never apply or remove `ai-sdlc:*` labels, on issues or pull requests: they are the
maintainer's and the factory workflow's. See [docs/agents/triage-labels.md](docs/agents/triage-labels.md).

README files follow the section structure defined in the **Documentation** section of
[CODE_STANDARDS.md](CODE_STANDARDS.md); start from `.agents/skills/setup-project-harness/assets/README.template.md`.
