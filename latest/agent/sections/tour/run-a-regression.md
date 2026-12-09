## Run a regression

A regression runs tests from several suites and puts their results in one table. This example runs the template’s basic checks. The `basic_sc` test also needs [a SystemC installation and Verilator with SystemC support](https://github.com/rtl-buddy/rtl-buddy-project-template/tree/main/verif/demo_tiny_alu_sc#prerequisites). Set `SYSTEMC_HOME` to that installation before you run the regression. Without it the run stops at `basic_sc` with a `could not resolve home` error and prints no results table.

```bash
uv run rb regression -c regression.yaml
```

Here are a few rows from the regression. `SKIP` means the test is outside the selected level. Add `-l 1000` to include the larger examples after setting up their tools. [Regressions](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/regressions/)

| Suite | Test | Result |
| --- | --- | --- |
| `verif/ip_async_fifo/tests.yaml` | `smoke` | `PASS` |
| `verif/demo_tiny_alu/tests.yaml` | `basic` | `PASS` |
| `verif/demo_tiny_alu_sc/tests.yaml` | `basic_sc` | `PASS` |
| `verif/demo_tiny_alu_cocotb/tests.yaml` | `cocotb_random` | `SKIP` |
