## hier_regression.yaml

Required keys are `rtl-buddy-filetype: hier_reg_config` and `hier-configs`:

```yaml
rtl-buddy-filetype: hier_reg_config
hier-configs: [design/demo/hier.yaml]
```

Paths resolve from the manifest. `rb hier-regression` filters views by `--reg-level`. Discovery checks `./hier_regression.yaml` before `cfg-rtl-reg.hier-reg-cfg-path`.
