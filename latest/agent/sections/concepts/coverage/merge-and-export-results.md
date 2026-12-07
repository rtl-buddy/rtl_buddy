## Merge and export results

Merge coverage to create a combined database for the selected tests, for example when you want to share a regression's coverage as HTML or as a Coverview archive. Choose at most one merge mode. Without one, the raw coverage files stay per test and `rb cov` can still read the saved model.

| Flag | Processing | Outputs |
|---|---|---|
| `--coverage-merge` | Raw merge for summary and HTML; info-process for Coverview | Summary, HTML, Coverview |
| `--coverage-merge-raw` | Raw Verilator merge | Summary, HTML, Coverview |
| `--coverage-merge-info-process` | info-process only | Summary, Coverview; no HTML |

- For HTML, set `use-lcov: true` and install LCOV's `genhtml`. Open `coverage_merge.html` beside the regression manifest. Use `rb tool-check --explain lcov` if the tool is missing.
- For a Coverview archive, install `info-process` and compatible Coverview tooling. Configure packaging with `cfg-coverview`. See [YAML formats](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#root_configyaml).

```bash
rb -M cov regression --coverage-merge --coverage-html
rb -M cov regression --coverage-merge --coverage-coverview
rb -M cov regression --coverage-coverview --coverage-per-test
```

`rb randtest` accepts the same merge flags. Each seed has its own coverage entry named `<test>/run-NNNN`. Use `--coverage-per-test` with `regression` to export one Coverview dataset per test.

```bash
rb -M cov randtest basic 50 --coverage-merge
```

Replaying with `-r` replaces `cov_dir/manifest.json` and `coverage-model.json` with results for the replayed seed alone. A replay runs its merge locally and leaves any earlier coverage job alone. See [Interrupted runs](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/dispatch/#interrupted-runs-warn-cancel-adopt).

For all merge and export options, see the [CLI reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/cli/).
