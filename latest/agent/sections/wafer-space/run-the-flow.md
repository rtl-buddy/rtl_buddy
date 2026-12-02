## Run the flow

Each run is named `demo_wafer_space_chip_<slot>_<set>`, and synthesis, P&R and sign-off use the same name. For the `0p5x0p5` slot and the `5v` set:

```bash
run=demo_wafer_space_chip_0p5x0p5_5v
uv run rb synth $run -c synth/demo_wafer_space_chip/synth.yaml
uv run rb pnr $run -c pnr/demo_wafer_space_chip/pnr.yaml -l 1000 --gds
export WS_PRECHECK=/path/to/gf180mcu-precheck
(cd signoff/demo_wafer_space_chip && uv run rb signoff $run -l 1000 --dispatch slurm)
(cd verif/demo_wafer_space_chip && uv run rb test counter_0p5x0p5_5v_rtl counter_0p5x0p5_5v_gl)
```

| Step | What it does | Read more |
| --- | --- | --- |
| `rb synth` | Maps the chip, pads and SRAM included, to the set's standard cells. The run flattens the design, so the core's constant outputs reach the pads as constants that P&R ties off; see [Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#openroad-drops-constant-assigns-inside-submodules). | [Synthesis](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/synthesis/) |
| `rb pnr --gds` | Places the pad ring, the ID cells and SRAMs at fixed locations, builds the power grid, places, routes and repairs the core, then streams out the GDS and adds the seal ring and metal fill. | [Place a pad ring](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#place-a-pad-ring), [Stream out GDS and PNG](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#stream-out-gds-and-png) |
| `rb signoff` | Runs the PDK's KLayout DRC, antenna and density decks, Magic DRC, LVS of the whole chip, and wafer.space's precheck with and without `--cob`. `--dispatch slurm` runs each check as its own job. | [Sign-off](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/signoff/) |
| `rb test` | Runs wafer.space's counter test, ported to cocotb, on the RTL and on the routed netlist with the PDK's cell models. | [Simulate a gate-level netlist](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/tests/#simulate-a-gate-level-netlist) |

For the example chip, P&R takes a few minutes. The precheck takes about 30 minutes on `0p5x0p5` and about two hours on `1x1`.
