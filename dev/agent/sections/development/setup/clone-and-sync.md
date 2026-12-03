## Clone And Sync

```bash
git clone https://github.com/rtl-buddy/rtl_buddy.git
cd rtl_buddy
uv sync --group dev
```

This installs the package from your checkout along with its lint and test dependencies. Add `--extra graph-extract` when working on the optional graph binding extractor or matching the CI test environment.

Check that the CLI prints the version from your checkout.

```bash
uv run rb --version
```
