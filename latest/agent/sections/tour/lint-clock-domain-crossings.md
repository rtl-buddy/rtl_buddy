## Lint clock-domain crossings

The larger example puts the processor interface and the ALU on separate clocks. Use clock-domain crossing (CDC) lint to see where signals cross between those clocks and which crossings break the rules. The template installs the CDC checker when you sync the environment.

```bash
uv run rb cdc-regression -c lint/cdc/cdc_regression.yaml
```

The `demo_tiny_alu_subsys_lint` row reports ten crossings, zero violations, and two findings suppressed by the project’s waivers. Open that run’s `cdc.json` to see where each crossing starts and ends. A [block diagram](https://rtl-buddy.github.io/rtl_buddy/latest/gui-features/#draw-the-hierarchy) shows the paths between the two clock domains.
