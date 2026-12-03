---
description: Enable SystemVerilog assertions in Verilator simulation, interpret assertion failures, and collect cover-property hits.
---

# Assertion-based verification in simulation

Use assertions to check rules during simulation, such as whether a request receives an acknowledgement. Set `assertions: true` on a test to count assertion failures in the result. With Verilator, this also turns on assertion checking in the build.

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

Verilator supports immediate assertions, common synchronous concurrent assertions, cover properties, and some sequence operators, but not the full IEEE 1800 assertion language. Check the [Verilator language support](https://verilator.org/guide/latest/languages.html) for your version before using `disable iff`, local property variables, or advanced sequence operators. If Verilator cannot compile the properties, use [`rb fpv`](fpv.md) with the slang frontend, or a simulator with the needed SVA support.

## Interpret assertion results

When any selected test enables assertions, `rb test` and `rb regression` add an **Assertions** column. It is omitted otherwise.

```text
Test           Result   Description                    Assertions
smoke_with_sva PASS     test passed                    0 fired
sva_violation  FAIL     1 SVA assertion failure(s) …   1 fired
```

- `0 fired`: assertions were enabled and no failure was recorded.
- `N fired`: the test is forced to FAIL, even if the testbench reported PASS first.

If the result reports a failure, look in `test.log` and `test.err` in the test's artefact directory. For Verilator, look for `Assertion failed`, sometimes after a simulation timestamp.

```text
[500] %Error: tb_top.sv:32: Assertion failed in top.dut: 'assert' failed.
```

For xezim, see [Choose a backend](simulators.md#choose-a-backend) for the error format that the assertion count uses.

## Collect cover-property hits

`assertions: true` also enables Verilator user coverage, so labeled `cover property` hits appear in each run's `coverage.dat`. Merge or report them with the normal coverage flags:

```bash
rb -M cov test smoke_with_sva --coverage-merge
```

Under `--machine`, cover points are reported by name per test and summed over the run. See [Coverage](coverage.md#inspect-cover-property-hits).

Simulation checks only the stimulus that ran. When a property needs a bounded proof over all modeled behavior, use [Formal Property Verification](fpv.md).
