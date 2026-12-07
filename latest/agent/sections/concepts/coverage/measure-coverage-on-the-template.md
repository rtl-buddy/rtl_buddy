## Measure coverage on the template

Start from the root of the project created in [Quick Start](https://rtl-buddy.github.io/rtl_buddy/latest/quickstart/). Use Verilator 5.054 or newer because the template's `cov` mode uses `--coverage-branch`. This command runs four arithmetic and logic unit (ALU) tests and reads the saved coverage report.

```bash
(
  cd verif/demo_tiny_alu &&
    uv run rb -M cov test basic ops_sweep flags random &&
    uv run rb cov summary
)
```

In the example report, compare the `Line` column for the whole run and for the ALU file. The `run` row includes the testbench and its shared code. The ALU itself hits all 10 of its line coverage points in this run. See [the coverage example in the Features Tour](https://rtl-buddy.github.io/rtl_buddy/latest/tour/#measure-coverage).

| Table | Row | Line |
| --- | --- | --- |
| Coverage — Totals | `run` | 41/55 (75%) |
| Coverage — Coldest Files | `design/demo_tiny_alu/demo_tiny_alu.sv` | 10/10 (100%) |

If the tests fail before the report appears, open `verif/demo_tiny_alu/rtl_buddy.log` for the first error.
