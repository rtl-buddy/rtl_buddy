## State Each Fact Once

Give each rule, schema, or workflow one canonical home and link to it elsewhere.

- Link to `reference/cli.md` for command options and `reference/yaml.md` for YAML field definitions.
- Fold new behavior into the section that owns it. Replace superseded text and merge overlapping sections.
- Keep observable behavior and inputs that readers or their scripts rely on. Leave implementation details such as cache record layout and polling internals with the code unless a reader needs them to diagnose a failure.
