## Enable coverage

In your own project, add a `cov` mode to the Verilator builder in `root_config.yaml`. The mode adds coverage counters to the simulation build. Add a `cfg-coverage` entry whose `name` matches the simulator family. The example also sets `use-lcov: true` for LCOV output and [HTML export](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/coverage/#merge-and-export-results).

```yaml
cfg-rtl-builder:
  - name: verilator
    builder: verilator
    builder-simv: obj_dir/simv
    builder-opts:
      cov:
        compile-time: --binary -sv -o simv --coverage
        run-time: +verilator+rand+reset+2

cfg-coverage:
  - name: verilator
    use-lcov: true
```

From the directory containing `tests.yaml`, run `rb -M cov test basic`. To collect coverage across suites, run `rb -M cov regression` from the project root. Coverage follows the builder selected for the project or specified with `--builder`. See [Collect coverage](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/simulators/#collect-coverage).

`--coverage` turns on every kind of Verilator coverage. If you select the kinds one by one, include each metric you expect to report.

- With Verilator 5.054 or newer, add `--coverage-branch` to count `if`/`else` and `?:` branch points. Without it, branch points are missing from `rb cov` and the coverage model. `--coverage-line` counts the two `if` and `else` blocks as line points, and the LCOV branch figure counts only lines with multiple points.
- Verilator 5.052 and earlier include branch points in `--coverage-line` and reject `--coverage-branch`.
