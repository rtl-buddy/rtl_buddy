## Bundled agent skills

Use `rb skill install` to give Claude Code or Codex workflow guidance that matches your installed version. Run it again after upgrading. Use `rb skill status` to see which skills are installed or `rb skill uninstall` to remove them.

```bash
rb skill install
```

| Scope | Claude Code | Codex |
| --- | --- | --- |
| User (default) | `~/.claude/skills/<member>/SKILL.md` | `~/.codex/skills/<member>/SKILL.md` |
| Project (`--project`) | `<root>/.claude/skills/<member>/SKILL.md` | `<root>/.agents/skills/<member>/SKILL.md` |
| Explicit dir (`--dir PATH`) | `<PATH>/<member>/SKILL.md` | — |

`<member>` is `rtl-buddy`, `rtl-buddy-test`, `rtl-buddy-dispatch`, `rtl-buddy-graph`, `rtl-buddy-fpv`, `rtl-buddy-implementation`, `rtl-buddy-pnr`, or `rtl-buddy-signoff`.

- Use project scope only to override user-level skills in a project pinned to a different major version. The project root is found by walking up for `root_config.yaml`, then `.git/`.
- Use `--dir PATH` for a flat family outside the normal layout. It cannot be combined with `--project` or `--root`.
- Installing refreshes the whole skill family and removes obsolete skill directories at that scope.
- Project installation updates `.gitignore`. Pass `--no-gitignore` to skip that.
