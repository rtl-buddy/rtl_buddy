## Enable coverage

To collect coverage with Verilator, add a `cov` mode under your builder and a `cfg-coverage` entry in `root_config.yaml`. The mode adds coverage counters to the simulation build. Run the test or regression with `-M cov`.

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

```bash
rb -M cov test basic
rb -M cov regression
```

`cfg-coverage.name` must match the simulator family. `use-lcov: true` enables LCOV conversion and HTML generation.

`--coverage` turns on every kind of Verilator coverage. If you select the kinds one by one, include each metric you expect to report.

- With Verilator 5.054 or newer, add `--coverage-branch` to count `if`/`else` and `?:` branch points. Without it, branch points are missing from `rb cov` and the coverage model. `--coverage-line` counts the two `if` and `else` blocks as line points, and the LCOV branch figure counts only lines with multiple points.
- Verilator 5.052 and earlier include branch points in `--coverage-line` and reject `--coverage-branch`.

To configure Coverview packaging, use `cfg-coverview`. See [YAML formats](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#root_configyaml).
