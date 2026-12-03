## Expand tests with `sweep`

To run the same test with several inputs, add a `sweep` entry in `tests.yaml`. In the script, copy the original test, set the fields for each variant, and assign the list to `out_test_cfgs`. The example replaces `sweep_case` with four tests, `sweep_case_0` through `sweep_case_3`.

```yaml
- name: sweep_case
  sweep:
    path: example_sweep.py
  model: my_design
  model_path: ../src/models.yaml
  testbench: tb_top
  reglvl: 2000
```

```python
out_test_cfgs = []
for i in range(4):
    cfg = test_cfg.copy()
    cfg.name = f"{test_cfg.name}_{i}"
    cfg.plusargs["SCENARIO"] = str(i)
    out_test_cfgs.append(cfg)
```

| Variable | Value |
|---|---|
| `test_cfg` | The original, immutable `TestConfig`. A copy may change any field except `reglvl`. |
| `root_cfg` | The project `RootConfig`, read-only. Reads and method calls work; setting or deleting an attribute raises `AttributeError`, which fails the hook. |
| `suite_dir` | Absolute directory containing `tests.yaml`. |
| `artifact_dir` | Artefact root for the incoming test name. |
| `out_test_cfgs` | Output list the script must assign. |
| `logger` | The rtl_buddy logger. |
| `__file__` | Absolute path of the hook. |

If the script raises, the source test is a setup failure and the remaining tests continue.
