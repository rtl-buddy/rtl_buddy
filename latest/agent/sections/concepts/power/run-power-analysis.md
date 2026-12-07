## Run power analysis

Run a static estimate on the template's ALU subsystem before making a layout or capturing a waveform. Start at the root of a [template project with its environment set up](https://rtl-buddy.github.io/rtl_buddy/latest/quickstart/#set-up-the-project). You need `curl` to fetch the Nangate45 cell library, [Yosys](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/synthesis/#install-the-tools) to map the design to that library, and [OpenROAD](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#install-openroad) to estimate power.

```bash
./synth/demo_tiny_alu_subsys/download_pdk.sh
uv run rb synth demo_tiny_alu_subsys_synth_nangate45 -c synth/demo_tiny_alu_subsys/synth.yaml
uv run rb power demo_tiny_alu_subsys_power_static -c power/demo_tiny_alu_subsys/power.yaml -l 1000
```

Look for `PASS` beside `demo_tiny_alu_subsys_power_static`, then open `power/demo_tiny_alu_subsys/artefacts/demo_tiny_alu_subsys_power_static/power.rpt` and find the `Total` row. If OpenROAD fails during power analysis, read `power.log` in that directory. If the power run reports a missing `synth_netlist.v`, check the synthesis result first.
