## Run a regression

A regression runs tests from several suites and combines their results into one table. Run it from the project directory.

```bash
uv run rb regression
```

RTL Buddy reads `regression.yaml` in the current directory if it exists. Otherwise it uses the regression file set in `root_config.yaml`. To choose the file yourself, use `uv run rb regression --reg-config path/to/regression.yaml`. See [Regressions](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/regressions/) for choosing tests and running them in parallel.
