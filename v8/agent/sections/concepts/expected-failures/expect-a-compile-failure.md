## Expect a compile failure

A module that rejects a bad parameter with an elaboration-time guard (`if (BAD) $fatal(1, "...")` in a generate block) needs a negative control that builds it with the bad value and must fail to compile with that guard's message. `xfail_stage: compile` declares that the expected failure is the compile, not a simulation verdict:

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

- Under dispatch, the build job reads the line from the full transcript and records it in its envelope, so a sim job, or the head when a sim job left no result, grades from the build job's line, including for a test that adopted a same-key sibling's failed compile.
- The compile key does not include the marker. Tests that share a failing compile are graded each by its own marker, and a failed compile leaves no build stamp, so a later run compiles again.
