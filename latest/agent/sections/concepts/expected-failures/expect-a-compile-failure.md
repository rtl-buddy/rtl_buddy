## Expect a compile failure

To test a module that rejects a bad parameter at elaboration, build it with the bad value and check for the guard's message. For example, a generate block with `if (BAD) $fatal(1, "...")` can be the guard. In `tests.yaml`, pair `xfail_stage: compile` with `xfail_match` so the marker checks the compiler's error.

```yaml
- name: leaf_variant_neg
  testbench: tb
  plusdefines: { BAD: null }
  xfail_strict: true
  xfail_stage: compile
  xfail_match: "is not listed"
```

| Outcome | Result |
| --- | --- |
| The compile fails and its first error line matches `xfail_match` | `XFAIL` |
| The compile fails with another first error line, or with none rb can identify | `FAIL` |
| The compile succeeds and the simulation passes, or the run stops early after it (`-E comp`, `-E sim`) | `XPASS`, a failure under `xfail_strict` |
| The compile succeeds and the simulation fails, or any other failure instead of a verdict (setup, sim timeout, lost job) | `FAIL` |

- `xfail_match` is required, so a compile that breaks for an unrelated reason still fails the run. `xfail_stage` also requires `xfail` or `xfail_strict`; `compile` is the only stage, and only `tests.yaml` accepts it.
- The regex is searched in the compiler's first error line alone, never in the desc. The result carries that line as `first_error`, and the desc shows it.
- The first error line depends on the simulator family:

| Family | First error line |
| --- | --- |
| `verilator` | The first `%Error`, `%Fatal`, `%Warning-USERFATAL` (`$fatal`) or `%Warning-USERERROR` (`$error`) line. Lint warnings made fatal are not error lines; their failure's first error line is `%Error: Exiting due to N warning(s)` |
| `icarus` | The first `FATAL:` or `ERROR:` line (an elaboration-time `$fatal` or `$error`), or `<file>:<line>: error:`, `syntax error` or `sorry:` line. Icarus 13 prints a `$fatal` message only when it is a single string |
| `vcs` | The first `Error-[...]` or `Fatal-[...]` report, its indented detail lines joined onto the header |
| `xezim`, other | None, so the test always fails with `xfail: no compile error line found to match` |

- Tests that share a failed compile, including under dispatch, are graded against their own markers using the build's first error line. A later run tries the failed compile again.
