## What the marker covers

Use a marker for a failure that comes from the check you ran, such as a property SymbiYosys disproved or a simulation that printed `FAIL`. If a run breaks before reaching the check, it still reports `FAIL`. For an intentionally failing compile test, set `xfail_stage: compile` as described above.

| Flow | Graded `FAIL` under a marker |
| --- | --- |
| `test` | preproc, sweep and filelist setup failures; compile failures, unless `xfail_stage: compile` expects one; a sim killed at `sim_timeout`; a simulator that exited without a verdict; a dispatched job the scheduler lost |
| `fpv` | sby reporting `UNKNOWN`, a solver timeout, or an error instead of `PASS`/`FAIL`; a `prove` whose base case passed and induction step failed is a verdict, not a tool failure |
| `cdc`, `lint` | the analyzer failing before it produced a count |
| `synth`, `pnr`, `power`, `fpga` | setup failures: a missing tool, an unresolvable platform or PDK, a filelist or script-generation error |

A simulator that printed `PASS` and then exited nonzero reported its own error, so a marker covers that `FAIL`; name the expected error with `xfail_match`.

In `synth`, `pnr`, `power` and `fpga`, a failure the tool itself reports is that flow's verdict, so a marker still covers a synthesis the tool rejected.
