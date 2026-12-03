---
description: Choose the process and cell libraries, size the core, and plan macros, pins, pads, and power for OpenROAD place-and-route.
---

# Configure a Floorplan

Set up the physical platform and decide where the cells, larger blocks, and pins can go. Start with the mapped netlist and `pnr.yaml` from [Place-and-Route](pnr.md#set-up-a-run-for-your-design). The platform in `root_config.yaml` supplies the process rules and libraries. The run's `floorplan:` describes the specific block.

## Configure the physical platform

A run picks its technology with `platform:`. A `cfg-pdks` entry supplies files and cell names; a `cfg-pnr-platforms` entry selects a PDK, its corners and per-platform settings. P&R reads these PDK keys beyond synthesis's:

| PDK key | Use |
| --- | --- |
| `tie-hi`, `tie-lo`, `fill-cells`, `pin-layers` | Tie cells, fillers, horizontal and vertical pin layers. `pin-layers` is required unless the run has a [pad ring](#place-a-pad-ring): `place_pins` has no default. |
| `cell-gds`, `klayout-tech`, `klayout-props`, `klayout-layer-map` | Cell layouts, KLayout technology and colours, and the LEF/DEF layer map, for stream-out. |
| `pad-ring` | Pad sites, corner, pad fill and bond pins, for a run's [pad ring](#place-a-pad-ring). |
| `seal-ring`, `metal-fill` | KLayout scripts run on the streamed GDS; see [Stream out GDS and PNG](pnr.md#stream-out-gds-and-png). |
| `pdn-config` | Tcl declaring the power grid, without a `pdngen` call. Unset means no grid. |
| `rcx-rules` | OpenRCX rules, enabling extraction, `<top>.routed.spef` and post-route repair. `LayerCount` must match the LEF. |
| `layer-rc-tcl` | `set_layer_rc` and `set_wire_rc` lines, sourced after `read_sdc`. See [Set wire RC](pnr-timing.md#set-wire-rc). |
| `platform-tcl` | Sourced before the first Liberty read, for lines such as `suppress_message`. |
| `tracks-tcl` | Replaces the bare `make_tracks` after floorplan initialisation. |
| `tapcell-tcl` | Inserts taps and endcaps after macro placement, before the grid. Unset runs `cut_rows`, cutting rows 2 µm around each macro. |
| `dont-use-cells` | Cells no step may choose; synthesis reads it too. |
| `placement.*` | Placement defaults; platforms and runs override them. |

The four Tcl keys match ORFS's `PLATFORM_TCL`, `SET_RC_TCL`, `MAKE_TRACKS` and `TAPCELL_TCL`. They are sourced as written, so a file copied from ORFS must not read ORFS environment variables. A missing file fails setup.

`dont-use-cells` takes one name or glob per entry, with `*` and `?` only. A platform's list adds to its PDK's, for its own flow only. After routing, each instance of an excluded cell prints `RB-DONT-USE-VIOLATION: <instance> <master> <pattern>` and fails the run.

## PDK setup notes

- Nangate45 has no `pdn-config`, so its runs have no power grid. Set `pin-layers`, for example `metal3` and `metal2`. For extraction, use ORFS's `flow/platforms/nangate45/rcx_patterns.rules`.
- The template's `sky130hd` entry is a worked example: `pin-layers` `met3` and `met2`, `met*` routing layers, a `pdn-config`, `placement.density: 0.60`, a `dont-use-cells` list for the probe and `lpflow` cells, a `cts-buffer` list, and ORFS's `sky130hs/rcx_patterns.rules`. On sky130hd, set `port-buffer` for hardened blocks.
- For ASAP7:
  - Set the four Tcl keys to ORFS's `liberty_suppressions.tcl`, `setRC.tcl`, `openRoad/make_tracks.tcl`, and a copy of `openRoad/tapcell.tcl` with `TAP_CELL_NAME` and `MACRO_ROWS_HALO_X` / `_Y` filled in.
  - List each corner's split Liberty files under that corner.
  - List each threshold-voltage flavour's cell LEF (`asap7sc7p5t_28_R_1x_*.lef`, `..._L_...`) in `macro-lef`, a list read in order, and macro LEFs in `lef-paths`. In a Tcl hook, `$MACRO_LEF` names only the first.
  - Give `fill-cells` each flavour's fillers, or fill insertion fails with `DPL-0050`.
  - ORFS uses `routing-layer-adjustment: 0.25`.

## Shape the floorplan

The floorplan sets the die and core and keeps cells out of chosen areas.

- `floorplan.utilization` (no default), `aspect` (default 1.0) and `core-margin` (default 1.0 µm) size the die from the netlist's cell area.
- `die-area` and `core-area`, set together as `[x0, y0, x1, y1]` µm, fix it exactly and exclude those three.
- `core-cutouts` carves rectangles out of the core for an L- or T-shaped core. They block cells, rows, taps and macros, not routing; the die stays rectangular. Lower `utilization` to leave room for them.

`floorplan.blockages` keep standard cells out of rectangles (die µm) and need OpenROAD 26Q1:

```yaml
    floorplan:
      blockages:
        - rect: [10, 10, 130, 60]                 # hard: no cells, rows cut
        - rect: [400, 300, 520, 420]
          type: partial                            # global placement caps density here
          max-density: 0.4
        - rect: [200, 50, 260, 120]
          type: soft                               # global placement only; repair may use it
          lifetime: global-placement               # removed after global placement
```

- `lifetime: global-placement` makes any type a screen for global placement alone: no rows are cut, macro placement ignores it, and no checkpoint holds it.
- A macro overlapping a `hard` blockage or core cut-out fails the run, naming the macro, the region and the fixes: a `floorplan.macros` location, a larger `placement.macro-channel`, or moving the blockage. rb checks after macro placement, and again at the end of the floorplan when an `after-pdn`, `after-pins` or `stage-end` hook is set.
- RTL-MP treats every blockage as an obstacle and stops with `MPL-0065` or `MPL-0040` when it finds no clear placement. rb checks only `hard` blockages and cut-outs.

## Place macros

Hard macros (SRAMs, hardened blocks) are placed before the power grid by OpenROAD's RTL-MP (`rtl_macro_placer`), as in ORFS. It needs OpenROAD 26Q4 or newer; on an older one a run with macros stops at macro placement saying so.

- RTL-MP places by connectivity and may mirror a macro. It reports to `rtlmp/`, and `pnr.log` has one `placed` line per macro.
- rb passes ORFS's arguments: `placement.density` as `-target_util`, and `placement.macro-channel` as `-min_channel_size`, the minimum channel in µm between macros and from the core edge. RTL-MP trims each channel to the pins along it unless `placement.macro-pin-aware-channels: false`.
- ORFS sets a channel on every platform, such as `[80, 80]` on sky130hd. rb sets none unless configured, and RTL-MP's own channels can leave none. Set one when the grid fails with `PDN-0179` or global routing with `GRT-0116`.
- To place macros yourself, locate them with `floorplan.macros` or place them in a [`macro-placement` hook](pnr-runs.md#run-tcl-hooks), which replaces RTL-MP. Either way, no macro may overlap a core cut-out or [`hard` blockage](#shape-the-floorplan).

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
- A `location` must match one macro and keep it clear of other fixed macros. A macro inside the core is snapped to the site and row grid. One wholly outside the core, such as a marker cell beside a [pad ring](#place-a-pad-ring), stays where it is put and must be inside the die. A macro that straddles the core edge is an error. RTL-MP places the rest around the located macros, and does not run when every macro is located.
- An `orientation` needs a `location`, since RTL-MP orients the macros it places, unless a `macro-placement` hook places them.
- A pattern that matches nothing fails the run.
- A turned macro (`R90`, `R270`, `MXR90`, `MYR90`) turns its pins and power pins. Give the `pdn-config` a macro grid for that orientation, or `pdngen` fails with `PDN-0233`. `placement.rotated-macro-footprint` works around OpenROAD's legalizer for turned macros ([Known Issues](../known-issues.md#openroads-legalizer-blocks-a-rotated-macros-unrotated-footprint)).
- `floorplan.macros-file` takes a floorplanner's YAML or JSON list of the same entries. `macro-snap: false` keeps exact coordinates.

## Place IO pins

`floorplan.pins` places IO pins by port name or glob:

```yaml
    floorplan:
      pins:
        - {names: [req_*, clk], side: left}
        - {names: rsp_*, side: right, start: 10, end: 80}   # die µm along the edge
        - {names: pwdata, side: top, group: true, order: true}
        - {names: irq, location: [0, 42.5], layer: met3, size: [0.3, 0.6]}
```

- A `location` places one exact pin, moved onto the nearest die edge and routing track; `pin-snap: false` keeps its centre.
- Exact pins go first, and side and group rules skip them. When every signal port has an exact pin, `place_pins` is skipped.
- A name that matches no port fails the run.
- `pins-file` takes a planner's YAML or JSON list of exact pins and `floorplan.pins` entries.
- `pins-complete: true` fails the run (`fail_stage: pins_complete`) when a signal port has no entry, more than one exact pin, or no exact pin and several side or group rules.
- After routing, located macros, pads and exact pins are compared with the routed DEF; a moved one fails with `fail_stage: routed_check`.

For other pin Tcl, such as `-mirrored_pins` or `exclude_io_pin_region`, set `pin-constraints: pins.tcl` on the run; it is sourced just before pin placement. Do not constrain a port with an exact pin there (`PPL-0107`). Pin commands do not belong in the SDC, which is read before the die exists.

## Place a pad ring

A chip's IO goes through pads around the die edge. `floorplan.pad-ring` lists the pad instances along each edge, and the PDK's `pad-ring` entry says how to place them:

```yaml
    floorplan:
      die-area: [0, 0, 1936, 2531]
      core-area: [442, 442, 1494, 2089]
      pad-ring:
        south: [clk_pad, rst_n_pad, "dvss_pads[0].pad", "bidir[0].pad"]
        east: ["bidir[1].pad", "bidir[2].pad"]
        north: ["analog[0].pad", "dvdd_pads[0].pad"]
        west: ["inputs[0].pad"]
```

- Each edge lists its pads in order of increasing x (south, north) or y (east, west), named as the netlist names them, without backslashes. A pad is an instance whose LEF class is `PAD`.
- Every pad of the netlist is listed exactly once. A name listed twice fails at load; a pad left out, or a name that is no pad, fails the floorplan.
- The pads of an edge are spread evenly between the corners. The gap between two pads is the free length's even share, one gap more than pads, rounded down to the PDK's `spacing-step`; the two ends take what is left, which must be a whole number of IO sites.
- After the pads, the PDK's corner cell fills each corner and its pad fill cells close the gaps.
- The pads' bond pins become the top-level ports, so the run places no IO pins and buffers no ports. `floorplan.pins`, `pins-file`, `pins-complete`, `pin-constraints`, `buffer-ports` and `harden` are errors with a pad ring, and the run needs `die-area` and `core-area`.
- After routing, each pad is compared with the routed DEF like a located macro.

The PDK entry:

```yaml
    pad-ring:
      io-site: GF_IO_Site
      corner-site: GF_COR_Site
      fake-sites:                        # sites the pad LEFs name and the tech LEF lacks
        GF_IO_Site: [0.1, 355]
        GF_COR_Site: [355, 355]
      corner: gf180mcu_fd_io__cor
      fill-cells: [gf180mcu_fd_io__fill10, gf180mcu_fd_io__fill5, gf180mcu_fd_io__fill1]
      bond-terminals: [gf180mcu_fd_io__bi_24t/PAD, gf180mcu_fd_io__dvdd/DVDD]
      edge-spacing: 26                   # µm from the die edge to the pads
      spacing-step: 1                    # µm; unset means the IO site width
```

The flow places the pads after the floorplan, with OpenROAD's ICeWall (`make_io_sites`, `place_pad`, `place_corners`, `place_io_fill`). After reading the power grid's rules and before building the grid, it applies the grid's global connections, connects the ring by abutment, and makes each `bond-terminals` pin the terminal of its net; a supply net's terminal becomes a supply port. Without a `pdn-config` this step runs where `place_pins` would.

The pads' supply pins must be on nets before then. The `pdn-config`'s `add_global_connection` rules cover pad, corner and fill cells like any other, so name the pads' supply pins there. A pad supply that is a net of its own, such as an IO supply kept apart from the core's, gets its rule with `-power` or `-ground`, stays out of `set_voltage_domain`, and so stays out of the core grid. Its supply pad's bond pin gives it a port, which `<top>.routed.pwr.v` declares with the core supplies. A core ring with `-connect_to_pads` reaches the core supply pins of the pads.

## Plan the power grid

The PDK's `pdn-config` declares the grid for every run. A run can replace it with `pdn-config:` (another Tcl file), or replace its core grid with `pdn:` in YAML. `pdn:` keeps the `pdn-config`'s global connections, voltage domains and macro grids, so it still needs one.

```yaml
    pdn:
      ring: {layers: [met5, met4], width: 1.6, spacing: 1.7, offset: 2}
      stripes:
        - {layer: met1, width: 0.48, followpins: true}
        - {layer: met4, width: 1.6, pitch: 20, offset: 5}
        - {layer: met5, width: 1.6, pitch: 20, offset: 5}
```

- Each stripe layer connects to the next unless `connect: [[met1, met4], ...]` lists the pairs.
- A ring must fit between core and die. Only one always-on power domain is supported.
- The PDK's global connections are applied again at the end of every stage, so cells added after `pdngen` get supply connections.

A macro grid with a `-halo` needs the rows cut at least that far around each macro, or `pdngen` fails with `PDN-0008` where a halo reaches a row the macro does not sit on. The tap-cell step cuts them after macro placement. Without a `tapcell-tcl` it runs `cut_rows` with 2 µm, as ORFS does, which suits ORFS's 2 µm halos.

For a wider halo, cut the rows in the PDK's `tapcell-tcl`, for example `cut_rows -halo_width_x 5 -halo_width_y 5` before `tapcell`. Shrinking the halo instead can leave core straps ending next to the macro, blocking its pin escapes.

## Probe a floorplan

`mode: probe` checks quickly whether a floorplan places and routes.

- It skips setup and hold repair (floorplan, post-CTS and global-route) and the antenna repair after global route, stops after global route, and writes the `global_route` checkpoint.
- It passes with `routed: false`, the global-route overflow, and timing on the global-route estimate.
- `xfail:` does not apply, and a `closure` run cannot resume from its checkpoints.
- It publishes no abstract, so `harden: true` with `mode: probe` fails to load.
