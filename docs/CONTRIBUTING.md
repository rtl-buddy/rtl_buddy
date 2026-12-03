---
description: Setup, authoring rules, and validation required for rtl_buddy contributions.
---

# Contributing

Start with a local checkout and run the checks for the part of RTL Buddy you’re changing. Use the guides below when you need a project convention or a review requirement.

## Environment Setup

Follow [Environment Setup](development/setup.md#clone-and-sync) to clone the repository, install dependencies, and confirm the CLI runs from your checkout.

## Development Guidelines

Use the [Engineering Guidelines](development/guidelines.md) when changing a CLI or YAML contract, dependency, command execution, logging, the release workflow, or a bundled skill.

## Documentation Guidelines

Read [Documentation Guidelines](development/docs.md) before editing `docs/`.

## Validation

Choose the local checks that cover your change.

- Docs only: `uv run python scripts/check_docs_frontmatter.py --check` and `npm run build`.
- CLI help: regenerate `docs/reference/cli.md` with `uv run python scripts/gen_cli_reference.py`, then check the docs build.
- Runtime: add focused tests and run the affected subset. Run the full suite for shared contracts or command dispatch.

If a check cannot run locally, say which one and why in the PR.
