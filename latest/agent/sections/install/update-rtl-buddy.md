## Update RTL Buddy

To install the newest version allowed by your project's current version requirement, run this from the project directory.

```bash
uv sync --upgrade-package rtl_buddy
```

If your project pins RTL Buddy to an exact version, update that pin with `uv add` and the version you want. Commit the updated `uv.lock` and any changes to `pyproject.toml`. See [Migrations](https://rtl-buddy.github.io/rtl_buddy/latest/migrations/) for changes between major versions.
