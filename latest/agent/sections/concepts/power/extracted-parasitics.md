## Extracted parasitics

A `pnr` source reads the P&R run's extracted `<top>.routed.spef` when the PDK sets [`rcx-rules`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-floorplan/#configure-the-physical-platform). Otherwise it estimates parasitics from global routing with the wire RC the P&R run timed and repaired with, sourcing the PDK's [`layer-rc-tcl`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-timing/#set-wire-rc) first when set. A configured `layer-rc-tcl` or `platform-tcl` missing from disk fails the run at `setup`.

Power analysis reruns the P&R [`session` hooks](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-runs/#run-tcl-hooks) after setting wire RC and applying `dont-use-cells` and `keep-sizing-vt`. The hooks run from the P&R directory before reading or estimating parasitics. `$OUT_DIR` points to the power run and `$NETLIST` to the synthesis netlist. Power uses one SDC mode even when P&R used one per corner. Missing hooks fail at setup. The run fingerprints the hooks, P&R `inputs:`, and `layer-rc-tcl` when estimating.

Check the Parasitics column or the `parasitics` result field (`spef` or `estimated`). A `power.spef_rejected` warning means the run fell back to the estimate. The SPEF must come from the P&R run and be at least as recent as its `pnr.tcl`, which must contain `write_spef`. Rerun P&R to refresh those files before comparing estimates.

Extraction and the estimate can differ in either direction: switching power and slack move with the wire capacitance each one gives.
