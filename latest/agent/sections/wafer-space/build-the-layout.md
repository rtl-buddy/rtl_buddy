## Build the layout

Put Yosys, OpenROAD, and KLayout on `PATH`. KLayout writes the final layout and runs the seal ring and fill scripts. Use a KLayout built with Ruby 3 so it can also run the GF180MCU design-rule checks below. [Tool installation](https://rtl-buddy.github.io/rtl_buddy/latest/install/#external-tools-by-feature)

```bash
uv run rb synth "$run" -c "synth/$chip/synth.yaml"
uv run rb pnr "$run" -c "pnr/$chip/pnr.yaml" -l 1000 --gds
```

Synthesis maps the counter logic to standard cells. The pads and SRAMs already have physical layouts. In `pnr.yaml`, the slot determines how much room the core has and which pads go on each edge. Place-and-route builds that pad ring, places the SRAMs and ID cells, connects power, and routes the signals. The final step adds the protective seal ring and the metal fill needed to meet density rules. [Pad placement and GDS output](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-floorplan/#place-a-pad-ring)

Look for a passing P&R result with `gds` in the Outputs column. Find `chip_top.gds` in `pnr/demo_wafer_space_chip/artefacts/demo_wafer_space_chip_0p5x0p5_5v/`. If layout export fails, start with `pnr.log` in the same directory. The directory also holds `chip_top.routed.pwr.v`, the Verilog netlist with power connections. Test that netlist through the same pads and expect the same count.

```bash
uv run rb test counter_0p5x0p5_5v_gl -c "verif/$chip/tests.yaml"
```
