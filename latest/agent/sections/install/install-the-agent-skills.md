## Install the agent skills

Install the bundled Claude Code and Codex skill family at user scope:

```bash
uv run rb skill install
```

For a project pinned to a different RTL Buddy major version, install a project-local override:

```bash
uv run rb skill install --project
```

Re-run installation after each upgrade to refresh every family member. See [Agent Use](https://rtl-buddy.github.io/rtl_buddy/latest/agents/#bundled-agent-skills) for members, paths, status checks, and `.gitignore` handling.
