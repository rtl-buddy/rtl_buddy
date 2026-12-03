---
description: Run OpenROAD place-and-route on a mapped netlist, read the timing and routing results, and export a layout.
hide_table_of_contents: true
---

# Place-and-Route

Use `rb pnr` to turn a synthesized netlist into a layout. OpenROAD makes room for cells, places them, builds the clock network, and routes the wires. Start with one block, then use the timing and routing reports to decide what to change before exporting GDS. [YAML reference](../reference/yaml.md#pnryaml)

## Run P&R on a block

Try the template's ALU subsystem. Follow the Features Tour's [mapped synthesis example](../tour.md#synthesize) to fetch Nangate45 and build the netlist. Put OpenROAD 25Q1 or newer on `PATH` or name it in `cfg-pnr-tools`. Use `uv run rb tool-check --explain openroad` to see what RTL Buddy can find.

From the template root, run:

```bash
uv run rb pnr demo_tiny_alu_subsys_pnr_nangate45 -c pnr/demo_tiny_alu_subsys/pnr.yaml -l 1000
```

Look for the verdict beside the run's name. Open `pnr/demo_tiny_alu_subsys/artefacts/demo_tiny_alu_subsys_pnr_nangate45/timing.rpt` to see how the design meets its timing constraints. If the run fails, read its description in the result table. If OpenROAD started, check `pnr.log` in the same directory for the tool error. [Interpret results](#interpret-results) · [Fix a failed run](#fix-a-failed-run)

## Choose your next P&R task

| If you want to | Open |
| --- | --- |
| Set the die size and plan macros, I/O, pads, and power | [Configure a Floorplan](pnr-floorplan.md) |
| Improve placement, set up timing corners, or fix routing | [Improve Placement, Timing, and Routing](pnr-timing.md) |
| Resume a run, submit stages to Slurm, or try layouts in parallel | [Manage Long P&R Runs](pnr-runs.md) |
| Route child blocks and use them in a parent layout | [Harden and Assemble Blocks](pnr-hierarchy.md) |

## Set up a run for your design

Start with a mapped netlist from `rb synth`. Add a P&R platform to `root_config.yaml`. It selects a process design kit (PDK), a timing corner, and layout settings such as the clock-tree buffer. The PDK gives OpenROAD the cell libraries, layer rules and layouts. The corner describes the process, voltage and temperature used for timing. The example assumes the `nangate45` PDK is already configured in `cfg-pdks`. [Configure the PDK](synthesis.md#configure-tools-and-the-pdk)

```yaml
cfg-pnr-platforms:
  - name: nangate45_typ
    pdk: nangate45
    corner: typ
    cts-buffer: BUF_X4
    routing-layers: {signal: metal2-metal8, clock: metal4-metal8}
```

Save the run in `pnr/alu/pnr.yaml`. This example expects `alu_synth` in `synth/alu/synth.yaml` and the block’s timing constraints in `synth/alu/alu.sdc`. Paths in the YAML are relative to `pnr.yaml`. The synthesis entry supplies the top module.

```yaml
rtl-buddy-filetype: pnr_config
runs:
  - name: alu_pnr
    desc: ALU at the typical corner
    synth: alu_synth
    synth-path: ../../synth/alu/synth.yaml
    constraints: ../../synth/alu/alu.sdc
    platform: nangate45_typ
    floorplan: {utilization: 0.55, aspect: 1.0, core-margin: 2.0}
```

From the project root, run:

```bash
rb pnr alu_pnr -c pnr/alu/pnr.yaml
```

Look for the verdict in the summary. Open `pnr/alu/artefacts/alu_pnr/timing.rpt` to see how the routed design meets its timing constraints. If the run fails, read `pnr.log` in the same directory. Copy out any outputs you want to retain before rerunning. A refused `--resume` stops before clearing them. [Fix a failed run](#fix-a-failed-run)

Use `--list` to see the runs in the suite. With no run name, `rb pnr` runs every entry whose `reglvl` is within `-l`, building hardened blocks before the runs that use them. Install KLayout before requesting GDS or PNG output. [Stream out GDS and PNG](#stream-out-gds-and-png)

An older OpenROAD runs with a warning. A build whose version has no leading release number, such as `HEAD-HASH-NOTFOUND`, skips the version check and cannot resume a run. [Run stages as separate sessions](pnr-runs.md#run-stages-as-separate-sessions)

## Interpret results

Start with `routed` to confirm the flow produced a completed route. Then check timing slack, which measures how much margin a path has against its timing constraint, and `drc_count`, the number of routing design-rule violations. The worst slack (WNS) describes the tightest path. When slack is negative the path missed timing. Total negative slack (TNS) sums the misses at failing endpoints.

| Verdict | When |
| --- | --- |
| `PASS` | OpenROAD ran the flow to its end and wrote its outputs. A `mode: probe` or `--stop-after` run passes at the stage it stops after, with `routed: false` and no routed outputs. |
| `FAIL` | OpenROAD exits non-zero, logs an `[ERROR ...]` line (except in a post-route repair session rb sets aside or a [hook](pnr-runs.md#run-tcl-hooks) that returns) or stops before the end of its flow, or a check fails. |
| `SKIP` | `-l` filters the run out, or `tool:` is not `openroad`. |

Check `routed` before treating a `PASS` as routed. A `PASS` does not mean the design meets timing or routes clean unless [signoff gates](pnr-timing.md#gate-signoff) are set. Judge the design on these fields:

| Field | Meaning |
| --- | --- |
| `wns_setup_ps`, `wns_hold_ps`, `tns_ps`, `tns_hold_ps` | Worst and total negative setup and hold slack. |
| `drc_count` | Violations left in `route.drc.rpt`; 0 is a clean route. |
| `max_slew_violation_count`, `max_capacitance_violation_count`, `max_fanout_violation_count` | Pins over a Liberty or SDC limit at any corner, listed in `electrical.rpt`. |
| `worst_path_startpoint`, `worst_path_endpoint`, `worst_path_levels`, `worst_path_resolved` | The worst setup path over all path groups at the setup-critical corner: its ends as RTL names, its combinational cells, and whether both ends resolved. See [below](pnr-timing.md#find-the-critical-path-and-loaded-nets-in-the-rtl). |
| `max_net_fanout` | Sink pins of the highest-fanout signal net, excluding clock, reset-tree and supply nets. |
| `latch_borrow_margin_ps`, `latch_borrow` | On a design with latches: the smallest margin of a latch data pin to its setup check, over every corner, which its setup slack of 0 does not show. See [below](pnr-timing.md#read-setup-slack-on-a-design-with-latches). |
| `clock_latency` | With [`clock-latency`](pnr-timing.md#report-clock-arrival-at-chosen-sinks): each group's late clock arrival at its sinks, per corner, against its target. |
| `cts_root_taps` | With [`cts-root-taps`](pnr-timing.md#forward-a-clock-with-a-root-tap): each pin CTS left on the root net, with that net. |
| `macro_pin_buffered_count`, `macro_pin_unmet_count` | With `placement.macro-pin-limits`: pins it buffered, and pins still over their limit less the margin on placement parasitics. |
| `area_um2` | Design area. |
| `routed_cell_count` | Instances of the finished design, with added tie, buffer and clock cells and without physical-only cells. Compare experiments on this. |
| `cell_count` | Instances of the input netlist (the summary's Cells column). |
| `physical_cell_count` | Tap, endcap, spacer and fill cells. |
| `worst_setup_corner`, `worst_hold_corner`, `corners` | Multi-corner: the corner behind each WNS, and each corner's four timing values. |
| `routed`, `mode`, `stopped_after`, `global_route_overflow` | `routed: false` is a run that stopped early; its numbers are that stage's estimate, with the overflow from `global_route` on. |
| `signoff` | Each [signoff gate's](pnr-timing.md#gate-signoff) values and verdict. |
| `post_route_repair` | [Post-route repair](pnr-timing.md#repair-timing-after-routing): `kept_round`, `rounds`, `repaired_rounds`, `stop`, `reason`, `passed_over_round`, and `electrical_round`, whose `unseen` lists the violators the kept electrical round's `repair_design` judged within limits on the placement estimate. |
| `openroad_threads` | Requested and effective [thread counts](pnr-runs.md#openroad-threads). |
| `gds_status`, `gds_missing_cells`, `gds_seal_ring`, `gds_metal_fill` | [Stream-out](#stream-out-gds-and-png) outcome; the last two are `added` or `failed` when the run asks for the step. |
| `checkpoint_dir`, `checkpoint_stages`, `last_step` | [Checkpoint](pnr-runs.md#keep-stage-checkpoints) location, the stages checkpointed (never a failed global route) and the last step reached. |
| `failed_global_route` | `<run-id>/global_route`, the checkpoint holding a failed global route, for `rb pnr-export --checkpoint`. |
| `allow_congestion` | `true` on a [diagnosis run](pnr-timing.md#tune-global-routing); `global_route_overflow` is then the final overflow. |

Times are picoseconds, converted from the Liberty `time_unit`. Final timing uses extracted parasitics when the PDK sets `rcx-rules`, else the global-route estimate. A field rb could not read is left out.

A passing run's description can carry these qualifiers:

| Qualifier | Meaning |
| --- | --- |
| `pnr.no_wire_rc` | Placement and CTS ran without [wire RC](pnr-timing.md#set-wire-rc). |
| `pnr.no_rows_skip_placement` | The top had no rows and nothing to place, so placement, CTS, the post-CTS and global-route repairs, antenna diode insertion and fill did not run. See [Assemble hardened blocks](pnr-hierarchy.md#assemble-hardened-blocks). |
| `electrical N max-slew, ... violator(s)` | Electrical violators remain. `fail-on-electrical: true` or `electrical` in `signoff.fail-on` fails such runs. |
| `post-route repair ...` | A repair round was passed over, or its failed session was set aside. |
| `post-route electrical round N kept`, `not kept`, `failed` | The [electrical round](pnr-timing.md#repair-electrical-violators-after-routing) ran. |
| `GDS incomplete: ...` | Cells without layout, in `preview` mode. |
| `stale block abstract(s) accepted: ...` | `--accept-stale` was used. |
| `global-route.allow-congestion (diagnosis only): global route overflow N` | Global route kept its [overflow](pnr-timing.md#tune-global-routing). |

## Inspect artefacts

| File in `artefacts/<run>/` | Contents |
| --- | --- |
| `pnr.log`, `pnr.tcl` | OpenROAD output, written live, and the generated flow script. |
| `<top>.def`, `<top>.routed.odb` | Routed design. `rb power` reads the ODB. |
| `<top>.routed.v`, `<top>.routed.sdc` | Netlist without supply ports or supply pin connections, and the primary corner's constraints, for STA and gate-level simulation. |
| `<top>.routed.pwr.v` | Powered netlist for LVS against `<top>.gds`: the top's supply ports, last and sorted by name, and every instance's supply pins (fill and tap cells too), connected by the `pdn-config` global connections. Staged and one-session runs write the same file. |
| `<top>.<corner>.routed.sdc` | Each corner's constraints on a [multi-corner platform](pnr-timing.md#sign-off-at-several-corners). |
| `<top>.routed.spef` | Extracted parasitics, with `rcx-rules`. |
| `timing.rpt`, `electrical.rpt` | Worst paths and electrical violators, all corners. |
| `worst_paths.rpt`, `fanout.rpt` | [Worst path per group and highest-fanout nets](pnr-timing.md#find-the-critical-path-and-loaded-nets-in-the-rtl), with RTL names. |
| `latch_borrow.rpt` | On a design with latches, each latch data pin's setup check per corner, with its time borrowing. |
| `route.drc.rpt`, `route.maze.log` | Detailed-route DRCs and router log. |
| `grt_antennas.rpt`, `drt_antennas.rpt` | Antenna violations left after the antenna repairs after global and detailed route; with `post-route-repair`, the kept round's. |
| `congestion.rpt`, `congestion-<i>.rpt` | Overflowing global-route tiles, only when global routing overflows; loads in the OpenROAD GUI's DRC viewer. The `-<i>` files are iteration `i`, every `global-route.congestion-report-iter-step` iterations. |
| `rtlmp/` | RTL-MP's reports, when it placed macros. |
| `<top>.gds`, `<top>.png`, `klayout.*.log`, `def2stream.inputs.json` | Stream-out outputs, logs and inputs read. |
| `checkpoints/`, `abstract/` | [Stage checkpoints](pnr-runs.md#keep-stage-checkpoints) and a [hardened block's](pnr-hierarchy.md#harden-a-block) views. |

- When OpenROAD fails, the run removes the routed database so `rb power` never reads a stale one. `pnr.log`, `pnr.tcl` and the congestion reports stay, and a failed global route leaves its database as a [checkpoint](pnr-runs.md#keep-stage-checkpoints).
- A run that fails a later check (`routed_check`, `fail-on-electrical`, a signoff gate, `export`, `abstract`) keeps its routed outputs.

## Follow a running flow

- `tail -f artefacts/<run>/pnr.log`. Each step starts with a `>>> ` line.
- Global route prints a per-layer usage table (`GRT-0096 Final congestion report`).
- Detailed route logs each iteration (`DRT-0195`) and its violation count (`DRT-0199`), so you can tell converging from stalled. `detailed-route-verbose: 0` silences this; higher levels add detail.
- With [checkpoints](pnr-runs.md#keep-stage-checkpoints), `checkpoints/latest/progress.jsonl` records each step, hook and stage. After a kill, the last `step_begin` without a `step_end` is where the run was. Its [`stage_timing` events](pnr-runs.md#compare-timing-across-stages) give each corner's slack at every stage end.

## Fix a failed run

Read the row's description and `fail_stage`, then `pnr.log`, and find the stage or message below. A result with any `fail_stage` failed before or instead of a verdict on the design, so `xfail:` never excuses it. A failure without one (an OpenROAD error, a don't-use violation, `fail-on-electrical`, a [signoff gate](pnr-timing.md#gate-signoff)) can be excused.

| `fail_stage` | Cause and fix |
| --- | --- |
| `setup` | A configuration or input problem found before OpenROAD started, named in the description: a missing file (`pdn-config`, `rcx-rules`, a hook, a planner file), a bad planner-file entry, `post-route-repair` without `rcx-rules`, blockages on OpenROAD older than 26Q1, `cts-obstruction-aware: false` on an OpenROAD without `-no_obstruction_aware`, a per-corner `constraints:` that does not fit the platform, or no answer to the [SDC mode check](pnr-timing.md#sign-off-at-several-corners). |
| `incomplete` (`the flow did not finish`) | A sourced Tcl file (PDK Tcl, `pdn-config`, `pin-constraints`, a hook) called `exit` or `return -level 2`, ending OpenROAD with code 0. Remove the exit from the file the named last step sources. |
| `routed_check` | A located macro or exact pin moved after the floorplan, usually by a `pin-constraints` file or hook. |
| `pins_complete` | `pins-complete: true` found a port with no pin entry or conflicting entries. |
| `checkpoint` | A checkpoint could not be written (disk full; see the `checkpoint` event in `progress.jsonl`), or in a one-session run a hook wrapped `global_placement`, `clock_tree_synthesis`, `global_route` or `detailed_route` with `rename`. Free space, remove the wrapper, or set `stages: true`. |
| `resume` | A stage script, input file, checkpoint or OpenROAD version differs. The description lists each script and input difference with its [`--accept-change`](pnr-runs.md#accept-a-change-on-resume) value; otherwise rerun from an earlier stage. |
| `dispatch` | A Slurm stage job ended `OUT_OF_MEMORY`, `TIMEOUT`, `CANCELLED` or similar, never started, or was refused. Read `dispatch/<NN>_<stage>.slurm.log` and raise that stage's [`resources:`](pnr-runs.md#dispatch-the-stages-to-slurm). |
| `abstract` | A hardened block's view could not be written. Read `pnr.log`. |
| `outputs` | rb could not read, decode or rewrite `<top>.routed.pwr.v` or a hardened `<top>.lib` to put supply ports last; the description names the file and error. |
| `export` | Stream-out failed (KLayout, `klayout-tech`, an input file, the render) under `gds-mode: strict` in `rb pnr`, or in any mode in `rb pnr-export`. Fix it and run `rb pnr-export`. |
| `blocked`, `synth`, `error` | A block this run uses failed, its synthesis failed under `--synth`, or rb crashed (exception in the description). |

| Message | Cause and fix |
| --- | --- |
| `[ERROR PDN-0179] Unable to repair all channels` | Macros too close for the power grid. Set `placement.macro-channel`. |
| `macro ... overlaps floorplan.blockages[N]` (or `floorplan.core-cutouts[N]`) | A placed macro sits on a `hard` blockage or core cut-out. Locate it with `floorplan.macros`, enlarge `placement.macro-channel`, or move the blockage. |
| `PDN-0008 ... halo overlaps row` | A macro grid's `-halo` reaches a row the macro does not sit on. [Cut the rows](pnr-floorplan.md#plan-the-power-grid) that far. |
| `PDN-0233` on a turned macro or block grid | The grid has no via for that macro. See [Place macros](pnr-floorplan.md#place-macros) and [Harden a block](pnr-hierarchy.md#harden-a-block). |
| `GRT-0116`, global-route overflow | Too congested. `failed_global_route` names the checkpoint with the failed route and a copy of `congestion.rpt`; open it with `rb pnr-export --checkpoint` or `read_db`. Lower utilization or density, try `placement.routability-driven`, or [tune global routing](pnr-timing.md#tune-global-routing). Congestion between macros or at the core edge means RTL-MP left no channel: set `placement.macro-channel`, such as ORFS's `[80, 80]` on sky130hd. |
| Large `drc_count` | Try `routing-layer-adjustment`, a lower density, or `post-route-repair` with several rounds. |
| `RSZ-0090` at a slow corner | A macro with one Liberty limits that corner. [Map `lib-paths` per corner](pnr-timing.md#sign-off-at-several-corners). |
| Macro pins in `electrical.rpt`, `pnr.macro_pin_limits_unmet` | Set `placement.macro-pin-limits`, add a stronger buffer to it, or lower `macro-cell-halo`. See [Tune placement](pnr-timing.md#tune-placement-clock-tree-and-repair). |
| Slow output pins at signoff, yet no max-slew violators | Ports have no limit unless the SDC sets one. See [Check and repair slew at output ports](pnr-timing.md#check-and-repair-slew-at-output-ports). |
| `RSZ-0074` in a post-route repair round | Set `post-route-repair.reroute: full`. |
| `RSZ-0089 Could not find a resistance value for any corner` | Setup repair ran on zero wire RC. [Set `layer-rc-tcl`](pnr-timing.md#set-wire-rc). |
| `CTS-0080 Sink not found` | Set `cts-sink-clustering: false`; with macros, `cts-obstruction-aware: false` also avoids it. |
| `GRT-0273 Disabled NDR`, large hold violations | Clock nets with non-default rules detour. Set `cts-apply-ndr: none`. |
| `DPL-0011` | A macro off the row grid (`macro-snap: false`). Put its bottom edge on a row. |
| `IFP-0039` at `make_tracks` (ASAP7) | Set the PDK's `tracks-tcl`. |
| `RB-DONT-USE-VIOLATION` | The routed design uses an excluded cell, usually from the netlist. Change the RTL, synthesis or pattern. |
| `STA-0122 cell '<pattern>' not found` | A `dont-use-cells` or `cts-dont-use-cells` pattern matches nothing. |
| `openroad.threads_capped` | `threads:` exceeds the allocation. Raise the reservation or use `threads: auto`. |
| `floorplan.pins[i]: no port matches`, `floorplan.macros[i]: no instance matches` | Fix the name or glob. A macro name is the netlist's, brackets included; see [Place macros](pnr-floorplan.md#place-macros). |
| `floorplan.macros: the netlist has no hard macros` | Check that synthesis kept the macro instances. |
| `floorplan: no rows left for N standard cell(s)` | The blocks cover the core. Leave a strip of core without blocks, or remove the cells, such as port buffers with `buffer-ports: false`. See [Assemble hardened blocks](pnr-hierarchy.md#assemble-hardened-blocks). |
| Missing or stale block abstract, platform or corner mismatch | Run the `rb pnr` command the message names, or `rb pnr` with no run name. |
| `block power: ...` | A block's top-layer supply pins miss the parent's straps. See [Harden a block](pnr-hierarchy.md#harden-a-block). |
| `port 'd' is connected to N bit(s)`, `instance ... sets <P>=...` | The parent's ports or parameters differ from the hardened block's. See [Instance a parameterised block](pnr-hierarchy.md#instance-a-parameterised-block). |
| Run refused: earlier dispatched jobs still queued | Wait, or run the printed `scancel`. If `squeue` cannot answer, remove the named `dispatch/` directory once the jobs have ended. |

## Stream out GDS and PNG

`--gds` streams the routed DEF to GDS with KLayout after a successful run; `--png` also renders an image. Cell layouts come from the PDK's `cell-gds` and the run's `gds-paths`, where each macro's GDS goes (its LEF goes in `lef-paths`). A missing input stops the export.

A cell in the DEF with no layout is written as an empty placeholder, and `gds-mode` decides what that means:

- `preview` (default): the layout is kept and the run passes, with `gds_status: incomplete` and `gds_missing_cells` naming the cells. A KLayout failure only warns.
- `strict`: a missing cell, missing KLayout or `klayout-tech`, or export failure fails the run (`fail_stage: export`) and removes the GDS and PNG. The routed outputs stay.

List cells that are empty on purpose, such as ORFS's `fakeram45_*` macros, in `gds-allow-empty`.

KLayout maps the DEF's layers to GDS layers with the technology's LEF/DEF map file. When the `klayout-tech` file names none, KLayout numbers the layers itself and the GDS is useless for DRC and LVS; set the PDK's `klayout-layer-map` to the map file.

A chip's GDS also needs a seal ring and metal fill. A run with `seal-ring: true` or `metal-fill: true` runs the PDK's script of that name on the streamed GDS, seal ring first:

```yaml
    seal-ring:
      script: pnr/gf180mcu/sealring.py
    metal-fill:
      script: pdk/libs.tech/klayout/tech/scripts/fill_all.rb
      defines: {Metal2_ignore_active: true}
```

- rb runs `klayout -b -r <script>` with `-rd` variables `input` and `output` (GDS paths), `die_width` and `die_height` (µm, from the DEF's `DIEAREA`), and the entry's `defines`. The script writes a new GDS, which replaces the streamed one; its log is `klayout.<key>.log`.
- A failed step stops the steps. `preview` keeps the GDS as the step before left it, with `gds_status: incomplete`; `strict` fails the run and removes it.
- A run that asks for a step the PDK does not configure fails setup.

## Export a saved result

`rb pnr-export` streams an existing result out again without rerunning OpenROAD, for example after installing KLayout:

```bash
rb pnr-export alu_pnr -c pnr/alu/pnr.yaml --png --gds-mode strict
rb pnr-export alu_pnr -c pnr/alu/pnr.yaml --checkpoint cts --png
rb pnr-export alu_pnr -c pnr/alu/pnr.yaml --png-only --lyp dark.lyp
```

- `--checkpoint` exports a stage checkpoint into `checkpoints/<run-id>/export/`, marked not final. `--def` exports another DEF with the run's platform. `--png-only` re-renders the existing GDS.
- The export never touches the routed results. Its verdict is the export alone: anything not delivered is `FAIL` with `fail_stage: export`.
- `export.provenance.json` records what it read and wrote.

## Terms

| Term | Meaning |
| --- | --- |
| PDK | Process design kit: one process's cell libraries, layer rules and layouts, named by a `cfg-pdks` entry. |
| Platform | A `cfg-pnr-platforms` entry: a PDK, its corners and P&R settings. |
| Corner | A process, voltage and temperature condition with its own Liberty timing, such as `ss`. The primary corner is the platform's first. |
| Liberty, LEF, DEF, ODB, GDS | Cell timing models; cell and layer outlines; a placed design as text; OpenROAD's database; the final layout. |
| SDC, SDC mode | The timing constraints file. A mode is one set of constraints that OpenSTA times on its own. |
| Slack, WNS, TNS | Slack is required minus arrival time; negative misses timing. WNS is the worst slack, TNS the sum of negative endpoint slacks. Setup checks the latest arrival, hold the earliest. |
| Slew, electrical violator | Slew is a signal edge's transition time. An electrical violator is a pin over its max-slew, max-capacitance or max-fanout limit. |
| DRC | Design rule check. A DRC violation is a routed shape that breaks a layer rule. |
| Parasitics, wire RC | Wire resistance and capacitance: estimated from placement or global route with a per-layer wire RC, or extracted from the detailed route into a SPEF file. |
| CTS | Clock-tree synthesis: building the buffered clock networks. |
| Global route, detailed route | Global route plans nets over a grid of GCells; overflow is demand above capacity. Detailed route draws the wires. |
| ECO | Engineering change order: rerouting only the nets a repair changed. |
| Legalization | Moving cells onto free, non-overlapping row sites after a step adds or moves them. `detailed_placement` does it. |
| Macro, RTL-MP | A block with a fixed layout, such as an SRAM or a hardened block. RTL-MP is OpenROAD's macro placer. |
| `repair_design`, `repair_timing` | OpenROAD's repairs: the first fixes slew, capacitance, fanout and long wires, the second setup or hold. |
| ORFS | OpenROAD-flow-scripts, the reference flow whose settings rb follows. |
| Stage, session | A stage ends at a checkpoint: `floorplan`, `place`, `cts`, `global_route`, `detailed_route`, `post_route_repair`, `finish`. A session is one OpenROAD process. |
| Abstract | The LEF, Liberty and GDS a hardened block publishes for a parent. |
| Pad ring | The IO pads around the edge of a chip's die, with corner and fill cells between them. A pad's bond pin is the chip's port. |
| Seal ring, metal fill | A guard ring of every layer around the die edge, and dummy shapes that bring each layer to the foundry's minimum density. |

<details>
<summary>Detailed P&R settings</summary>

<a id="read-setup-slack-on-a-design-with-latches"></a>

[Read setup slack on a design with latches](pnr-timing.md#read-setup-slack-on-a-design-with-latches).

<a id="find-the-critical-path-and-loaded-nets-in-the-rtl"></a>

[Find the critical path and loaded nets in the RTL](pnr-timing.md#find-the-critical-path-and-loaded-nets-in-the-rtl).

## Configure the physical platform

See [Configure the physical platform](pnr-floorplan.md#configure-the-physical-platform).

## PDK setup notes

See [PDK setup notes](pnr-floorplan.md#pdk-setup-notes).

## Set wire RC

Set `layer-rc-tcl` on the PDK in `root_config.yaml` so OpenROAD uses the wire resistance and capacitance for the process. [Set wire RC](pnr-timing.md#set-wire-rc) · `rb docs show concepts/pnr-timing#set-wire-rc`

## Sign off at several corners

See [Sign off at several corners](pnr-timing.md#sign-off-at-several-corners).

## Gate signoff

See [Gate signoff](pnr-timing.md#gate-signoff).

## Shape the floorplan

See [Shape the floorplan](pnr-floorplan.md#shape-the-floorplan).

## Place macros

See [Place macros](pnr-floorplan.md#place-macros).

## Place IO pins

See [Place IO pins](pnr-floorplan.md#place-io-pins).

## Place a pad ring

See [Place a pad ring](pnr-floorplan.md#place-a-pad-ring).

## Plan the power grid

See [Plan the power grid](pnr-floorplan.md#plan-the-power-grid).

## Probe a floorplan

See [Probe a floorplan](pnr-floorplan.md#probe-a-floorplan).

## Tune placement, clock tree and repair

See [Tune placement, clock tree and repair](pnr-timing.md#tune-placement-clock-tree-and-repair).

<a id="forward-a-clock-with-a-root-tap"></a>

[Forward a clock with a root tap](pnr-timing.md#forward-a-clock-with-a-root-tap).

<a id="report-clock-arrival-at-chosen-sinks"></a>

[Report clock arrival at chosen sinks](pnr-timing.md#report-clock-arrival-at-chosen-sinks).

<a id="threshold-voltage-flavours-and-footprints"></a>

[Threshold-voltage flavours and footprints](pnr-timing.md#threshold-voltage-flavours-and-footprints).

<a id="bound-wire-length-during-placement"></a>

[Bound wire length during placement](pnr-timing.md#bound-wire-length-during-placement).

<a id="buffer-macro-pins-with-tight-limits"></a>

[Buffer macro pins with tight limits](pnr-timing.md#buffer-macro-pins-with-tight-limits).

<a id="choose-the-legalizer-per-stage"></a>

[Choose the legalizer per stage](pnr-timing.md#choose-the-legalizer-per-stage).

<a id="keep-instances-unchanged"></a>

[Keep instances unchanged](pnr-timing.md#keep-instances-unchanged).

<a id="optimisation-steps"></a>

[Optimisation steps](pnr-timing.md#optimisation-steps).

## Check and repair slew at output ports

See [Check and repair slew at output ports](pnr-timing.md#check-and-repair-slew-at-output-ports).

## Repair timing after CTS

See [Repair timing after CTS](pnr-timing.md#repair-timing-after-cts).

## Tune global routing

See [Tune global routing](pnr-timing.md#tune-global-routing).

## Repair timing after routing

See [Repair timing after routing](pnr-timing.md#repair-timing-after-routing).

<a id="post-route-repair-rounds"></a>

[Post-route repair rounds](pnr-timing.md#post-route-repair-rounds).

<a id="which-round-is-kept"></a>

[Which round is kept](pnr-timing.md#which-round-is-kept).

<a id="when-the-rounds-stop"></a>

[When the rounds stop](pnr-timing.md#when-the-rounds-stop).

<a id="repair-electrical-violators-after-routing"></a>

[Repair electrical violators after routing](pnr-timing.md#repair-electrical-violators-after-routing).

## Run Tcl hooks

See [Run Tcl hooks](pnr-runs.md#run-tcl-hooks).

## OpenROAD threads

See [OpenROAD threads](pnr-runs.md#openroad-threads).

## Keep stage checkpoints

See [Keep stage checkpoints](pnr-runs.md#keep-stage-checkpoints).

## Compare timing across stages

See [Compare timing across stages](pnr-runs.md#compare-timing-across-stages).

## Run stages as separate sessions

See [Run stages as separate sessions](pnr-runs.md#run-stages-as-separate-sessions).

<a id="accept-a-change-on-resume"></a>

[Accept a change on resume](pnr-runs.md#accept-a-change-on-resume).

## Dispatch the stages to Slurm

See [Dispatch the stages to Slurm](pnr-runs.md#dispatch-the-stages-to-slurm).

## Run several P&R calls at once

See [Run several P&R calls at once](pnr-runs.md#run-several-pr-calls-at-once).

<a id="what-a-tagged-call-reads"></a>

[What a tagged call reads](pnr-runs.md#what-a-tagged-call-reads).

<a id="lock-order"></a>

[Lock order](pnr-runs.md#lock-order).

<a id="synthesis-under-a-tag"></a>

[Synthesis under a tag](pnr-runs.md#synthesis-under-a-tag).

<a id="export-and-read-tagged-results"></a>

[Export and read tagged results](pnr-runs.md#export-and-read-tagged-results).

## Harden a block

See [Harden a block](pnr-hierarchy.md#harden-a-block).

<a id="forward-a-clock-through-a-hardened-block"></a>

[Forward a clock through a hardened block](pnr-hierarchy.md#forward-a-clock-through-a-hardened-block).

## Assemble hardened blocks

See [Assemble hardened blocks](pnr-hierarchy.md#assemble-hardened-blocks).

## Instance a parameterised block

See [Instance a parameterised block](pnr-hierarchy.md#instance-a-parameterised-block).

## Flow reference

See [Flow reference](pnr-runs.md#flow-reference).

</details>
