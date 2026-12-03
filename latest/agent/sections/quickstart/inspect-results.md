## Inspect results

The results table shows whether each test passed or failed. If a test fails, read its `test.log` for simulator output and `test.err` for errors. See [Interpret results](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/tests/#interpret-results) for all result codes.

To give a script or coding agent a result it can read as JSON, put `--machine` before the command name.

```bash
uv run rb --machine test basic
```

See [Agent Use](https://rtl-buddy.github.io/rtl_buddy/latest/agents/#machine-mode) for the JSON format.
