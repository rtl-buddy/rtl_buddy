## Render a set of views in CI

`rb hier-regression` renders every view listed in the project's `hier.yaml` suites and reports one verdict per view, so CI needs one command and one exit code instead of a shell loop over `rb hier`:

```bash
rb hier-regression
rb hier-regression -c ci/hier_regression.yaml -l 2
```

`hier_regression.yaml` lists the `hier.yaml` suites, and each suite lists views: a model plus the render options to apply. See the [YAML reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#hieryaml) for both files.

- `PASS`: the renderer exits 0 and writes a non-empty file.
- `FAIL`: the renderer exits non-zero, writes nothing, or the view cannot start (a missing annotation file, an invalid option combination, an option the installed renderer lacks). The remaining views still run.
- `SKIP`: the view's `reglvl` is above `--reg-level`.

The command exits 1 when any view fails. Each view writes beside its `hier.yaml`:

```text
<hier.yaml directory>/artefacts/hier-regression/<view>/
├── hier.f
├── hier.log
└── hier.txt | hier.dot | hier.mmd | hier.json
```

With `--machine`, each result row carries `name`, `suite`, `model`, `format`, `result`, and `desc`, plus `output` for a pass and `log` for a failure.
