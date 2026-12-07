## Use saved coverage artefacts

Keep `<command root>/cov_dir/manifest.json` and `cov_dir/coverage-model.json` if you want to query a run later with `rb cov` or the hub. RTL Buddy writes the manifest even when you leave coverage per test. The model holds per-file, per-module, and per-point detail. You can control how much detail is saved with [`--coverage-model`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/coverage/#skip-the-model-when-nothing-will-read-it).

Toggle, expression and labeled cover detail need the raw per-test files (`coverage.dat`, or `coverage.json` for xezim). Without them the model falls back to LCOV and holds only unnamed line and branch data.
