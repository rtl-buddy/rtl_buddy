## Run every analysis as a regression

A CDC regression runs the analyses from several `cdc.yaml` files and puts their results in one table. List the files in `cdc_regression.yaml`.

```yaml
rtl-buddy-filetype: cdc_reg_config
cdc-configs: [cdc.yaml]
```

```bash
uv run rb cdc-regression -c lint/cdc/cdc_regression.yaml
```

The command exits nonzero when any analysis fails, so you can run it in CI. Give an analysis a `reglvl` to keep a slow one out of the default run and include it with `--reg-level`. To keep running an analysis whose failure you understand, mark it as an [expected failure](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/expected-failures/).
