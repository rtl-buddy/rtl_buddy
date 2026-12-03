---
description: Stop and resume an OpenROAD run, compare checkpoints, dispatch stages to Slurm, and run layout variants concurrently.
---

# Manage Long P&R Runs

Use a checkpoint to keep the work from an earlier stage, for example when you want to retry detailed routing. Set up the same netlist and `pnr.yaml` as for [a regular run](pnr.md#set-up-a-run-for-your-design), then start with the local stop and resume example below. Use the [progress log](pnr.md#follow-a-running-flow) to see where a live run is spending time.

## Run stages as separate sessions

`stages: true` runs each stage as its own OpenROAD session reading the previous stage's checkpoint, so you can stop early or retry a later stage. It writes every checkpoint, keeps each session's script and log there, and concatenates them into `pnr.tcl` and `pnr.log`. Results match a one-session run at the same thread count, with the exceptions in [Known Issues](../known-issues.md#a-staged-pr-run-can-differ-from-a-one-session-run).

```bash
rb pnr alu_pnr -c pnr/alu/pnr.yaml --stop-after global_route
rb pnr alu_pnr -c pnr/alu/pnr.yaml --resume latest --from detailed_route
```

- `--stop-after <stage>` works on any run. It writes that checkpoint and a stage report and passes with `routed: false`, with no routed outputs, GDS or abstract; `xfail:` does not apply.
- `--resume <run> --from <stage>` starts a new staged run from the checkpoint of the stage before `<stage>`. `<run>` is `latest`, a run id or a checkpoint directory. The old run is unchanged, so detailed routing can be retried from one global route.
- The resumed run copies the inherited checkpoints' reports (`grt_antennas.rpt`, `route.drc.rpt`, `route.maze.log`, `drt_antennas.rpt`) into `artefacts/<run>/`.

A resume is refused (`fail_stage: resume`) when an earlier stage's generated script or input files, or the OpenROAD version, changed, when the OpenROAD version does not start with a release number and so names no build, or when it resumes a probe into a closure run. [`--accept-change`](#accept-a-change-on-resume) accepts a named script or input change.

- A `constraints:` path and a map of that path to every corner count as different.
- Settings read only from `--from` on, such as `detailed-route-verbose`, routing layers or `threads:`, may change.
- Files sourced by hooks, `platform-tcl`, a `pdn-config` or the SDC are not checked unless listed under [`inputs:`](#run-tcl-hooks). Environment variables are not checked.

### Accept a change on resume

A resumed run equals a fresh run of the current configuration unless it records accepted changes. `--accept-change <change>`, repeatable, lets a resume proceed although an earlier stage's script or input differs, such as a `session` hook edited to affect only stages from `--from` on:

```bash
rb pnr alu_pnr -c pnr/alu/pnr.yaml --resume latest --from global_route \
  --accept-change pnr/alu/hooks/session.tcl
```

| Value | Accepts |
| --- | --- |
| `script:<stage>` | That stage's script. |
| `script` | Every differing stage script, such as all those `placement.rotated-macro-footprint` changes. |
| A path | That input file. Relative to where rb runs, or absolute; rb compares resolved paths. |

- The refusal lists every script and input difference, ending each acceptable one with its value. It prints paths relative to where rb runs when under it, else absolute.
- Only differences a value names are accepted. A value that names no difference, or only unacceptable ones, refuses the resume, saying which and listing what differs.
- The OpenROAD version, manifest, probe and stage-before-`--from` checks come first, and each refuses alone.
- Only an input a stage from `--from` on reads can be accepted; otherwise the refusal names the first stage that reads it.
  - The floorplan session alone reads the netlist, SDC, pin constraints, planner files, `pdn-config`, `tracks-tcl` and `tapcell-tcl`.
  - A hook is read only by its stages, so a changed `after-cts` hook cannot be accepted from `--from global_route`.
  - `session` and `stage-end` hooks, Liberty, LEF, other PDK Tcl and `inputs:` count as read by every stage.
- No value accepts another OpenROAD version, a probe resumed into a closure run, a missing or changed checkpoint file, an unfinished stage before `--from`, an unreadable `manifest.json`, a missing or unreadable input, or an input configured or dropped since (a file added to or removed from a list, or an `inputs:` entry at another path).

The run records each accepted change under `accepted_changes` in `manifest.json` and its result, and warns `pnr.resume_accepted_change`. A script record names the stage and first differing line; an input record names the role and the old and new path and digest. A hardened block's `abstract.manifest.json` records them too, and they do not make it stale, since staleness compares the files and configuration the run read.

Resuming the resumed run needs no value while the script or file is as accepted; the new run records the change with `inherited_from` naming the run that accepted it. Otherwise the refusal names it again and the earlier record is dropped.

## Keep stage checkpoints

A run killed at a wall-time limit leaves only its log. `checkpoints: true`, a stage or a list saves `<NN>_<stage>.odb`, `.def` and `.sdc` at stage boundaries in `checkpoints/<run-id>/`, with `checkpoints/latest` pointing at the newest, so you can inspect or resume:

| Stage | Holds |
| --- | --- |
| `floorplan` | Floorplan, macros, power grid, pins. |
| `place` | Legalized global placement that passed `check_placement`. |
| `cts` | Clock tree and hold repair. |
| `global_route` | The route after global-route and antenna repair, with guides, segments and `grt_antennas.rpt`. With `global-route.grid-origin`, before the GCell grid is rebuilt. |
| `detailed_route` | The route after antenna repair, before fill, with its DRC report and `drt_antennas.rpt`. |
| `post_route_repair` | The kept round, with its DRC report and `drt_antennas.rpt` (only with `post-route-repair`). |

- On a multi-corner platform the `.sdc` holds every mode, and `<NN>_<stage>.<corner>.sdc` one corner's.
- Open a checkpoint in OpenROAD or with `rb pnr-export --checkpoint`. It is never a final result. Old run directories are not pruned.

A run that fails in global route keeps that database as the `global_route` checkpoint even without `checkpoints`, getting a run directory if needed.

- It is marked `failed`, with copies of the congestion reports (`04_global_route.congestion.rpt`, `04_global_route.congestion-<i>.rpt`).
- The run still fails, and `failed_global_route` names `<run-id>/global_route`. `rb pnr-export --checkpoint` opens it, no `--resume` starts from it, and `checkpoint_stages` omits it.
- A failure a hook catches is dropped when a later global route passes or the stage ends.
- A database OpenROAD did not finish writing, or rb could not file, stays in `global_route_failed/` until the next run, named by `pnr.failed_global_route_not_kept`.

## Compare timing across stages

`stage_timing` events record each corner's slack at every stage end, so you can compare iterations stage by stage without your own reports. A run writing `progress.jsonl` (`checkpoints:` set, even to `[]`, `stages: true`, `--stop-after`, or post-route repair) appends one per stage end there and lists them under `timing` in `manifest.json`.

```json
{"event": "stage_timing", "stage": "global_route", "index": "04", "point": "stage_end", "parasitics": "global_route", "corners": {"tt": {"wns_setup_ps": -224.675, "wns_hold_ps": 343.534, "tns_ps": -322.268, "tns_hold_ps": 0.0}}}
```

| Field | Meaning |
| --- | --- |
| `stage`, `index` | The stage and its file index. |
| `point` | `stage_end`, `before_repair` or `round`. |
| `round` | The post-route round (0 is the detailed route); on the stage's `stage_end`, the kept round. |
| `parasitics` | `none` (no wire RC), `placement`, `global_route` (estimates) or `extracted` (SPEF). |
| `corners` | Per corner, in config order: `wns_setup_ps`, `wns_hold_ps`, `tns_ps`, `tns_hold_ps`, as in the result. A single-corner platform has one entry, named by `corner:`. |

| Stage | Events | `parasitics` |
| --- | --- | --- |
| `floorplan` | `stage_end` | `none` |
| `place`, `cts` | `stage_end` | `placement` |
| `global_route` | `before_repair` when [global-route repair](pnr-timing.md#repair-timing-after-routing) runs, then `stage_end` | `global_route` |
| `detailed_route` | `stage_end` | `global_route`, from the route guides |
| `post_route_repair` | One `round` per round, then `stage_end` copied from the kept round | `extracted` |
| `finish` | `stage_end` | `extracted` with `rcx-rules`, else `global_route` |

- The numbers match the stage's own report on the same parasitics (the `--stop-after` report; the final reports for `finish`), with more digits.
- A side with no constrained path has null WNS and TNS.
- A corner rb could not time has nulls and an `error`. This never fails the run; no result field or verdict reads the events.

## Dispatch the stages to Slurm

`--dispatch slurm` runs each stage as a Slurm job sized for that stage, held until the previous one succeeds, and implies `stages: true`. `--dispatch local` (default) runs stages in place. `rb pnr` waits on the submitting host, then checks the result and streams out GDS there, so give that host memory for KLayout.

```yaml
runs:
  - name: alu_pnr
    # ...
    threads: auto
    resources:
      cpus: 4
      mem: 8G
      time: "02:00:00"
      stages:
        detailed_route: {cpus: 16, mem: 32G, time: "12:00:00"}
```

- A job's reservation comes from `resources.stages.<stage>`, then the run's `resources:`, then `cfg-dispatch.resources`, then built-in defaults, with `pnr.dispatch_resources_default` warning when the run has no `resources:`.
- With `threads: auto` each stage uses its job's CPUs.
- Jobs are named `rb:pnr:<run>:<stage>`, and `cfg-dispatch.sbatch-args` apply to each.
- `checkpoints/<run-id>/dispatch/` holds each job's id, Slurm log, rtl_buddy log and result.
- A job that fails, times out or runs out of memory fails the run at that stage (`fail_stage: dispatch` unless the stage itself failed), and Slurm removes the later jobs.
- A job sbatch refuses because the queue is full (`MaxJobCount`) or the controller could not write its script is resubmitted with backoff for up to 30 min (`dispatch.submit_deferred`). One the controller did not answer is looked for in the queue instead of resubmitted (`dispatch.submit_unanswered`). See [Dispatch](dispatch.md#troubleshoot-reservations-arrays-and-waits).
- Ctrl-C, SIGTERM or SIGHUP cancels the jobs.
- If `rb pnr` is killed, its jobs keep running, and a later `rb pnr` of the same configuration refuses to start until they leave the queue, printing the `scancel` command. Without `squeue`, the refusal lapses once the dispatch directory has been quiet for the sum of the stage time limits (`pnr.stage_jobs_unchecked`), so check the queue first ([Known Issues](../known-issues.md#an-unconfirmed-dispatched-pr-run-blocks-later-runs)).

## Run several P&R calls at once

`rb pnr` locks the suite's whole `artefacts/` tree, so a second untagged call on the same `pnr.yaml` is refused, even for another run. Give each concurrent call its own `--run-tag`, for example to sweep one block's settings:

```bash
rb pnr alu_pnr -c pnr/alu/pnr.yaml --run-tag util55 &
rb pnr alu_pnr -c pnr/alu/pnr.yaml --run-tag util60 &
wait
rb pnr-export alu_pnr -c pnr/alu/pnr.yaml --run-tag util60 --png
```

A tagged call writes each run under `artefacts/.runs/<tag>/<run>/`, with its own lock and `rtl_buddy.log` in `artefacts/.runs/<tag>/`. Tag rules are in [Namespace concurrent runs](execution-context.md#namespace-concurrent-runs).

| Calls | Result |
| --- | --- |
| Two untagged, or two with the same tag | They share one lock; the second is refused. |
| Different tags | They run side by side. |
| One tagged, one untagged | Side by side, except while the tagged call copies an input from the untagged tree: it waits for that lock, logging `artifact_lock.wait` every five minutes. |
| A tagged call whose tree another call holds only to copy a block abstract out | It waits for the copy. |
| A whole-suite call pulling in a run from a suite whose tagged tree another call holds | Refused, naming that tree. |

- With no run name, the tag also covers runs pulled in from another `pnr.yaml`, which write and lock that suite's `artefacts/.runs/<tag>/`.
- `--resume latest` and `--dispatch slurm` work inside the tag's tree; checkpoints, stage jobs and orphan checks are per tag.

### What a tagged call reads

A tagged call reads nothing in place from a tree it does not own. It copies each block abstract, and the upstream synthesis netlist and filelist, into its own tree while holding the source tree's lock, and reads only the copies.

- Each read checks the copy against the content it was taken from, and refuses a changed copy, naming the directory to remove so it is copied again.
- Synthesis and P&R in one call read the same copies. A tagged run whose synthesis has no netlist to copy fails at setup.
- A block copy's manifest paths are checked against the block's own project.
- Copies live in `artefacts/.runs/<tag>/.block-abstracts/` and `artefacts/.runs/<tag>/.synth/`, one directory per source and content digest, never overwritten. They use disk until you remove the tag's tree (`rm -r artefacts/.runs/<tag>`), which also removes the results that read them.

A run's `blocks:` are copied from the abstract their block run published under the same tag.

- Only when `rb pnr` under the tag never started that block run is the untagged abstract copied, with `pnr.block_untagged_abstract`. This is checked under the tag tree's lock, so a starting block run is waited for.
- A block run the tag ran that failed, was cleared, or was skipped by `reglvl` in a whole-suite call fails its consumers.
- Result `blocks` entries, and a hardened block's `abstract.manifest.json` `blocks`, record the consumed abstract's `run_tag` (null for untagged) and `manifest_sha256`. A tagged run also writes them to `blocks.consumed.json`, with paths relative to the project root.
- Fix-it commands in block errors carry `--run-tag <tag>` when the abstract is tagged.

### Lock order

1. A tagged call locks its own tree first, so a duplicate call is refused before waiting for anything.
2. It then waits for the tagged tree of each other suite whose block it reads, copies the blocks and releases those trees.
3. It takes trees in one fixed order, releasing its own while waiting for one ordered before it. A consumer may wait for a same-tag call that holds a block's tree while producing it, but same-tag calls never wait for each other in a cycle.
4. Afterwards it holds at most one other tree's lock at a time. A tagged `--synth` copies its synthesis's block abstracts before locking the synthesis tree.

### Synthesis under a tag

Synthesis is not namespaced: it writes the untagged `artefacts/<synth>/`. Untagged, `--synth` locks the synthesis tree for the whole call; tagged, while each synthesis runs and its netlist is copied. When `synth.yaml` shares the directory of `pnr.yaml`, that tree is the untagged P&R tree, so a tagged `--synth` waits for any untagged call there to end.

### Export and read tagged results

`rb pnr-export --run-tag <tag>` exports a tagged result with the block copies recorded in its `blocks.consumed.json`, and fails when `blocks:` no longer lists one.

- It needs only those copies, so the block's `pnr.yaml` may have changed or gone, and the project may have moved or been copied.
- The copies may be in the tagged tree of the suite whose call pulled the run in, which the record names, even in another project.
- A record naming a copy outside the project and that tree, as an absolute path does after a move, is refused; re-run under the tag.
- Each checkpoint run directory keeps the record of the call that wrote it, which `--checkpoint` reads.

`rb power --run-tag <tag>` reads the run from the same tag; see [Power Analysis: Read a tagged P&R run](power.md#read-a-tagged-pr-run). Other readers read the untagged `artefacts/<run>/` only; see [`--run-tag` readers](../known-issues.md#--run-tag-covers-the-test-and-pr-flows-not-every-reader).

## OpenROAD threads

`threads:` sets OpenROAD's thread count. Unset, rb passes none and OpenROAD uses every hardware thread of the host on 26Q4, one on older versions.

- A count, or `auto`: the CPUs of the Slurm allocation or affinity mask the run is in, 1 outside one, never the host's core count.
- A count above the allocation is clamped with `openroad.threads_capped`.
- Run inside an allocation (`srun -c 8 rb pnr ...`) or use [`--dispatch slurm`](#dispatch-the-stages-to-slurm) to give it CPUs.
- Results can differ slightly between thread counts.

The result's `openroad_threads` gives `requested` and `effective`, the count OpenROAD logged or rb set.

- With `threads:` unset OpenROAD logs no count, so `effective` is null, as is the per-stage `threads` a staged run records in `stage_end` events and the manifest.
- A one-session run records no per-stage `threads`.
- `rb power` and `rb synth`'s OpenROAD stage read `threads:` and report `openroad_threads` the same way.

## Run Tcl hooks

`hooks:` on a run sources your Tcl at fixed points of the flow, for steps rb does not have. Each point takes a path or list, relative to `pnr.yaml`:

```yaml
    hooks:
      session: [wire_rc.tcl]
      after-cts: [io_latency.tcl]
```

| Point | Sourced |
| --- | --- |
| `session` | At the start of every session, after the SDC, before the floorplan. Also in the run's [`netlist-source: pnr` power run](power.md#extracted-parasitics). |
| `after-floorplan` | After floorplan, tracks, blockages, tie cells and the floorplan setup repair. |
| `macro-placement` | Instead of RTL-MP, only when the netlist has macros. `$rb_movable_macros` lists the unlocated ones. |
| `after-pdn` | After taps and the power grid. |
| `after-pins` | After pin placement, before port buffering. A hook that buffers ports needs `buffer-ports: false`. |
| `after-global-placement` | After `global_placement`. |
| `after-repair-design` | After `repair_design`, before legalization and `placement.macro-pin-limits`. |
| `before-cts` | After legalization, `improve_placement`, `optimize_mirroring` and `placement.macro-pin-limits`, before `repair_clock_inverters` and CTS. `cts-dont-use-cells` are not yet excluded. |
| `before-repair-clock-nets` | Right after `clock_tree_synthesis`, before `cts-repair-clock-nets`. `cts-dont-use-cells` are still excluded. |
| `after-cts` | After CTS and any `repair_clock_nets`, before setup and hold repair. |
| `after-timing-repair` | Right after the `repair_timing` calls of the post-CTS repair, the global-route repair and each post-route round, before their legalization. See below. |
| `after-cts-repair` | After post-CTS repair and its legalization. |
| `after-global-route` | After `global_route`, before global-route repair. |
| `after-global-route-repair` | After global-route repair, before antenna repair. It is in the `global_route` stage, so a probe runs it. |
| `before-detailed-route` | Before the flow's detailed route and each post-route round's, not the antenna repair's. |
| `after-extraction` | After `write_spef` in every session that writes one (each post-route round and the final extraction), before rb reads it. `$rb_spef` is its path. Needs `rcx-rules`. |
| `before-reports` | After fill and extraction, before the final reports. |
| `after-reports` | After the final reports, on their parasitics, before rb writes the routed outputs. |
| `stage-end` | At the end of every stage, before its checkpoint, with `$rb_stage` and `$rb_mode` (`closure` or `probe`). In post-route repair, at the end of each round, the electrical round included; when round 0 stops the rounds, none runs and the stage keeps the detailed route. |

`after-timing-repair` runs on the parasitics the repair used:

- `$rb_repair` is `post_cts`, `global_route` or `post_route`, and `$rb_repair_round` the post-route round's number.
- `$rb_setup_margin` and `$rb_hold_margin` are the margins passed to `repair_timing`, in the Liberty time unit, `0` for none. The hold repair also gets the setup margin.
- In an `eco` round it runs inside the incremental global route, before `repair-design.after-timing`'s `repair_design`. The electrical round runs it when the block sets a margin.
- It does not run after the floorplan setup repair, or where no `repair_timing` runs: a probe, or a repair block without a margin.

How hooks run:

- At Tcl global scope in `artefacts/<run>/`, with `$OUT_DIR` and `$DESIGN` set.
- A Tcl error, `exit` or stray `return` fails the run, naming the point and file, and for `stage-end` the stage. In a post-route round, where other failures only set the round aside, a `stage-end` or `after-timing-repair` error still fails the run.
- An `[ERROR` line OpenROAD prints while a hook runs, such as from a command the hook wraps in `catch`, fails the run only when the hook ends with a Tcl error. When the hook returns, rb warns `pnr.hook_error_lines` with the count and the first line. `pnr.log` brackets each hook's output with `>>> rb: hook begin` and `>>> rb: hook end` lines.
- Results come from the final reports; a report a hook prints does not change them.
- On a multi-corner platform an SDC command in a hook constrains only the [primary corner's mode](pnr-timing.md#sign-off-at-several-corners).
- Every later `read_spef` reads what `after-extraction` hooks left: the next round's, the final reports' and `rb power`'s. A multi-corner platform reads one SPEF per corner, so one edit covers all.
- Each point belongs to the stage it runs in (`before-cts` to `cts`): a staged run runs it in that stage's session, and `--resume` from that stage runs it again. `after-timing-repair` belongs to `cts`, so a `--resume` from a later stage is refused when its files changed.
- When a run splits into sessions (`stages: true`, `--resume`, `--dispatch slurm`, `post-route-repair`), procedures, `rename` wrappers, `set_wire_rc` and `set_dont_use` a hook set are gone in the next session. Put them in a `session` hook. rb warns `pnr.hook_commands_not_kept` when a hook redefines an existing command.

rb replaces same-named files a hook wrote in `$OUT_DIR`: `timing.rpt` and `electrical.rpt` in the final reports; after the `after-reports` hooks, `<top>.def`, `<top>.routed.v`, `<top>.routed.pwr.v`, `<top>.routed.sdc`, `<top>.<corner>.routed.sdc`, `<top>.routed.odb` and, with `harden: true`, `abstract/`; and after OpenROAD exits, `worst_paths.rpt` and `fanout.rpt`. Other names are in [Inspect artefacts](pnr.md#inspect-artefacts). Every run first deletes files ending in `.def`, `.routed.v`, `.routed.pwr.v`, `.routed.sdc`, `.routed.odb`, `.routed.spef`, `.gds` or `.png`, so name a hook's files otherwise.

Hook files are inputs of checkpoints and hardened abstracts. rb does not follow `source`, so list files the SDC or a hook sources under `inputs:`, relative to `pnr.yaml`:

```yaml
    inputs: [scripts/window.tcl]
```

Each is fingerprinted by path and content with the hooks: editing one, or listing another in its place, refuses a `--resume` and makes a hardened abstract stale. `rb pnr` fails before any run starts when a run it would run lists a missing file.

## Flow reference

For maintainers and hook authors. The generated `pnr.tcl` runs:

1. `platform-tcl`, Liberty, LEF, a mode and scene per corner on a multi-corner platform, netlist, SDC, `max-fanout`, `layer-rc-tcl`, don't-use cells, `session` hooks. The SDC and `max-fanout` go into every mode.
2. `dont-touch` instances marked, floorplan, tracks, blockages and cut-outs, the pad ring, tie cells, floorplan setup repair.
3. Macro placement, tap cells, the pad ring's bond terminals, power grid, the `dont-touch` instances' supplies connected, pin placement, port buffering.
4. Global placement (with `lifetime: global-placement` and rotated-macro blockages present, and `hold-outputs-at-pins` buffers fixed), freeing those buffers, `repair_tie_fanout`, `repair_design`, legalization, `improve_placement`, `optimize_mirroring`, `placement.macro-pin-limits`, the place stage's `stage-end` hooks, `check_placement`. An illegal placement, including one a hook left, fails the stage, so no checkpoint is written and CTS does not start.
5. `repair_clock_inverters`, the `cts-root-taps` pins taken off their nets, CTS, `repair_clock_nets`, the pins put back, post-CTS setup repair, hold repair, legalization.
6. Global route, global-route repair, antenna repair, detailed route, antenna repair with detailed routes, the optional post-route repair stage, whose rounds each repair antennas after their detailed route.
7. Fill, global connections, extraction with `rcx-rules` (OpenRCX rewrites the routing without the router's minimum-area patches, so the flow keeps a copy and puts it back after writing the SPEF; the post-route rounds do the same), final reports with the `clock-latency` groups, outputs.
8. After OpenROAD: the routed-floorplan check, then stream-out with its seal ring and metal fill, and abstract.

- `stage-end` hooks run at the end of each stage, after its last global connection; the checkpoint is written after them.
- A `probe` skips the setup and hold repairs and the antenna repair after global route, and stops after global route.
- Each session must print its end marker (`>>> DONE`, `>>> End of stage <NN>_<stage>`, `>>> STOPPED after <stage>`, or the post-route round markers), or the run fails `incomplete`. This check comes before any check of the design.

A staged session starts with a prelude from the same template: the header, Liberty and LEF, `read_db` and `read_sdc` of the previous checkpoint (every mode), its saved flow variables, then step 1's per-session settings. It keeps only what the database, the checkpoint SDC and the state file hold. A resume compares each earlier stage's script up to its end-of-stage line, ignoring comments, run-directory lines, `set_thread_count` and header variables the stage does not read.

Each stage's wall time, CPU time and peak memory are recorded as `stage_end` events in `progress.jsonl` and under `resources` in the manifest; in a one-session run a stage's peak includes what earlier stages left resident. Its [timing](#compare-timing-across-stages) goes to `stage_timing` events and `timing`.
