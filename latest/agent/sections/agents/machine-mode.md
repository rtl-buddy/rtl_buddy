## Machine mode

To read results in a script or agent, pass `--machine` before the subcommand. Run `test` from the suite containing `tests.yaml` and `regression` from the project root for these examples.

```bash
rb --machine test basic
rb --machine regression -c regression.yaml
```

For commands that support machine mode, read one JSON result from stdout and progress messages from plain stderr. File logs use JSON Lines, with one event on each line. Python hook stdout becomes `hook.stdout` events. Redirect stdout from child processes started by a hook to keep the command result parseable. [Hook execution context](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/plugins/#handle-hook-execution-context)

Stderr summaries omit `PASS`, `SKIP`, and `XFAIL` rows but tally every verdict. Stdout results and the log's `summary` event retain all rows and counts. Human mode shows all rows unless `--print-failures-only` is set.

Per-phase status lines require `--verbose` or `--debug`. Dispatch progress, job announcements, hooks, warnings, and errors remain visible.
