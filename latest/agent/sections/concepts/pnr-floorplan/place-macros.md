## Place macros

Hard macros (SRAMs, hardened blocks) are placed before the power grid by OpenROAD's RTL-MP (`rtl_macro_placer`), as in ORFS. It needs OpenROAD 26Q4 or newer; on an older one a run with macros stops at macro placement saying so.

- RTL-MP places by connectivity and may mirror a macro. It reports to `rtlmp/`, and `pnr.log` has one `placed` line per macro.
- rb passes ORFS's arguments: `placement.density` as `-target_util`, and `placement.macro-channel` as `-min_channel_size`, the minimum channel in µm between macros and from the core edge. RTL-MP trims each channel to the pins along it unless `placement.macro-pin-aware-channels: false`.
- ORFS sets a channel on every platform, such as `[80, 80]` on sky130hd. rb sets none unless configured, and RTL-MP's own channels can leave none. Set one when the grid fails with `PDN-0179` or global routing with `GRT-0116`.
- To place macros yourself, locate them with `floorplan.macros` or place them in a [`macro-placement` hook](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-runs/#run-tcl-hooks), which replaces RTL-MP. Either way, no macro may overlap a core cut-out or [`hard` blockage](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-floorplan/#shape-the-floorplan).

`floorplan.macros` fixes, orients or haloes individual macros:

```yaml
    floorplan:
      macros:
        - instance: u_core/u_sram          # instance name or glob (* crosses /)
          location: [200, 290]             # lower-left corner after orientation, die µm
          orientation: MX
          halo: [3, 3]                     # replaces macro-cell-halo for this macro
        - instance: "*/u_rf*"
          halo: [2, 2]                     # every macro the glob matches
        - instance: "g_bank[*].u_ram"      # generate loop: brackets are literal
          halo: [2, 2]
```

- `instance` is the hierarchical instance name as the netlist spells it, such as `g_bank[0].u_ram` for a macro in a generate loop. Brackets are literal, and `*` and `?` are the only wildcards. OpenROAD stores that name as `g_bank\[0\].u_ram`, and that spelling also works.
- A pattern that matches nothing this way is tried as a Tcl glob on the stored name, where `[01]` is a character class, so plans written for earlier releases keep working.
- A `location` must match one macro and keep it clear of other fixed macros. A macro inside the core is snapped to the site and row grid. On a rectangular floorplan, a macro can sit wholly outside the core but inside the die, such as a marker cell beside a [pad ring](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-floorplan/#place-a-pad-ring). It stays where you put it. A macro that straddles the core edge is an error. RTL-MP places the rest around the located macros, and does not run when every macro is located.
- On a [rectilinear floorplan](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-floorplan/#build-a-rectilinear-block), a located macro must fit the built core outline. After macro placement the flow checks every macro. For a block hardened on an outline die, the check uses its [LEF footprint](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-hierarchy/#use-a-rectilinear-block-in-a-parent) when available.
- An `orientation` needs a `location`, since RTL-MP orients the macros it places, unless a `macro-placement` hook places them.
- A pattern that matches nothing fails the run.
- A turned macro (`R90`, `R270`, `MXR90`, `MYR90`) turns its pins and power pins. Give the `pdn-config` a macro grid for that orientation, or `pdngen` fails with `PDN-0233`. `placement.rotated-macro-footprint` works around OpenROAD's legalizer for turned macros ([Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#openroads-legalizer-blocks-a-rotated-macros-unrotated-footprint)).
- `floorplan.macros-file` takes a floorplanner's YAML or JSON list of the same entries. `macro-snap: false` keeps exact coordinates.
