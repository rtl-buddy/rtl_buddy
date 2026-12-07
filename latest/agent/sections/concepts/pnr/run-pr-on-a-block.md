## Run P&R on a block

Try the template's ALU subsystem. Follow the Features Tour's [mapped synthesis example](https://rtl-buddy.github.io/rtl_buddy/latest/tour/#synthesize) to fetch Nangate45 and build the netlist. Put OpenROAD 25Q1 or newer on `PATH` or name it in `cfg-pnr-tools`. Use `uv run rb tool-check --explain openroad` to see what RTL Buddy can find.

From the template root, run:

```bash
uv run rb pnr demo_tiny_alu_subsys_pnr_nangate45 -c pnr/demo_tiny_alu_subsys/pnr.yaml -l 1000
```

Look for the verdict beside the run's name. Open `pnr/demo_tiny_alu_subsys/artefacts/demo_tiny_alu_subsys_pnr_nangate45/timing.rpt` to see how the design meets its timing constraints. If the run fails, read its description in the result table. If OpenROAD started, check `pnr.log` in the same directory for the tool error. [Interpret results](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#interpret-results) · [Fix a failed run](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#fix-a-failed-run)
