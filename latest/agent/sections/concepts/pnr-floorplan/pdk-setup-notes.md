## PDK setup notes

- Nangate45 has no `pdn-config`, so its runs have no power grid. Set `pin-layers`, for example `metal3` and `metal2`. For extraction, use ORFS's `flow/platforms/nangate45/rcx_patterns.rules`.
- For sky130hd, use the template's `root_config.yaml` as a starting point. It configures wire RC, power and extraction. Set `port-buffer` when [hardening blocks](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-hierarchy/#harden-a-block).
- For ASAP7:
  - Set the four Tcl keys to ORFS's `liberty_suppressions.tcl`, `setRC.tcl`, `openRoad/make_tracks.tcl`, and a copy of `openRoad/tapcell.tcl` with `TAP_CELL_NAME` and `MACRO_ROWS_HALO_X` / `_Y` filled in.
  - List each corner's split Liberty files under that corner.
  - List each threshold-voltage flavour's cell LEF (`asap7sc7p5t_28_R_1x_*.lef`, `..._L_...`) in `macro-lef`, a list read in order, and macro LEFs in `lef-paths`. In a Tcl hook, `$MACRO_LEF` names only the first.
  - Give `fill-cells` each flavour's fillers, or fill insertion fails with `DPL-0050`.
  - ORFS uses `routing-layer-adjustment: 0.25`.
