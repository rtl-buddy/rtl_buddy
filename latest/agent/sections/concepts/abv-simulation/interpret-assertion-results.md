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

For xezim, see [Choose a backend](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/simulators/#choose-a-backend) for the error format that the assertion count uses.
