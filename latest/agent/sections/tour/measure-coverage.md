## Measure coverage

Coverage shows which parts of the design your tests exercised. The template’s `cov` mode uses Verilator 5.054 or newer to collect branch coverage.

```bash
(
  cd verif/demo_tiny_alu &&
    uv run rb -M cov test basic ops_sweep flags random &&
    uv run rb cov summary
)
```

Start with the line-coverage column. In this run the tests exercised all 10 lines in the ALU file. The 75% total includes testbench code, which is also measured. [Coverage](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/coverage/)

| Scope | Lines exercised |
| --- | --- |
| All measured files | 41/55 (75%) |
| `demo_tiny_alu.sv` | 10/10 (100%) |
