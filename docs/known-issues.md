---
description: Current rtl_buddy limitations, surprising behavior, and required workarounds, grouped by workflow.
---

# Quirks & Known Issues

If a run behaves unexpectedly, look for the command name, result, or error code in this page. Start with the part of the workflow where you saw the problem.

- [CDC checks](#xpm-cdc-macros-require-rtl-buddy-cdc-04-or-later) and [coverage](#coverage-totals-are-per-elaboration-by-default)
- [Simulation setup and results](#verilator-randomized-runs-may-not-reproduce)
- [Parallel runs and Slurm](#local-parallel-enforces-only-the-job-count)
- [Synthesis, layout, and power](#yosys-backed-flows-do-not-support-whitespace-in-paths)
- [Graph, schematic, and physical metrics](#rb-phys-module-reports-no-power-for-an-rtl-module)
- [Formal verification](#compilation-unit-bind-requires-the-slang-frontend) and [FPGA](#fpga-bitstream-generation-relaxes-two-io-drcs)

## XPM CDC macros require rtl-buddy-cdc 0.4 or later

rtl-buddy-cdc 0.3.x treats `xpm_cdc_*` instances as dual-clock blackboxes. It reports `CDC-BBX` and drops their crossings from the report and domain map. Waivers hide the finding but do not recover the crossings. Upgrade with `uv tool install -U rtl-buddy-cdc`.

## Filelist `+incdir+` needs rtl-buddy-cdc 0.7 or later

`rb cdc` and the hub's domain-map build pass each `+incdir+` to rtl-buddy-cdc as `--incdir`, but only when `rtl-buddy-cdc lint --help` lists that option. An older analyzer gets no include directories, and the run warns `cdc.filelist_incdirs_unsupported`, naming the directories. A header that resolves only through one of them then fails with `Cannot find include file`. Upgrade with `uv tool install -U rtl-buddy-cdc`, write the `` `include `` path relative to the including file, or use the `vivado` cdc tool.

## Coverage totals are per elaboration by default

If a suite builds the same RTL with different defines or parameters, check coverage by source as well as by elaboration. Verilator counts each coverage point separately in each built version of the module. The combined source view shows whether any of those versions covered the point.

- `rb cov summary` and merged totals report the per-elaboration figure.
- For the collapsed figure, read `source_totals`: the `run (source)` row of `rb cov summary`, `rb cov summary --by-source`, `--coverage-source-summary` on `test` and `regression`, `--coverage-dir-summary`, or the `/cov` pane's `figures` picker.

See [Coverage](concepts/coverage.md#per-elaboration-vs-source-point-figures).

## Coverage uses the platform builder

Coverage collection and labels use the platform-selected builder, even when a suite or test selects another `builder:`. A mismatch can mislabel or misparse coverage. Pass `--builder <name>` for the run, or make that builder the platform default. See [YAML Formats](reference/yaml.md).

## xezim coverage figures differ from xezim's own report

rtl_buddy scores a xezim toggle bit as hit only when it both rose and fell, while xezim counts each direction as a point, so `T:` reads lower than xezim's toggle percentage. Line points are statements, so a line holding two statements counts twice. LCOV and HTML hold line and branch only. See [Collect coverage with xezim](concepts/coverage.md#collect-coverage-with-xezim).

## Coverage merging runs in the submitting process without a Slurm backend

If local coverage merging fails due to memory, move the run to a host with more memory or use [the Slurm coverage job](concepts/dispatch.md#run-the-coverage-tail-as-a-job). For a merge that stalls, set `cfg-coverage.merge-timeout`. See [Read a failed merge](concepts/coverage.md#read-a-failed-merge) for logs and result codes.

## An orphaned coverage job is only found within its own artefact tree

If coverage results change after your run finishes, check for a previous Slurm job named `rb:coverage`. A job from a different run tag or an untagged run can still write to the shared `cov_dir/`. Cancel it with `scancel` before rerunning. Local runs and `rb randtest -r` don't look for orphaned jobs. [Interrupted runs](concepts/dispatch.md#interrupted-runs-warn-cancel-adopt)

## Verilator randomized runs may not reproduce

Verilator can behave differently for the same random seed. When reproducibility matters, use VCS with `-xlrm hier_inst_seed` and give instances stable explicit names. If VCS does not write `HierInstanceSeed.txt` in the simulation directory, rtl_buddy warns `sim.hier_seed_missing` and cannot record the seed. The verdict is unchanged.

## ccache entries of a Verilator build stay with its build directory

If Clang says `V<top>__Syms.h` was modified after a precompiled header was built, check whether ccache reused the header from another build directory. RTL Buddy sets `CCACHE_NAMESPACE` per build directory unless you set it yourself. An empty or shared value can cause this error. On ccache older than 4.8, disable ccache for the run with `CCACHE_DISABLE=1 rb test`.

## Tool-path fallback can select another installation

If you see a warning that RTL Buddy selected a tool from `PATH`, check that the directory in `root_config.yaml` contains the requested executable. Without that executable, RTL Buddy may use a matching one on `PATH` and warns once per process. After changing `root_config.yaml`, `.rtl-buddy/.env`, or your environment, restart long-running `rb hub` and `rb mcp` processes.

## Hook scripts are not normal standalone scripts

If a hook produces no output, keep the required code at module scope and use the [paths supplied to hooks](concepts/plugins.md#handle-hook-execution-context). To capture a child process's output in the run log, print it from the hook.

## `toplevel:` must name the testbench in a plain SystemVerilog test

For a plain SystemVerilog testbench, `toplevel:` becomes Verilator `--top-module`, VCS `-top` or Icarus and xezim `-s`. It must name the testbench, not the DUT. cocotb and SystemC testbenches need no review.

- A `toplevel:` naming the DUT compiles, then the simulation exits at once and the test ends `NA` with `no PASS/FAIL markers found in .../test.log; result is NA`. Nothing in that output names `toplevel:`. A DUT with unconnected interface ports fails with `%Error-UNSUPPORTED: Interfaced port on top level module` instead.
- Without `toplevel:`, the top is chosen from filelist order, not the testbench `name`.
- A top pinned in the builder's `compile-time` opts overrides `toplevel:`. When they differ, the run warns `compile.toplevel_conflict` and uses the pinned top.

## An error after `PASS` fails the test only through the exit status

A test whose transcript prints `PASS` and then reports an error fails because the simulator exits nonzero. When the simulator exits 0 after the error, the test stays `PASS`:

- VCS exits 0 after `$error`, `$fatal` and failed assertions.
- Verilator exits 0 when `+verilator+error+limit+<n>` lets the simulation continue past the error.

Set `assertions: true` so Verilator and xezim assertion failures fail the test, or have the testbench print `FAIL` when its own checks fire.

## Narrow VCS access flags suppress cocotb defaults

For cocotb, rtl_buddy adds VPI access unless a configured compile option already starts with `-debug_access` or `+acc`. A narrower flag suppresses the full default and can block signal writes. Remove it, or configure sufficient access such as `-debug_access+all` and `+acc+rw`.

## VCS license waits pause the simulation timeout

While VCS prints its license-queue banner, rtl_buddy pauses `sim_timeout` for up to one hour, so a queued run can outlive its timeout. An unrecognized newer banner resumes the clock too early; a timeout next to license messages in `test.err` indicates this. Set the builder's `extra-sim-timeout` as a backstop.

## A timeout kill can leave `test.log` with an unflushed tail

When `sim_timeout` expires, the simulator can be killed before it flushes output, so `test.log` can end mid-line and its last bytes do not locate the stop. Follow the [timeout triage order](concepts/tests.md#triaging-sim-hit-timeout) before raising the limit.

## Deeply nested expressions can exhaust the elaboration stack on macOS

`rb elab` analyses on threads with the platform default stack: 512 KiB on macOS, 8 MiB on Linux. About 400 nested conditional expressions on macOS kill the worker with no diagnostic, and the run reports `elaboration worker did not produce a result`. `max_parse_depth` does not help. Elaborate such generated RTL on Linux, or reduce the nesting. See [Model Elaboration](concepts/elaboration.md).

## Artifact locking is per tree and per host

The artefact lock coordinates writers on one host. It cannot protect a shared tree across NFS hosts, and dispatched workers skip it. Give concurrent runs separate [run tags](concepts/execution-context.md#namespace-concurrent-runs). If the filesystem cannot lock or a previous run holds the tree, see [Handle an artefact lock](concepts/execution-context.md#handle-an-artefact-lock).

## `--run-tag` covers the test and P&R flows, not every reader

`--run-tag` is accepted by `rb test`, `rb randtest`, `rb regression`, `rb pnr`, `rb pnr-export`, `rb power`, the dispatch job commands and `rb graph results`. Other commands do not see tagged runs:

- `rb wave`, `rb cov`, `rb phys` and other flow commands read the flat `artefacts/<test>/`. Open a tagged trace by path: `artefacts/.runs/<tag>/<test>/dump.fst`. `rb phys` never picks a tagged power run by default; pass `--phys-dir artefacts/.runs/<tag>/<run>`.
- `rb synth` has no tag, so a tagged `rb pnr`, and a tagged `rb power` with `netlist-source: synth`, read the untagged synthesis netlist.
- `rb power-regression` has no tag and reads each P&R run's untagged `artefacts/<run>/`. Run `rb power --run-tag <tag>` per suite instead.
- The hub, the MCP server and `rb graph query` read the untagged `artefacts/graph/results-overlay.json`. Publish a tagged run there with `rb graph results --run-tag <name> -o artefacts/graph`.
- A relative path in `compile-time` builder opts resolves one directory deeper under a tag. Write `${RTL_BUDDY_PROJECT_ROOT}/...`.
- Merged coverage is not namespaced: `--coverage-merge*` writes `<command_root>/cov_dir/` whatever the tag, so merge in only one concurrent run.

## Tool flows delete their previous outputs before running

Copy any outputs you want to compare before rerunning the command. `rb cdc`, `rb synth`, `rb fpga`, `rb pnr`, and `rb power` clear the outputs they are about to write before they invoke the tool, so a failed rerun can leave that output missing. `rb hub` also clears its cached `view.json` and domain map under `.rtl-buddy/cache/`.

- A failed `rb synth` leaves no netlist, so `rb pnr` and `rb power` tell you to run `rb synth` first. `rb fpga` without `--bitstream` removes a previously built `<top>.bit`.
- A rerun that fails early, on a filelist or config error, also leaves nothing. With the backend tool missing, only `rb synth` and `rb pnr` still clear.
- A previous output that cannot be deleted (permissions, or a directory where the file belongs) fails the run with a fatal error. Fix the permissions or remove it by hand.
- A `pnr` run failed by `gds-mode: strict` removes the GDS, PNG and report but keeps the routed DEF, netlist, SDC and ODB.

Runs of different commands with the same name share one artifact directory. Give an FPGA run and a power run different names; both write `power.rpt`.

## local-parallel enforces only the job count

If the submitting process was killed with `SIGKILL`, its `rb _test-job` children can keep running. Find and stop them before rerunning. If concurrent tests use too much memory, [lower the local job count](concepts/dispatch.md#run-on-one-host).

## Preprocessors run in every dispatched job

If a dispatched test generates a file twice, make its `preproc` safe to run in both the build and simulation jobs. Write shared generated inputs under `artifact_dir` and files specific to one run under `run_artifact_dir`. See [compile concurrency](concepts/dispatch.md#compile-several-builds-at-once) for safely updating shared inputs.

## Simulation jobs reuse the build stamp

If Slurm compiled the design but a simulation gets `compile.build_stamp_rejected`, compare the build inputs on both nodes. A hook that writes different bytes on the simulation node can cause the failure. See [Troubleshoot builds](concepts/dispatch.md#troubleshoot-builds) for the error and recovery steps.

## Slurm memory advice depends on accounting samples

If a short run produces no memory advice, check whether it finished within one task accounting interval. RTL Buddy requests one-second samples unless you set `--acctg-freq` in `sbatch-args`. Use representative runs that last long enough to measure their peak.

## Generated `run.f` files are checkout-specific

rtl_buddy writes sources, `+incdir+` and `-y` directories as absolute paths. Do not commit or copy `run.f` between checkouts, and spell a checkout's path the same way every time, because path spelling affects compile keys.

- An include directory whose path contains `+` stays relative, because filelist parsers read `+incdir+a+b` as two directories. rtl_buddy warns `filelist.incdir_unrepresentable`. Remove the `+` from the path.
- A path containing whitespace is quoted, which Icarus's `-f` parser does not understand. Keep whitespace out of checkout paths.

## Mount paths must match across cluster nodes

On a cluster with different mount paths per node, a build stamp from one node may not validate on another. Outside `--dispatch` the result is a recompile. Under `--dispatch` the simulation job fails with `compile.build_stamp_rejected` naming the path that differed (see [Simulation jobs reuse the build stamp](#simulation-jobs-reuse-the-build-stamp)). Spell the project root the same way on every node. `shared-build-root` removes the dependence on the root's spelling, but paths outside it, such as the toolchain's real path, must still match.

## Shared-build stamps track dependencies differently per simulator

A build stamp decides whether a shared build can be reused.

- **Verilator** tracks the headers, libraries, standard includes and binary it reports consuming. Inputs under the project root are compared by content hash; inputs outside it, and any single input above 64 MB, by size and mtime.
- **VCS, Icarus and xezim** report no dependencies, so their stamps list every file in each `+incdir+` and `-y` directory and compare content. Adding, removing or editing a file there rebuilds, even one nothing includes. Verilator also compares that listing by file name.

The listing skips dot-directories, `artefacts/`, `obj_dir*`, a coverage run's `cov_dir/` and HTML/Coverview reports, and rtl_buddy's own outputs, including every `rtl_buddy.log`, so a project directory with one of those names under an include path is not tracked. An `+incdir+` on a large tree slows every reuse check.

Do not point `+incdir+` at a directory a simulator or tool writes into: its scratch files change the listing and every run recompiles.

Environment variables, undeclared tool inputs and symlinked subdirectories are not tracked. For VCS, Icarus and xezim, an include resolved relative to the including file is also untracked. Force a compile with `--rebuild` after editing any of these.

## xezim builds read sources at run time

A xezim `simv` is a wrapper that re-reads the sources each run, through a copy of `run.f` kept in the build directory. With `shared-build-root`, a build compiled in one checkout reads that checkout's sources when another checkout reuses it, so removing the first checkout breaks the reuse. Pass `--rebuild` after moving or deleting a checkout.

## Shared-build locking

An advisory `flock` on `<shared directory>/.rb-build.lock` serialises concurrent processes populating one shared build. A waiting process logs `compile.build_lock_wait` every few minutes.

- On an NFS mount with `nolock`, `local_lock=flock` or `local_lock=all`, the lock is process-local and succeeds without warning, so it does not protect across nodes.
- Delete a shared build tree between runs, never during one; the lock file lives inside it.
- Where the filesystem cannot lock, the run warns `compile.build_lock_unavailable` and compiles unserialised.

Unshared builds have no lock, so do not run such a suite twice at once.

## Slurm serialises build jobs of the same suite

Build jobs of one suite run one at a time per user, [job tag](concepts/dispatch.md#tag-job-names-for-one-caller) and cluster, so an unrelated run of the same suite under the same tag, or both untagged, waits for an earlier one (`dispatch.build_job_deduped`). `--run-tag` does not separate them. Two users, or two runs under different job tags, sharing a tree rely on the [flock](#shared-build-locking). A federation with `DependencyParameters=disable_remote_singleton` does not serialise across clusters; pin one with `-M`. See [Troubleshoot builds](concepts/dispatch.md#troubleshoot-builds) for a build job that stays `PENDING`.

## A different rtl_buddy version does not reuse shared builds

Build stamps written by another rtl_buddy version do not validate, so each build directory recompiles once, and repeatedly while hosts of one cluster run different versions. Use `--rebuild` to compile regardless, not a manual delete of `artefacts/.shared-builds/`.

## Yosys-backed flows do not support whitespace in paths

Yosys scripts split on whitespace and treat `#` as a comment, and quoting does not group a path. Keep design and artifact paths for synthesis and FPV free of whitespace. `fpv.yaml` parameter validation also rejects whitespace, `;` and `#`. String-valued parameter overrides need SystemVerilog quotes inside the YAML scalar.

## Static-lifetime functions corrupt the netlist under the slang frontend

Calls to a module-level `function` or `task` without `automatic` can share argument storage under yosys-slang. The resulting netlist can have conflicting drivers or lose logic even when simulation passes. With the slang frontend, synthesis fails on declarations by default. Add `automatic`, or use `static-functions: warn` while correcting declarations. [Synthesis checks and scan limits](concepts/synthesis.md#gate-static-lifetime-subroutines)

## read_verilog drops an interface instance's own port connections

Yosys can exit 0 after warning that it could not find an interface instance for a child module. A clock or reset on the interface can then be undriven. Use `frontend: slang` and give a synthesis top with interface ports a flat-port wrapper. If you stay on `read_verilog`, set `unresolved-interfaces: error` for interfaces with port connections. [Synthesis](concepts/synthesis.md#gate-unbound-interface-instances)

## An overridden blackbox needs a LEF and Liberty master under OpenROAD

If a port-only blackbox has no physical and timing library views, overriding its parameters can make OpenROAD reject the structural netlist with `STA-0171`. Supply LEF and Liberty, or use the module's default parameters. [Instance a parameterised block](concepts/pnr.md#instance-a-parameterised-block)

## OpenROAD drops constant assigns inside submodules

A constant `assign` inside a submodule can disappear when OpenROAD links a hierarchical netlist. A pad enable or other input then floats in the routed netlist. Check with gate-level simulation or whole-chip LVS. Flatten in synthesis with `tool_overrides: {yosys: {synth_args: "-flatten"}}` so P&R can tie the constant off. rtl_buddy#1132 tracks this.

## An antenna violation left after repair does not fail `rb pnr`

Before sign-off, look for `VIOLATED` in the run’s `drt_antennas.rpt`. `rb pnr` can report `PASS` when antenna violations remain after repair. A sign-off antenna check or a shuttle’s precheck fails on them. To spread out the wires, reduce the routing layers’ capacity with `routing-layer-adjustment`. rtl_buddy#1133 tracks this issue.

## Unknown synthesis overrides are ignored after a warning

If `synth_tool_config.unknown_override` appears, check that the keys in `tool_overrides` use snake case, such as `plugin_path` and `single_unit`. Unknown keys use the default. A block that is not a mapping, or non-Boolean `single_unit` and `best_effort_hierarchy`, fails configuration. [Synthesis](concepts/synthesis.md#systemverilog-frontend)

## The mapped-run ABC script leaves out two steps of Yosys' default

The default Liberty-mapped script omits `&fraig -x`, which can stall on deep arithmetic, and `dc2`, which turns log-depth carry networks into ripple chains. To try the Yosys default, set `abc-script: "strash; &get -n; &fraig -x; &put; scorr; dc2; dretime; strash; &get -n; &dch -f; &nf {D}; &put"`. rtl_buddy#973 tracks this deviation. [ABC settings](concepts/synthesis.md#choose-the-mapped-run-abc-script)

## Wide adders map as ripple chains unless `synth-args` has `-noabc`

Yosys runs an earlier generic ABC pass with `dc2`. Leaving `dc2` out of the mapped-run script cannot undo that pass. Add `-noabc` to the effort's `synth-args` to keep the initial log-depth carry networks. [ABC settings](concepts/synthesis.md#choose-the-mapped-run-abc-script)

## Prefix adders off the critical path ripple under `abc-script: default`

ABC's default area recovery can turn `+/choices/` adders into ripple chains when they are off the module's critical path. Use `abc-script: delay` to retain log depth. A run with an explicit `+/choices/` map already selects `delay` when the script is unset. [Prefix adders](concepts/synthesis.md#keep-prefix-adders-log-depth-with-the-delay-preset)

## OpenROAD's legalizer blocks a rotated macro's unrotated footprint

The default legalizer can reject cells in the unrotated footprint of a macro turned by 90 degrees (OpenROAD#11735). RTL Buddy keeps that footprint empty during global placement by default. For macros turned by a floorplan entry or early hook, use `placement.rotated-macro-footprint: diamond-legalizer` to legalize using the actual footprint. It overrides the stage's `placement.legalizer`. Set `none` to disable both workarounds.

## Global route enters a rectilinear block's inner-edge pins through the block

OpenROAD's global router can route through a block to reach an inner-edge pin because it chooses the entry side from the bounding box (OpenROAD#12544). The parent can overflow (`GRT-0116`) or short after detailed routing. Abut the pin to its partner so it needs no route, or use an outer edge. [Use a rectilinear block in a parent](concepts/pnr.md#build-a-rectilinear-block)

## Diamond search stays on for the rest of an OpenROAD session

After one diamond-search legalization, later legalizations in the same session also use it, even with the stage setting unset. An explicit return to negotiation fails at setup. Use `stages: true` to change engines between stages. [Choose the legalizer per stage](concepts/pnr.md#choose-the-legalizer-per-stage)

## A hardened block's timing model stops a forwarded clock

An ordinary clock-to-output timing arc stops clock propagation through a hardened block. In a chain, downstream blocks can be left unclocked. Use [`abstract: {forwarded-clocks: arc}`](concepts/pnr.md#forward-a-clock-through-a-hardened-block), or declare each forwarded clock on its output in the parent's SDC.

## CTS puts a buffer in front of every input pin on a clock net

Clock tree synthesis treats a clock-forwarding buffer's input as another sink. Its output then picks up delay from the clock tree. Use [`cts-root-taps`](concepts/pnr.md#forward-a-clock-with-a-root-tap) to keep that input on the root net.

## CTS stops on a dont-touch instance whose input is on a clock net

CTS fails with `ODB-0370` if it tries to move an input pin of a [dont-touch](concepts/pnr.md#keep-instances-unchanged) instance. For a buffer that forwards the clock, name its input in [`cts-root-taps`](concepts/pnr.md#forward-a-clock-with-a-root-tap).

## `repair_design` does not repair the slew at an output port

A long net to an output can remain slow even with `set_max_transition` on the port. Without an SDC limit the port does not appear in the counts. Set the limit and use `buffer-ports: {outputs: true, hold-outputs-at-pins: true}`. [Output slew](concepts/pnr.md#check-and-repair-slew-at-output-ports)

## A `pin-constraints` file must not constrain a port that has an exact pin

A `set_io_pin_constraint -region` that excludes an exact pin can cause `PPL-0107` on another pin. Leave exact pins out of `pin-constraints`. If every signal port has an exact pin, the flow skips `place_pins` and those constraints have no effect. [Place IO pins](concepts/pnr.md#place-io-pins)

## Session state does not cross a P&R stage boundary

Staged runs and post-route rounds start new OpenROAD sessions. Tcl procedures, in-memory timing and wire settings, and the resizer's state do not carry over. Put required settings in a `session` hook, and account for their effect on earlier steps. For example, moving `set_wire_rc` from `after-cts` to `session` also changes placement. [Run Tcl hooks](concepts/pnr.md#run-tcl-hooks)

## A staged P&R run can differ from a one-session run

Compare at the same `threads:`. A staged run loses resizer state, so a hook that calls `buffer_ports` or `repair_design` can affect later repairs differently. A one-session hook can also see newly created supply ports as signal ports (OpenROAD#11850); the final outputs reclassify them. RTL Buddy sorts supply ports last in the powered netlist and abstract Liberty, or warns `pnr.supply_order_unverified` if it cannot verify the order. Without `rcx-rules`, restored route guides can omit pins (`EST-0026`) and change the final slack.

## Post-route repair works around OpenROAD routing failures

If a round warns `pnr.post_route_eco_unguarded` and then fails with `RSZ-0074`, use `post-route-repair.reroute: full`. The failing ECO round is set aside. Repair rounds use fresh sessions to avoid `DRT-0218`. The flow orders repair and reroute to avoid `RSZ-0074` on split nets and `GRT-0229` when the router receives the same change twice. [Post-route repair](concepts/pnr.md#post-route-repair-rounds)

## Post-route hold repair drops the extracted parasitics of a net it leaves unchanged

An ECO hold repair can try a buffer, undo it, and leave that net on a slower estimate. The endpoint appears to pass until extraction reports the original hold miss again. The [two-pass hold repair](concepts/pnr.md#post-route-repair-rounds) works around that. With OpenROAD older than 26Q2 or signal RC set per technology, both passes use the session's RC. `pnr.log` identifies that case.

## Post-route `repair_design` sizes its buffering on the placement estimate

A net can violate the extracted slew or capacitance limit and still look good to the buffering step, which uses placement wire RC. When the electrical round is kept, `pnr.electrical_round_unseen` names these pins. Inspect `post_route_repair.electrical_round.unseen`, then raise `post-route-repair.repair-design.wire-rc` toward the extracted RC or limit wire length during placement. [Electrical repair](concepts/pnr.md#repair-electrical-violators-after-routing)

## A setup margin repair reports RSZ-0062 on a design with borrowing latches

A borrowing latch has setup slack of 0, so a positive `setup-margin` counts it as violating even when it has time left to borrow. OpenROAD can then warn `RSZ-0062`. Check `wns_setup_ps` for an actual negative slack and `latch_borrow_margin_ps` for the tightest latch. Set `setup-margin: 0` or omit the margin to avoid the warning. [Latch timing reports](concepts/pnr.md#read-setup-slack-on-a-design-with-latches)

## One setup repair call can stop with endpoints under the margin

On OpenROAD 26Q4, `repair_timing -setup` ends a pass after its first 1,000 iterations when two checks 100 iterations apart each show total negative slack improving by less than 0.01 % of the pass's starting value. Total negative slack counts slack below zero, not below the setup margin, so:

- once it reaches zero, the call stops with endpoints between zero and the margin left;
- before that, iterations on endpoints that earlier fixes already lifted above zero count as no progress, and the call can stop with negative endpoints left.

A further call starts its count again and repairs them. ORFS makes one call; `rb pnr` repeats each setup repair while endpoints remain under the margin and the call made progress, up to `setup-repair-calls` (default 3). See [Repeat setup repair until the margin is met](concepts/pnr-timing.md#repeat-setup-repair-until-the-margin-is-met). The default returns to one call once the supported OpenROAD versions finish a margin in one call (rtl-buddy/rtl_buddy#1161).

## Corners share one SDC mode on an OpenROAD without modes

Before OpenROAD 26Q4, P&R warns `pnr.corner_modes_unsupported` and shares one SDC mode across corners. Generated-clock latencies are therefore shared, per-corner `constraints:` fail with `pnr.corner_constraints_unsupported`, and checkpoints lack per-corner SDCs. A shared macro Liberty can log `STA-1140`, which is harmless when separate corner files share a library name. Upgrade OpenROAD or run each corner on its own platform. [Sign off at several corners](concepts/pnr.md#sign-off-at-several-corners)

## rb power times every corner in one SDC mode

To get a power estimate with one corner’s own timing constraints, run `rb power` on a single-corner platform and set `constraints:` to `<top>.<corner>.routed.sdc`. On a multi-corner platform, `rb power` reads one SDC and the routed SPEF once for all corners. The default SDC is the P&R run’s `<top>.routed.sdc`, so every corner uses the primary corner’s generated-clock latencies. The corners after the first reuse the first corner’s reduced parasitics.

## Annotated activity on a macro's outputs is not used

OpenROAD can give a macro's annotated outputs and their loads zero activity if its Liberty has clock-to-output arcs and lacks an `ff` or `latch` group. Disabling timing on the arcs does not fix it. Check `power.trace_activity_unused` or `activity_unused` before relying on the total. The same issue applies to a hardened block's timing abstract. [Trace results](concepts/power.md#check-how-the-trace-was-used)

## An annotated clock is costed at the SDC clock's rate

OpenROAD can account for a slow or stopped simulated clock at its SDC rate. Check `activity_clock_rate` after a SAIF run. Align the testbench clock with the SDC and recapture, or choose the [clock-rate policy](concepts/power.md#check-the-traces-clock-rates) appropriate to the measurement. Convert VCD to SAIF to run the check. Keep the clock in the SDC so timing still uses the required constraints.

## rb saif leaves out names read_saif cannot read

Look for `saif.names_skipped` when expected signals are missing. OpenROAD needs names starting with a letter or `_`, and accepts letters, digits, and `_ $ . [ ]` thereafter. `rb saif` skips unsupported names and the contents of skipped instances. SAIF keywords such as `NET` cannot name an instance. If you supply a SAIF, leave dots in instance names unescaped. OpenROAD looks up `u_a\.u0` with its backslash and misses `u_a.u0`. Give the signal a supported name for simulation, then use [`activity.instance-map`](concepts/power.md#map-renamed-instances) when the database uses a different instance name.

## An unconfirmed dispatched P&R run blocks later runs

A later P&R run of the same configuration is refused while jobs from an earlier [dispatched run](concepts/pnr.md#dispatch-the-stages-to-slurm) may still be queued. Run from a host where `squeue` works. Once the jobs have ended, you can remove the `checkpoints/<run id>/dispatch/` directory named in the refusal.

## `rb phys module` reports no power for an RTL module

If an RTL module name returns no power, use the instance path to sum its leaf cells. See [Roll up a hierarchy](concepts/phys.md#roll-up-a-hierarchy).

## Phys pane and schematic selections cross only within one hierarchy

Selections between the `/phy` pane and the `/sch` schematic are paths rooted at the physical model's top. A `/sch` showing a testbench around the DUT, or another design, selects nothing, with no message. Open the schematic on the synthesis `top:`. See [Physical Metrics](concepts/phys.md#browse-the-model-in-the-hub).

## Graph-pane heat attributes a leaf to the nearest instance the graph knows

The `/gph` heat overlay rolls per-instance power up to the enclosing RTL module using the graph's design tier, so it is only as fine as that tier is complete.

- If the run's `top:` is a wrapper the graph was not built for, or the graph was narrowed with `rb graph build --model`, no leaf power can be attributed. The pane paints cells and area only.
- A row whose path runs through a level the graph lacks goes to the deepest level it has, which over-attributes that module.
- A module's power is summed over every instantiation, while its cells and area are counted once.

See [Design Knowledge Graph](concepts/graph.md#physical-heat-on-the-graph).

## Graph coverage source changes attribution

A merged LCOV `.info` attributes coverage by file, so every module declared in one file gets the same totals. For per-module attribution use the default `--coverage auto`, or `--coverage model`.

## A cocotb test over an opted-out model keeps a dangling DUT edge

`graph: false` in `models.yaml` withdraws every config-tier edge into the model's hierarchy, but the cocotb edge to `module:<toplevel>` still names the DUT and appears in the `merge.dangling` list of `graph-meta.json`. Opt out only models that no cocotb test runs against, or give the model a `top:`.

## Compilation-unit bind requires the slang frontend

Yosys's native `verilog` frontend does not resolve a top-level `bind`, so no formal cells elaborate. rtl_buddy fails a property-based proof that would otherwise pass vacuously. Set `frontend: slang` and configure the yosys-slang plugin. Inline assertions do not need this. See [Formal Property Verification](concepts/fpv.md).

## Verify that `anyconst` elaborates

Some yosys-slang builds drop `(* anyconst *)` without producing a `$anyconst` cell. The signal then varies freely each cycle and can invalidate symbolic-index proofs. Check the elaborated design before relying on it:

```bash
yosys -p 'read_slang ...; prep -top dut; select -assert-min 1 t:$anyconst'
```

Use a behavioral reference model when portable data-integrity checking matters.

## FPV COI analysis is best-effort

A cone-of-influence Yosys failure logs `fpv coi_yosys_failed`, omits COI data, and does not fail a successful proof. If COI numbers disappear, read `artefacts/<name>/coi.log` and check `cfg-fpv-tools[].opts.plugin-path` or `RTL_BUDDY_SLANG_PLUGIN`.

## A simulation-only mutation campaign ignores `top`

Only the FPV oracle elaborates a top; the simulation oracle runs the suite's own testbenches. A `mut.yaml` that declares `top:` without `verify.fpv_config` warns `mut_config.top_override_unused` and scores every mutant unchanged. Remove the field, or add the FPV oracle it is meant to root. See [Mutation Testing](concepts/mut.md).

## FPGA bitstream generation relaxes two I/O DRCs

Vivado downgrades NSTD-1 and UCIO-1 for bitstream generation. `drc.rpt` retains their original severity. Add the missing `IOSTANDARD` and `LOC` constraints before programming hardware.

## FPGA timing is optional unless gated

A completed route can report `PASS` with negative slack. Set `require-timing-met: true` to fail it on a timing miss. A missing result (`timing_met: null`) cannot trigger the gate. [Read timing results](concepts/fpga.md#read-timing-and-quality-results)

## pywellen must stay within 0.25.x

`rb wave` annotations and `rb saif` depend on pywellen's API, which changes on each pre-1.0 minor release. The supported range is `>=0.25.6,<0.26`. Outside it, the command fails with `pywellen.api_missing`, naming the installed version and the range. Install a version in the range.

## `rb nvim-install` requires git and network access

The default install clones a pinned `rtl-buddy-nvim` revision. On an air-gapped system, pass a local checkout with `rb nvim-install --source /path/to/rtl-buddy-nvim --ref <ref>`. The pinned plugin must speak the hub protocol shipped by rtl_buddy.

## The viewer distribution and executable have different names

Install the `rtl-buddy-sch` distribution; rtl_buddy invokes its `rtl-buddy-view` executable:

```bash
uv tool install rtl-buddy-sch
```

`rb tool-check --explain rtl-buddy-sch` accepts the alias but reports the tool key `rtl-buddy-view`. `rb graph build` needs viewer 0.4.0; other viewer-backed commands need 0.3.0, and `rb tool-check` marks only `rb graph` as `outdated` below 0.4.0.

## Verible lint findings are on stderr

`verible-verilog-lint` writes findings to stderr and signals findings through its exit code. A pipeline that reads only stdout sees nothing. Capture stderr, or use `rb lint`, which scans both streams.

## `rb release` keeps every name a clear file uses

A local called `count` in a readable testbench prevents renaming `count` in design files. Use the preserved interfaces and a package for testbench types. References to other design units require `testbench.allow-design-refs`; the manifest reports separately forced-clear units under `forced_clear_units`. [Which names are kept](concepts/release.md#which-names-are-kept)

## `rb release` cannot obfuscate token-pasted macro names

A token paste that assembles a name, or a macro string quote, can change meaning after obfuscation. Rewrite the macro or set `obfuscate: false` for its file with a reason. For token pastes, `obfuscation.token-paste: preserve` keeps the component and resulting names. A double backtick that just delimits an argument is allowed.

## Verible picks new obfuscated names on every run

Verible uses a fresh name map each run unless given one. Keep every `maps/<version>.map` so `rb release --reproduce` can rebuild an earlier release with its original names. [Reproducing a release](concepts/release.md#reproducing-a-release)
