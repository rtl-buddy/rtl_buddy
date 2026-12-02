## Make it your own design

Start from the example and keep its structure:

1. Replace the core in `design/demo_wafer_space_chip/` and keep `chip_top`, which wires the core to the pads. Change the pad counts per edge only within what the slot allows.
2. Keep the ID cells, marker and logo, and their locations in `pnr.yaml`: the precheck with `--cob` looks for them.
3. Update each run's `floorplan.pad-ring` when the pads change: every pad listed exactly once, in order along its edge.
4. Drop the runs for slots and sets you do not build, in `synth.yaml`, `pnr.yaml`, `signoff.yaml` and the test suite.
5. Rewrite the counter test for your core, and keep a gate-level model so the same test runs on the routed netlist.

The template's [`pnr/demo_wafer_space_chip/README.md`](https://github.com/rtl-buddy/rtl-buddy-project-template/blob/main/pnr/demo_wafer_space_chip/README.md) lists every file of the example and its attribution.
