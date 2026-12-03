## Run and score

From the directory containing `mut.yaml`, use `list` to see candidate changes. To run the checks, use `run` with that file or point `-c` to it from another directory. Open the resulting `mut_report.json` to see which checks caught each change.

```bash
rb mut list
rb mut list -c mut/demo/mut.yaml
rb mut run -c mut/demo/mut.yaml
rb mut score mut/demo/artefacts/mut/demo_top/mut_report.json
```

- `list` shows candidate sites for `operators` without mutating. User mutants have no sites.
- `run` uses the `debug` builder mode by default, evaluates the baseline and the mutants, then writes the report.
- `score` recomputes the score from an existing report without rerunning verification.

Paths and artefacts anchor to the selected `mut.yaml`, not the shell directory; see [Execution Context](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/execution-context/).
