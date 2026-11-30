---
description: Mark known failures, choose whether an unexpected pass should fail a run, and know which failures a marker never covers.
---

# Expected Failures

An expected-failure marker keeps a known, understood failure visible in a suite without failing the run. The fields are available on runs in `tests.yaml`, `fpv.yaml`, `synth.yaml`, `pnr.yaml`, `power.yaml`, `fpga.yaml`, `cdc.yaml` and `lint.yaml`; see [YAML Formats](../reference/yaml.md) for each.

## Choose strictness

| Marker | Actual failure | Unexpected pass | Use when |
| --- | --- | --- | --- |
| `xfail: true` | `XFAIL`, counts as pass | `XPASS`, counts as pass | Either outcome is acceptable |
| `xfail_strict: true` | `XFAIL`, counts as pass | `XPASS`, counts as fail | A pass means the marker is stale |

- If both are set, strict wins.
- `SKIP` and `NA` are unchanged. A marker does not cover an unknown `NA`, which still exits 1.
- Prefer `xfail_strict: true` for a known bug or an intentionally failing teaching case, so the regression reports when the behavior changes.

## Name the expected failure

A negative control fails in two ways when the check it exists for regresses: the check stays silent, and something downstream, a watchdog or a data mismatch, fails instead. A bare marker grades both `XFAIL`. `xfail_match` names the failure the marker expects:

```yaml
- name: guard_neg
  xfail_strict: true
  xfail_match: "ECP-1017"
```

- The regex is searched, not anchored, with Python `re` syntax. Quote it in YAML.
- It is searched in the first error/fatal line the grader recorded, then in the result desc. A matching `FAIL` becomes `XFAIL`.
- The first error/fatal line is the sim log's first `ERR:`/`FAT:` line; under `uvm:`, the first `UVM_ERROR`/`UVM_FATAL` report; for a failure from fired SVA assertions, the first `Assertion failed` line; for a simulator that exited nonzero after `PASS`, the first assertion failure or Verilator `%Error`/`%Fatal` line. The result carries it as `first_error`. Other flows and graders use the desc alone.
- A `FAIL` that does not match stays `FAIL`, with desc `xfail: failed for a different reason (expected /ECP-1017/): <desc>`, and the `*_suite.xfail` event reports `excused: false` with that reason.
- A pass is graded as without `xfail_match`: `XPASS`, a failure only under `xfail_strict`.
- It is accepted on every flow that takes a marker. Without `xfail` or `xfail_strict`, or with an invalid regex, configuration loading fails.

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

## What the marker covers

A marker excuses only a verdict the flow's own tool reported at its end: a simulation that ran and printed `FAIL`, a property sby disproved, a violation count, a gate the tool evaluated. A failure that happened instead of a verdict is graded `FAIL` whatever the marker says, because the run never reached the behavior the marker is about.

| Flow | Graded `FAIL` under a marker |
| --- | --- |
| `test` | preproc, sweep and filelist setup failures; compile failures, unless `xfail_stage: compile` expects one; a sim killed at `sim_timeout`; a simulator that exited without a verdict; a dispatched job the scheduler lost |
| `fpv` | sby reporting `UNKNOWN`, a solver timeout, or an error instead of `PASS`/`FAIL`; a `prove` whose base case passed and induction step failed is a verdict, not a tool failure |
| `cdc`, `lint` | the analyzer failing before it produced a count |
| `synth`, `pnr`, `power`, `fpga` | setup failures: a missing tool, an unresolvable platform or PDK, a filelist or script-generation error |

A simulator that printed `PASS` and then exited nonzero reported its own error, so a marker covers that `FAIL`; name the expected error with `xfail_match`.

In `synth`, `pnr`, `power` and `fpga`, a failure the tool itself reports is that flow's verdict, so a marker still covers a synthesis the tool rejected.

## Read a marker that was not applied

The summary table and `result.json` give the reason:

```text
<suite>  <test>  FAIL  xfail not applied (sim timeout): Sim hit timeout
```

- The result carries `fail_stage`: `setup`, `compile`, `sim_timeout`, `sim`, `dispatch` or `tool`.
- A test's compile failure reads `xfail not applied (compile failure; set xfail_stage: compile to expect one)`. Add [`xfail_stage: compile`](#expect-a-compile-failure) when the compile failure is the one the test exists for.
- The `*_suite.xfail` event carries `excused: false` with the same reason, for machine consumers.
- A negative control that stopped compiling, or was killed before reaching the mismatch it exists to catch, therefore fails the run instead of reporting green.
