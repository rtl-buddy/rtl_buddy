## Run a power regression

Use `--list` to see the named runs in a suite. To run several power suites, use a regression manifest:

```bash
rb power --list -c power/demo_tiny_alu_subsys/power.yaml
rb power-regression -c power_regression.yaml -l 1000
```

List configs in the [regression manifest](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#power_regressionyaml) relative to the manifest. See [OpenROAD threads](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-runs/#openroad-threads) to set the thread count.
