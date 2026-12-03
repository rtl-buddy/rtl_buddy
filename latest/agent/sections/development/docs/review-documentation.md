## Review Documentation

Read a guide from its stated starting point. Can you tell what you’ll get, what you need, where to start, and how to tell whether it worked? Check the changed example as written. If you rename a heading, check its website links and any `rb docs show slug#anchor` references.

For a repository-wide review, check the full set of shipped pages.

1. List the shipped pages with `uv run rb docs list`.
2. Identify each page’s job.
3. Check each page against the authoring rules above.
4. Compare `reference/cli.md` with `uv run rb --help` and relevant command help.
5. Compare `reference/yaml.md` with `src/rtl_buddy/config/` for missing fields.

For a targeted feature review, identify the user-visible behavior in the change, check that a concept page explains it, verify new YAML fields in `reference/yaml.md`, and regenerate `reference/cli.md` when CLI help changes.

For a full review, report `Page | Type | Criterion | Status | Note`. For a targeted review, list each gap with one recommended action. Treat missing `description:` frontmatter as CI-blocking. Follow [Code Reviews](https://rtl-buddy.github.io/rtl_buddy/latest/development/reviews/) for pull request scope and feedback rules.
