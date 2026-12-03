## Run tests

From the directory containing `tests.yaml`, list the tests with `--list`, then choose one from the list. To try the template's first test, see [Quick Start](https://rtl-buddy.github.io/rtl_buddy/latest/quickstart/#run-your-first-test).

```bash
rb test --list
rb test smoke
rb test smoke reset_error timeout
rb test --filter '^smoke_|_error$'
rb test
```

Look for `PASS` beside the named test in the results table. For `smoke`, open `artefacts/smoke/test.log` to read the simulation output. If compilation fails, start with `artefacts/smoke/compile.log`. See [Inspect artefacts](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/tests/#inspect-artefacts).

- With no selection, `rb test` runs the whole suite.
- Named tests run in command-line order and produce one table.
- `--filter` is a case-sensitive Python regex search over test names. Matches keep their `tests.yaml` order.
- Names and `--filter` are mutually exclusive. Duplicate or unknown names, an invalid regex, or a regex matching nothing exits 2 before any test runs.
- Selection applies to configured names, before sweep expansion.

From another directory, pass the suite explicitly. Outputs still land beside `tests.yaml` (see [Execution Context](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/execution-context/)):

```bash
rb test smoke --test-config path/to/tests.yaml
```
