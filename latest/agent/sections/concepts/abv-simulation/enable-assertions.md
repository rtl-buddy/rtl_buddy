## Enable assertions

In the suite's `tests.yaml`, set `assertions: true` on the tests whose results should include assertion counts.

```yaml
tests:
  - name: smoke_with_sva
    model: my_design
    model_path: ../src/models.yaml
    testbench: tb_top
    assertions: true
```

For Verilator, RTL Buddy adds `--assert` and `--coverage-user` unless the builder options already include them. xezim already checks assertions, so this setting counts failures without adding build flags. RTL Buddy logs `compile.assertions_not_verilator` at WARNING when the setting cannot enable assertions on another simulator.

Verilator supports immediate assertions, common synchronous concurrent assertions, cover properties, and some sequence operators, but not the full IEEE 1800 assertion language. Check the [Verilator language support](https://verilator.org/guide/latest/languages.html) for your version before using `disable iff`, local property variables, or advanced sequence operators. If Verilator cannot compile the properties, use [`rb fpv`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/fpv/) with the slang frontend, or a simulator with the needed SVA support.
