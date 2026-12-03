## Synthesize

Synthesis turns the RTL into a netlist made of logic cells. With [Yosys installed](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/synthesis/#install-the-tools), download the Nangate45 library for the example, then build the netlist that the layout step will use.

```bash
./synth/demo_tiny_alu_subsys/download_pdk.sh
uv run rb synth demo_tiny_alu_subsys_synth_nangate45 -c synth/demo_tiny_alu_subsys/synth.yaml
```

The example run passed and reported 3,879 cells and 8,345.48 µm² of cell area. You can find the netlist and reports in `synth/demo_tiny_alu_subsys/artefacts/demo_tiny_alu_subsys_synth_nangate45/`. [Synthesis](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/synthesis/)
