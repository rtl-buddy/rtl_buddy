## Configure the physical platform

A run's `platform:` names a `cfg-pnr-platforms` entry that selects the PDK, timing corners, and layout settings. Add the physical library files and cell names to `cfg-pdks` in `root_config.yaml`. Set both `pin-layers` unless you use a [pad ring](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-floorplan/#place-a-pad-ring). Add `rcx-rules` for extracted parasitics and post-route repair. Match its `LayerCount` to the LEF. [Technology and platform keys](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#synthesis-and-physical-design-tools)

The four Tcl keys match ORFS's `PLATFORM_TCL`, `SET_RC_TCL`, `MAKE_TRACKS` and `TAPCELL_TCL`. They are sourced as written, so a file copied from ORFS must not read ORFS environment variables. A missing file fails setup.

`dont-use-cells` takes one name or glob per entry, with `*` and `?` only. A platform's list adds to its PDK's, for its own flow only. After routing, each instance of an excluded cell prints `RB-DONT-USE-VIOLATION: <instance> <master> <pattern>` and fails the run.
