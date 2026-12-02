## What done looks like

- `rb pnr` passes with `gds_status: complete`, `gds_seal_ring: added` and `gds_metal_fill: added`, and its `drt_antennas.rpt` has no `VIOLATED` line. The runs set `gds-mode: strict`, so a cell without layout or a failed seal ring or fill fails the run.
- `rb signoff` passes: no KLayout DRC, antenna or density violations, LVS clean, and both precheck runs exit 0. Magic DRC is advisory, as in wafer.space's own flow.
- The counter test passes on the RTL and on the routed netlist.

The GDS to submit is `pnr/demo_wafer_space_chip/artefacts/<run>/chip_top.gds`.
