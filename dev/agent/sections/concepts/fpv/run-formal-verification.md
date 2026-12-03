## Run formal verification

From the directory containing `fpv.yaml`, run `rb fpv`. From the project directory, pass `-c` to select the file, then name or list the checks. The last command runs a list of suites from a regression file.

```bash
rb fpv
rb fpv demo_fpv_fifo -c fpv/demo_fifo/fpv.yaml
rb fpv -c fpv/demo_fifo/fpv.yaml --list
rb fpv-regression -c fpv_regression.yaml -l 1000
```

Look for `PASS` in the summary. The table also shows the mode, depth, engines, per-engine results, runtime, and counterexample path. SymbiYosys reports verdict details per engine.

A `FAIL`, `UNKNOWN`, `ERROR`, or nonzero exit from SymbiYosys fails the run. In a regression, an entry above the selected level is `SKIP`.

In `mode: prove`, an `UNKNOWN` whose engine passed the base case and failed the induction step is graded as the proof's verdict, `induction failed: ...`: no counterexample within `depth`, but the property is not k-inductive. Any other `UNKNOWN`, a timeout or an `ERROR` is a tool failure.
