## Coverage totals are per elaboration by default

If a suite builds the same RTL with different defines or parameters, check coverage by source as well as by elaboration. Verilator counts each coverage point separately in each built version of the module. The combined source view shows whether any of those versions covered the point.

- `rb cov summary` and merged totals report the per-elaboration figure.
- For the collapsed figure, read `source_totals`: the `run (source)` row of `rb cov summary`, `rb cov summary --by-source`, `--coverage-source-summary` on `test` and `regression`, `--coverage-dir-summary`, or the `/cov` pane's `figures` picker.

See [Coverage](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/coverage/#per-elaboration-vs-source-point-figures).
