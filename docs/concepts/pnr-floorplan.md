---
description: Choose the process and cell libraries, size the core, and plan macros, pins, pads, and power for OpenROAD place-and-route.
---

# Configure a Floorplan

Set up the physical platform and decide where the cells, larger blocks, and pins can go. Start with the mapped netlist and `pnr.yaml` from [Place-and-Route](pnr.md#set-up-a-run-for-your-design). The platform in `root_config.yaml` supplies the process rules and libraries. The run's `floorplan:` describes the specific block.

## Configure the physical platform

A run's `platform:` names a `cfg-pnr-platforms` entry that selects the PDK, timing corners, and layout settings. Add the physical library files and cell names to `cfg-pdks` in `root_config.yaml`. Set both `pin-layers` unless you use a [pad ring](#place-a-pad-ring). Add `rcx-rules` for extracted parasitics and post-route repair. Match its `LayerCount` to the LEF. [Technology and platform keys](../reference/yaml.md#synthesis-and-physical-design-tools)

The four Tcl keys match ORFS's `PLATFORM_TCL`, `SET_RC_TCL`, `MAKE_TRACKS` and `TAPCELL_TCL`. They are sourced as written, so a file copied from ORFS must not read ORFS environment variables. A missing file fails setup.

`dont-use-cells` takes one name or glob per entry, with `*` and `?` only. A platform's list adds to its PDK's, for its own flow only. After routing, each instance of an excluded cell prints `RB-DONT-USE-VIOLATION: <instance> <master> <pattern>` and fails the run.

## PDK setup notes

- Nangate45 has no `pdn-config`, so its runs have no power grid. Set `pin-layers`, for example `metal3` and `metal2`. For extraction, use ORFS's `flow/platforms/nangate45/rcx_patterns.rules`.
- For sky130hd, use the template's `root_config.yaml` as a starting point. It configures wire RC, power and extraction. Set `port-buffer` when [hardening blocks](pnr-hierarchy.md#harden-a-block).
- For ASAP7:
  - Set the four Tcl keys to ORFS's `liberty_suppressions.tcl`, `setRC.tcl`, `openRoad/make_tracks.tcl`, and a copy of `openRoad/tapcell.tcl` with `TAP_CELL_NAME` and `MACRO_ROWS_HALO_X` / `_Y` filled in.
  - List each corner's split Liberty files under that corner.
  - List each threshold-voltage flavour's cell LEF (`asap7sc7p5t_28_R_1x_*.lef`, `..._L_...`) in `macro-lef`, a list read in order, and macro LEFs in `lef-paths`. In a Tcl hook, `$MACRO_LEF` names only the first.
  - Give `fill-cells` each flavour's fillers, or fill insertion fails with `DPL-0050`.
  - ORFS uses `routing-layer-adjustment: 0.25`.

## Shape the floorplan

The floorplan sets the die and core and keeps cells out of chosen areas.

- `floorplan.utilization` (no default), `aspect` (default 1.0) and `core-margin` (default 1.0 µm) size the die from the netlist's cell area.
- Set `die-area` and `core-area` together as `[x0, y0, x1, y1]` in µm, or give either one an [outline](#build-a-rectilinear-block). Omit `utilization`, `aspect`, and `core-margin` with explicit areas.
- Use `core-cutouts` to keep cells, rows, taps, and macros out of rectangles inside the core. Routing can cross them. The die keeps its shape. Lower `utilization` to leave room for the cut-outs when sizing by cell area.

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

## Build a rectilinear block

Use a rectilinear outline, such as an L, to leave room for a neighbouring block. In the run's `pnr.yaml`, list the die and core vertices in µm. This example places `dout[0]` on the notch's vertical edge.

```yaml
    floorplan:
      die-area:  [[0, 0], [25.92, 0], [25.92, 10.8], [12.96, 10.8], [12.96, 21.6], [0, 21.6]]
      core-area: [[1.08, 1.08], [24.84, 1.08], [24.84, 9.72], [11.88, 9.72], [11.88, 20.52], [1.08, 20.52]]
      pins:
        - {names: "dout[0]", location: [12.96, 15.0]}
```

- List vertices in clockwise or counterclockwise order from any corner. Edges must be horizontal or vertical and cannot cross. A four-vertex outline loads as a rectangle. You can mix an outline with a rectangle.
- Set `core-area` within the die. The core can share an inner edge with the die or be inset from it. OpenROAD builds rows on the site and row grid, and RTL Buddy checks the core those rows form. Put `core-area` on that grid to match the requested outline to the rows.
- Rows, taps, endcaps, tracks, and the power grid follow the core outline. A `pdn.ring` must fit the narrowest core-to-die gap. RTL Buddy checks the requested outlines at load and the built core after floorplan initialisation.
- In final and stage reports, use the `rb: core outline area ... utilization ...` line to read utilization for the built core. OpenROAD's `report_design_area` uses the bounding box.

See [Place IO pins](#place-io-pins) for outline edges and [Use a rectilinear block in a parent](pnr-hierarchy.md#use-a-rectilinear-block-in-a-parent) if you plan to harden the block.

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
- A `location` must match one macro and keep it clear of other fixed macros. A macro inside the core is snapped to the site and row grid. On a rectangular floorplan, a macro can sit wholly outside the core but inside the die, such as a marker cell beside a [pad ring](#place-a-pad-ring). It stays where you put it. A macro that straddles the core edge is an error. RTL-MP places the rest around the located macros, and does not run when every macro is located.
- On a [rectilinear floorplan](#build-a-rectilinear-block), a located macro must fit the built core outline. After macro placement the flow checks every macro. For a block hardened on an outline die, the check uses its [LEF footprint](pnr-hierarchy.md#use-a-rectilinear-block-in-a-parent) when available.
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

On an [outline die](#build-a-rectilinear-block), give pins exact `location` entries, including for inner edges. With no `layer`, the pin uses the layer for the nearest outline edge. A supplied `layer` must run across that edge. If edges are equally near, a vertical edge wins, then the lower edge coordinate, then the lower span.

The default `pin-snap: true` puts the pin's outer side on the edge. It uses the nearest track where the pin fits, with both ends on the manufacturing grid. The manufacturing grid takes precedence if the two disagree. If the pin cannot fit, move it to a longer edge or reduce its `size`. Check clearance from power-grid shapes yourself. Set `pin-snap: false` to keep the requested centre.

Use `group: true` without `side` to group pins on an outline die. `side` rules fail to load, and OpenROAD's `set_io_pin_constraint -region` cannot constrain that die in `pin-constraints`. A rectangular die with an outline core supports side rules and OpenROAD's usual pin snapping.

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
- Set rectangular `die-area` and `core-area` for a pad ring. The pads' bond pins become the top-level ports. `floorplan.pins`, `pins-file`, `pins-complete`, `pin-constraints`, `buffer-ports` and `harden` are errors with a pad ring.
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
