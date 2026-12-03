## Configure a regression

Create a `regression.yaml` that lists each suite's `tests.yaml`. A suite is a group of tests that share that file.

```yaml
rtl-buddy-filetype: reg_config

test-configs:
  - design/block_a/verif/tests.yaml
  - design/block_b/verif/tests.yaml
```

Write each suite path relative to `regression.yaml`. Look beside that file for the regression log and merged outputs. Each suite keeps its detailed log and artefacts beside its own `tests.yaml`. See [YAML Formats](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#regressionyaml) for the schema.
