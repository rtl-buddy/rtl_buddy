## Build the template design from two blocks

Start from the root of a [configured template project](https://rtl-buddy.github.io/rtl_buddy/latest/quickstart/#set-up-the-project) with `curl`, Yosys, OpenROAD 26Q4 or newer, and KLayout on `PATH`. The setup script downloads the sky130hd process kit and the OpenRAM macro used by the parent. The named runs below build the register block and compute block first, then build the top that uses them.

```bash
./synth/demo_tiny_alu_subsys_hier/download_pdk.sh
pnr_config=pnr/demo_tiny_alu_subsys_hier/pnr.yaml
uv run rb pnr demo_tiny_alu_subsys_sky130_csr_pnr -c "$pnr_config" -l 1000 --synth
uv run rb pnr demo_tiny_alu_subsys_sky130_compute_pnr -c "$pnr_config" -l 1000 --synth
uv run rb pnr demo_tiny_alu_subsys_sky130_asm_pnr -c "$pnr_config" -l 1000 --synth --gds
```

Look for `PASS` on both children before reading the assembly result. Each child's run directory under `pnr/demo_tiny_alu_subsys_hier/artefacts/` has an `abstract/` directory with its LEF, Liberty file, GDS, and `abstract.manifest.json`. The assembly run publishes `demo_tiny_alu_subsys_synth_top.gds` in its own run directory.

If the assembly fails, start with the result description. A missing or stale abstract can stop synthesis before OpenROAD starts, and the description names the child block. For errors from OpenROAD, such as a block power connection error, read the assembly run's `pnr.log`.
