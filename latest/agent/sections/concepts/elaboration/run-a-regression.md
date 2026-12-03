## Run a regression

To check several named profiles in one command, create an `elab_regression.yaml` listing the `models.yaml` files. The regression runs only named profiles. You can add ordinary models to those files without adding them to the regression.

```yaml
rtl-buddy-filetype: elab_reg_config
model-configs:
  - design/core/models.yaml
  - design/peripherals/models.yaml
```

```bash
rb --machine elab-regression -c elab_regression.yaml --reg-level 1
```

- Profiles above the requested level report `SKIP`.
- A manifest with no named profiles is an error, not an empty pass.
- If the manifest is not at the project root, set `cfg-rtl-reg.elab-reg-cfg-path`.
