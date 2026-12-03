## Install the agent skills

The bundled skills guide Claude Code and Codex through RTL Buddy workflows and help them find the docs for the version they’re using. Run this command to make the skills available across your projects.

```bash
uv run rb skill install
```

If a project uses a different major version of RTL Buddy, run this from that project to install skills that match it.

```bash
uv run rb skill install --project
```

Run the skill installation command again after upgrading RTL Buddy. See [Agent Use](https://rtl-buddy.github.io/rtl_buddy/latest/agents/#bundled-agent-skills) for install locations and status checks.
