## Declare verification coverage

In `tests.yaml`, put the IDs a test is meant to check under `covers`.

```yaml
tests:
  - name: basic
    model: my_block
    model_path: ../../design/my_block/models.yaml
    testbench: tb_top
    covers: [MYBLK-COV-01, MYBLK-COV-02]
```

In `fpv.yaml`, use the same field on a proof. Declare the item ID in the spec first, such as `MYBLK-COV-03` for the safety property in this example.

```yaml
verifications:
  - name: my_block_safety
    model: my_block
    model_path: ../../design/my_block/models.yaml
    tool: sby
    mode: prove
    covers: [MYBLK-COV-03]
```

Several verifications may cover one item, and one verification may cover several items. Formal suites are found through the project-root `fpv_regression.yaml`.
