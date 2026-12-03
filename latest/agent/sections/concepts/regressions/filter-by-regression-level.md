## Filter by regression level

Set a test's `reglvl` in `tests.yaml` to control which runs include it. Choose an upper level, or set both bounds to run only a band of tests. Tests within the inclusive range run. The rest report `SKIP`.

```bash
rb regression --reg-level 2000
rb regression --start-level 1000 --reg-level 3000
```

The default upper level is 0, so an unqualified regression runs only tests with `reglvl: 0`. A test may set one level or builder-specific levels; see [Tests](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/tests/#filter-by-regression-level).
