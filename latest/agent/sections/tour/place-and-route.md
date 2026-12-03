## Place and route

Use the netlist you just built to make a layout. [OpenROAD](https://rtl-buddy.github.io/rtl_buddy/latest/install/#external-tools-by-feature) arranges the cells, builds the clock network, and routes the wires.

```bash
uv run rb pnr demo_tiny_alu_subsys_pnr_nangate45 -c pnr/demo_tiny_alu_subsys/pnr.yaml -l 1000
```

The example passed with zero routing design-rule violations and positive setup and hold slack, so the reported timing met its constraints. The same row still reported one slew violation and 50 capacitance violations. Read the description as well as the verdict to see which checks still need attention. You can also [look at the routed layout](https://rtl-buddy.github.io/rtl_buddy/latest/gui-features/#look-at-the-routed-layout).
