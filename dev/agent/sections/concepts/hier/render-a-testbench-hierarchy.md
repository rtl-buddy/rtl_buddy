## Render a testbench hierarchy

Use `--view tb` to see the testbench around the design under test (DUT). From the test suite directory, give it a test name from `tests.yaml`.

```bash
rb hier basic_traffic --view tb
```

The test supplies the DUT model and testbench top. Tests with the same `(model, testbench)` reuse one generated hierarchy artefact.
