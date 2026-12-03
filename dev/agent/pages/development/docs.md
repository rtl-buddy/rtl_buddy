---
description: Write RTL Buddy docs that help readers get started, complete a workflow, and look up exact behavior. Choose a page type, structure examples, and check the result.
---

# Documentation Guidelines

These rules apply to `docs/`, the website and the local reference exposed by `rb docs list` and `rb docs show`.

## Write Operational Documentation

Lead with what the reader can do and why they would do it. Give enough context for someone new to RTL Buddy to take the first step.

- Give one tested path first. Put the starting directory, required tools and inputs, and any earlier results beside the commands that need them. Link to alternatives after the first path.
- Explain unfamiliar terms where readers first need them. For example, “A regression runs tests from several suites and puts their results in one table.” Keep commands, YAML keys, filenames, and result labels exact. [Features Tour](../tour.md#run-a-regression)
- Show how to tell the step worked. Name the output file, status, or change the reader should see. Give the first check or recovery action for failures the reader is likely to see. For the template’s first test, look for `PASS` beside `basic`. If the test cannot start, open `verif/demo_tiny_alu/rtl_buddy.log`. [Quick Start](../quickstart.md#run-your-first-test)
- Keep constraints, defaults, and failure behavior where they affect the reader’s next step. Describe current behavior in the present tense. Put required upgrade history in `migrations.md`.
- Write for whoever takes the next step. In instructions an agent will follow, address the agent directly. For example, “Read `rtl_buddy.log` and report the first error.”

Keep the page short enough to scan and complete enough to use the feature safely.

## State Each Fact Once

Give each rule, schema, or workflow one canonical home and link to it elsewhere.

- Link to `reference/cli.md` for command options and `reference/yaml.md` for YAML field definitions.
- Fold new behavior into the section that owns it. Replace superseded text and merge overlapping sections.
- Keep observable behavior and inputs that readers or their scripts rely on. Leave implementation details such as cache record layout and polling internals with the code unless a reader needs them to diagnose a failure.

## Structure for Retrieval

Agents may fetch one section with `rb docs show slug#anchor`, so every H2 must make sense on its own.

- Name the reader’s task or decision in the heading. A heading such as “Find your simulation log” tells readers what they can do in that section.
- Keep one topic per H2.
- Start each section with its answer, then add commands, constraints, or examples.
- Prefer short prose. Use lists for choices, procedures, and checklists. Use tables for comparison.
- Avoid H3 headings when separate H2 sections or tighter prose are clearer.
- Keep examples minimal and runnable. Show only the fields or output relevant to the point.

## Frontmatter

Start each page with an accurate one- or two-sentence `description`. The CLI reference generator supplies its own.

```markdown
---
description: One or two sentences describing what this page covers.
---

# Page Title
```

`rb docs list` and `rb docs show --machine` use the description as the page summary. State what the reader will find on the page so people and agents can decide whether to open it. CI checks it with `scripts/check_docs_frontmatter.py --check`.

Start with one H1 and a sentence stating what the page helps the reader do. Include only sections the reader needs.

## Page Types

Give each page one job.

- The homepage tells readers what RTL Buddy helps them do and points them to a starting page for their goal.
- Installation takes readers from prerequisites to a verified install. Keep tools for later workflows in the tool matrix.
- Quick Start takes a new reader through one complete first result. Put paths for existing projects and later workflows after that result.
- Features Tour and GUI Features show what real runs produce. Use a small excerpt or screenshot and point out what it shows. Put the setup needed to follow along near each example.
- A task guide takes readers through one recognizable task. Name the file or setting to change and show how to check the result. A concept page explains when a feature helps and gives an example before covering its settings. Include runnable examples for non-trivial patterns.

The CLI and YAML references are exhaustive and organized for lookup. Use field tables, flag descriptions, and schema examples to document exact names, defaults, and constraints.

## Generated Pages

`scripts/gen_cli_reference.py` generates `docs/reference/cli.md` from CLI help and supplies its frontmatter. Make edits in the help strings in `src/rtl_buddy/rtl_buddy.py`, then regenerate the page. CI auto-commits drift.

## Review Documentation

Read a guide from its stated starting point. Can you tell what you’ll get, what you need, where to start, and how to tell whether it worked? Check the changed example as written. If you rename a heading, check its website links and any `rb docs show slug#anchor` references.

For a repository-wide review, check the full set of shipped pages.

1. List the shipped pages with `uv run rb docs list`.
2. Identify each page’s job.
3. Check each page against the authoring rules above.
4. Compare `reference/cli.md` with `uv run rb --help` and relevant command help.
5. Compare `reference/yaml.md` with `src/rtl_buddy/config/` for missing fields.

For a targeted feature review, identify the user-visible behavior in the change, check that a concept page explains it, verify new YAML fields in `reference/yaml.md`, and regenerate `reference/cli.md` when CLI help changes.

For a full review, report `Page | Type | Criterion | Status | Note`. For a targeted review, list each gap with one recommended action. Treat missing `description:` frontmatter as CI-blocking. Follow [Code Reviews](reviews.md) for pull request scope and feedback rules.

## Local Checks

Run both checks before opening a PR that touches docs.

```bash
uv run python scripts/check_docs_frontmatter.py --check
npm run build
```

If you change CLI help, regenerate the reference before building.

```bash
uv run python scripts/gen_cli_reference.py
```
