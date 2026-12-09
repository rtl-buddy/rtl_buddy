## Lint clock-domain crossings

The larger example puts the processor interface and the ALU on separate clocks. Use clock-domain crossing (CDC) lint to see where signals cross between those clocks and which crossings break the rules. The template installs the CDC checker when you sync the environment. One analysis, `demo_cdc_mem_macro_lint`, treats a memory as a blackbox and needs the template’s [Yosys slang plugin](https://github.com/rtl-buddy/rtl-buddy-project-template/tree/main/tools/yosys-slang). Without the plugin that row reports `FAIL` and the other four still run.

```bash
uv run rb cdc-regression -c lint/cdc/cdc_regression.yaml
```

The `demo_tiny_alu_subsys_lint` row reports eleven crossings, zero violations, and two findings suppressed by the project’s waivers. Open that run’s `cdc.json` to see where each crossing starts and ends. A [block diagram](https://rtl-buddy.github.io/rtl_buddy/latest/gui-features/#draw-the-hierarchy) shows the paths between the two clock domains. [Clock-domain crossing lint](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/cdc/)
