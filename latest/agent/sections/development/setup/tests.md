## Tests

Run the test file that covers your change. The first example checks CLI behavior with a fixture project. Use `-k` to select individual cases by name, or run the full suite for shared code and fixtures.

```bash
uv run pytest tests/test_cli_with_fixture.py  # one file
uv run pytest -k "list"                       # by keyword
uv run pytest                                 # full suite
```

Use `--collect-only -q` to list cases without executing them or `--durations=25` to find slow tests. To measure coverage, run `uv run pytest --cov --cov-report=term-missing`. CI measures Python subprocesses too. It checks a combined statement and branch floor of 87% and an 80% floor for each elaboration and Tcl worker. To investigate a single module, select it with `--cov=rtl_buddy.<module>` and set a `--cov-fail-under` threshold for that subset.

CI uses managed Python 3.12 and the graph extractor extra:

```bash
uv sync --managed-python --python 3.12 --group dev --extra graph-extract
uv run --managed-python --python 3.12 pytest --durations=25
```

Compare timings using the same interpreter, optional dependencies and tool availability. Read setup as well as call durations. Optional EDA tests probe their tools when selected and skip when prerequisites are absent; inspect skips with `-rs`. Keep a full run when changing shared fixtures or test infrastructure. Test authoring and deletion rules are in [Engineering Guidelines](https://rtl-buddy.github.io/rtl_buddy/latest/development/guidelines/#test-design).
