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
