## Merge and export results

Merge coverage to see what the selected tests exercise together. Choose at most one merge mode. Without one, coverage stays per test.

| Flag | Processing | Outputs |
|---|---|---|
| `--coverage-merge` | Raw merge for summary and HTML; info-process for Coverview | Summary, HTML, Coverview |
| `--coverage-merge-raw` | Raw Verilator merge | Summary, HTML, Coverview |
| `--coverage-merge-info-process` | info-process only | Summary, Coverview; no HTML |

```bash
rb -M cov regression --coverage-merge --coverage-html
rb -M cov regression --coverage-merge --coverage-coverview
rb -M cov regression --coverage-coverview --coverage-per-test
```

`rb randtest` takes the same flags and runs the same merge, model and manifest over its seeds. Each seed is one coverage test named like its artefact directory, `<test>/run-NNNN`, so per-test exports and attribution stay apart. `--coverage-per-test` is regression-only, because it packages one Coverview dataset per test across a regression's suites; `randtest` does not accept it. A replay (`-r`) runs the tail in-process over its one seed, rewriting `cov_dir/manifest.json` and `coverage-model.json` for that seed alone, and never checks for an earlier run's coverage job (see [Interrupted runs](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/dispatch/#interrupted-runs-warn-cancel-adopt)).

```bash
rb -M cov randtest basic 50 --coverage-merge
```

`verilator_coverage` is single-threaded, so a raw merge of many tests runs in parallel shards: the databases are split into contiguous groups of at least 16, each group is merged into a partial database in a hidden directory under `cov_dir/`, and the partials are merged into the result, which is the same database. In the head it uses up to 8 of the host's CPUs; a [dispatched tail](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/dispatch/#run-the-coverage-tail-as-a-job) uses its reservation. Each process needs roughly as much memory as one merge over all inputs, and `merge-timeout` bounds the whole merge.

To write `coverage_merge.html` beside the run's configuration, set `use-lcov: true` and install `genhtml`. Use `rb tool-check --explain lcov` if the tool is missing. To export an archive for Coverview, install `info-process` and the compatible Coverview tools. For interactive inspection, use `rb cov` or the hub. See the [CLI reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/cli/) for all options.
