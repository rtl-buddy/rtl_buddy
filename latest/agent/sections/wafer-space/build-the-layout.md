## Build the layout

```bash
uv run rb synth "$run" -c "synth/$chip/synth.yaml"
uv run rb pnr "$run" -c "pnr/$chip/pnr.yaml" -l 1000 --gds
```

Synthesis maps the counter logic to standard cells. The pads and SRAMs already have physical layouts. In `pnr.yaml`, the slot determines how much room the core has and which pads go on each edge. Place-and-route builds that pad ring, places the SRAMs and ID cells, connects power, and routes the signals. The final step adds the protective seal ring and the metal fill needed to meet density rules. [Pad placement and GDS output](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#place-a-pad-ring)

Look for `chip_top.gds` in `pnr/demo_wafer_space_chip/artefacts/demo_wafer_space_chip_0p5x0p5_5v/`. The same directory holds `chip_top.routed.pwr.v`, the Verilog netlist with power connections. Test that netlist through the same pads and expect the same count.

```bash
uv run rb test counter_0p5x0p5_5v_gl -c "verif/$chip/tests.yaml"
```
