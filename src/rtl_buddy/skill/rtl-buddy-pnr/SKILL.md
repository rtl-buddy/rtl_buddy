---
name: rtl-buddy-pnr
description: Set up, run, read and debug rtl_buddy place-and-route (rb pnr, rb pnr-export) on OpenROAD, including staged runs, Slurm stage dispatch and hardened blocks.
---

# rtl_buddy place-and-route

Report `rb --version` at the top of every run summary.

Use `rb --machine`. Read fields with `rb --machine docs show reference/yaml#pnryaml`. Run and diagnose P&R with `rb --machine docs show concepts/pnr`. Check tools with `rb --machine tool-check --required-for pnr`.

## Set up a run

- A `pnr.yaml` run needs `name`, `desc`, `synth` + `synth-path` (whose netlist must exist), `constraints` (SDC) and `platform` (a `cfg-pnr-platforms` entry in `root_config.yaml`). Paths are relative to `pnr.yaml`.
- Process files and defaults live on the `cfg-pdks` entry (`pdn-config`, `rcx-rules`, `layer-rc-tcl`, `placement.*`, `dont-use-cells`, `match-cell-footprint`); the platform picks `corner` or `corners` and overrides knobs; the run overrides `placement:`, the repair blocks and the routing, CTS and tap-cell knobs.
- Copy an existing run before writing one. List names with `rb --machine pnr --list -c <pnr.yaml>`.
- Put extra Tcl in `hooks:` (fixed flow points) or `pin-constraints`, never in an edited `pnr.tcl` or the SDC.
- List files a hook or the SDC `source`s under `inputs:`, so `--resume` and hardened-block staleness see edits to them.
- A chip top lists every netlist pad once in `floorplan.pad-ring` (PDK `pad-ring`); bond pins become the ports (`concepts/pnr-floorplan#place-a-pad-ring`). `seal-ring`/`metal-fill: true` run the PDK's scripts on the GDS. Without the tech's layer map, set the PDK's `klayout-layer-map`.
- Multi-corner (`corners:`): each corner is timed in its own SDC mode (OpenROAD 26Q4+). `constraints:` may map each corner to its SDC. An SDC command in a hook constrains only the primary (first) corner; put per-corner constraints in the SDCs.

## Run loop

```bash
rb --machine pnr <run> -c <pnr.yaml> [--run-tag <tag>]  # one run; tag concurrent calls
rb --machine pnr -c <pnr.yaml> --synth -j 4  # whole suite, blocks first, with synthesis
rb --machine pnr <run> -c <pnr.yaml> --stop-after global_route
rb --machine pnr <run> -c <pnr.yaml> --resume latest --from detailed_route
rb --machine pnr <run> -c <pnr.yaml> --dispatch slurm  # one Slurm job per stage
rb --machine pnr-export <run> -c <pnr.yaml> --png [--run-tag <tag>]  # GDS/PNG of a saved run
```

- Explore a floorplan with `mode: probe` (no timing repair, stops after global route) before closure runs.
- For long runs set `checkpoints: true`, or `stages: true` to make the run resumable. `--resume` refuses (`fail_stage: resume`) if earlier stages' scripts, inputs or OpenROAD version changed; `--accept-change` accepts a listed change.
- Without `threads:` OpenROAD picks the thread count; set a count or `auto` (the allocation's CPUs).
- `--dispatch slurm` sizes each stage from the run's `resources:` (`stages.<stage>` overrides). `rb pnr` waits for the chain; Ctrl-C cancels its jobs.
- `pnr.log` is live. Before calling a route hung, check `DRT-0195`/`DRT-0199` lines and `checkpoints/latest/progress.jsonl`.
- Compare iterations stage by stage on the `stage_timing` events of `checkpoints/latest/progress.jsonl` (per-corner WNS/TNS in ps; null is no constrained path); compare only events with equal `parasitics`.

## Read results

- `pnr` and `pnr-export` exit 0 when every result succeeds (`PASS`, `SKIP`, `XFAIL`, non-strict `XPASS`), 1 for any `FAIL` or strict `XPASS`, and 2 for a fatal configuration or environment error.
- `PASS` means the flow finished, not that the design closed. Report `wns_*`, `tns_*`, `drc_count`, `max_*_violation_count` apart from it; `worst_paths.rpt`, `fanout.rpt` (`worst_path_*`, `max_net_fanout`) name the RTL.
- Compare experiments on `routed_cell_count`, not `cell_count` (input netlist).
- `routed: false` (probe, `--stop-after`): the numbers are a stage estimate; never report them as routed.
- Read qualifiers in `desc`: `pnr.no_wire_rc` (no pre-route wire RC; set it in `layer-rc-tcl` or a `session` hook; fixes `RSZ-0089`), electrical violators, a passed-over or failed post-route repair round, `GDS incomplete`, accepted stale abstracts.
- Multi-corner: WNS fields are the worst over corners; `worst_setup_corner`, `worst_hold_corner` and `corners` break it down. `<top>.<corner>.routed.sdc` is each corner's SDC.
- To make the verdict judge timing, DRCs or electrical violators, set a `signoff:` block on the platform or run (`rb --machine docs show concepts/pnr-timing#gate-signoff`); `signoff` in the result gives each gate's values and verdict. A gate that cannot be measured (setup unconstrained, no DRC report, an electrical count missing) fails.
- `post_route_repair.kept_round`, `stop` and `reason` say what the repair rounds achieved.
- Stream-out: `gds_status`, `gds_missing_cells`, `gds_seal_ring`, `gds_metal_fill`. In `gds-mode: preview` a missing cell or failed step only qualifies the `PASS`; in `strict` and `pnr-export` an undelivered export is a `FAIL`.

## Debug a failure

1. Read `desc` and `fail_stage`. Any `fail_stage` means the run failed before a design verdict; `xfail:` does not excuse it.
2. Look the message or `fail_stage` up in `concepts/pnr#fix-a-failed-run`.
3. Read `artefacts/<run>/pnr.log` from the last `>>> ` step marker; staged runs log each stage in `checkpoints/<run-id>/`.

Frequent cases:

- `fail_stage: setup`: a missing file or bad config, named in `desc`. Nothing ran.
- `fail_stage: incomplete`: a sourced Tcl file called `exit`; remove it.
- `fail_stage: dispatch`: Slurm killed the stage job; read `dispatch/<NN>_<stage>.slurm.log` and raise that stage's `resources:`.
- `PDN-0179`, or `GRT-0116` between macros: set `placement.macro-channel` (ORFS: sky130hd `[80, 80]`). `PDN-0008`: cut rows as wide as the macro grid's halo in `tapcell-tcl`.
- Global-route overflow or high `drc_count`: lower density or utilization, `placement.routability-driven`, `routing-layer-adjustment`, `global-route:` options. A failed global route's database is the checkpoint `failed_global_route` names; inspect it with `rb pnr-export --checkpoint <that value>`.
- Macro pins in `electrical.rpt`, such as SRAM inputs with a tight `max_transition`: `placement.macro-pin-limits`; `macro_pin_unmet_count` counts the pins it could not fix.
- Clock tree: a run sets `cts-sink-clustering`, `cts-root-buffer`, `cts-obstruction-aware` and `cts-repair-clock-nets` without a platform of its own. `CTS-0080`: `cts-sink-clustering: false`, or `cts-obstruction-aware: false` on a block with macros; that one fails setup on an OpenROAD without `-no_obstruction_aware`.
- Post-route setup fails on paths post-CTS hold buffers padded: `post-cts-repair.setup-margin`.
- `setup_repair` `stop: max_calls` hit the call cap: raise `setup-repair-calls`.
- Slow output pins with 0 max-slew violators: ports have no limit unless the SDC sets `set_max_transition`, and `repair_design` never repairs a port's slew. Set it and `buffer-ports: {outputs: true, hold-outputs-at-pins: true}` (`concepts/pnr-timing#check-and-repair-slew-at-output-ports`).
- `RB-DONT-USE-VIOLATION`: the netlist uses an excluded cell; fix synthesis, not P&R.

## Hierarchical designs

- A block run sets `harden: true` (single-corner platform; KLayout required unless `abstract: {gds: false}`) and publishes `artefacts/<run>/abstract/`. Set the platform's `port-buffer`.
- A top names blocks under `blocks:` in its `pnr.yaml` and in its `synth.yaml` entry, and its filelist keeps the module a blackbox.
- `rb pnr -c <pnr.yaml> --synth` with no run name builds blocks, then their consumers. `fail_stage: blocked` with `blocked_by` means fix the block, not the top.
- A stale abstract fails naming what changed. Re-harden the block instead of passing `--accept-stale`.
- A block's supply pins must line up with the parent's top-layer straps (`block power: ...` errors). Parameter overrides on a block instance must match its hardened `params:`.
- A parent's `rb power` counts each block as 0 W; run `rb power` on the block.
- Blocks that forward a clock in a chain: `concepts/pnr-hierarchy#forward-a-clock-through-a-hardened-block`.
