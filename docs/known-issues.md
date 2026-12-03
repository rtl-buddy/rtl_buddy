---
description: Current rtl_buddy limitations, surprising behavior, and required workarounds, grouped by workflow.
---

# Quirks & Known Issues

Find limitations and workarounds by workflow, from CDC and simulation through dispatch, synthesis, formal, FPGA and tools.

## XPM CDC macros require rtl-buddy-cdc 0.4 or later

rtl-buddy-cdc 0.3.x treats `xpm_cdc_*` instances as dual-clock blackboxes. It reports `CDC-BBX` and drops their crossings from the report and domain map. Waivers hide the finding but do not recover the crossings. Upgrade with `uv tool install -U rtl-buddy-cdc`.

## Filelist `+incdir+` needs rtl-buddy-cdc 0.7 or later

`rb cdc` and the hub's domain-map build pass each `+incdir+` to rtl-buddy-cdc as `--incdir`, but only when `rtl-buddy-cdc lint --help` lists that option (rtl-buddy-cdc#311, released after 0.6.0). An older analyzer gets no include directories, and the run warns `cdc.filelist_incdirs_unsupported`, naming the directories. A header that resolves only through one of them then fails with `Cannot find include file`. Upgrade with `uv tool install -U rtl-buddy-cdc`, write the `` `include `` path relative to the including file, or use the `vivado` cdc tool.

## Coverage totals are per elaboration by default

Verilator scores each coverage point once per module elaboration. If a suite builds the same RTL under different defines or parameters, a block can look short on coverage when it is fully covered once the copies are collapsed.

- `rb cov summary` and merged totals report the per-elaboration figure.
- For the collapsed figure, read `source_totals`: the `run (source)` row of `rb cov summary`, `rb cov summary --by-source`, `--coverage-source-summary` on `test` and `regression`, `--coverage-dir-summary`, or the `/cov` pane's `figures` picker.

See [Coverage](concepts/coverage.md#per-elaboration-vs-source-point-figures).

## Coverage uses the platform builder

Coverage collection and labels use the platform-selected builder, even when a suite or test selects another `builder:`. A mismatch can mislabel or misparse coverage. Pass `--builder <name>` for the run, or make that builder the platform default. See [YAML Formats](reference/yaml.md).

## xezim coverage figures differ from xezim's own report

rtl_buddy scores a xezim toggle bit as hit only when it both rose and fell, while xezim counts each direction as a point, so `T:` reads lower than xezim's toggle percentage. Line points are statements, so a line holding two statements counts twice. LCOV and HTML hold line and branch only. See [Collect coverage with xezim](concepts/coverage.md#collect-coverage-with-xezim).

## Coverage merging runs in the submitting process without a Slurm backend

Under `--dispatch slurm` the coverage tail (merge, model build, LCOV exports and manifest) runs as one job sized by `cfg-dispatch.coverage` (see [Run the coverage tail as a job](concepts/dispatch.md#run-the-coverage-tail-as-a-job)). Without dispatch, and under `--dispatch local-parallel`, it runs in the process that invoked `rb`.

- A few hundred inputs can peak in the gigabytes. A memory cap on that host can kill the merge; coverage then reports `FAIL` and the command exits 1 (see [Read a failed merge](concepts/coverage.md#read-a-failed-merge)).
- The merge has no time limit unless `cfg-coverage` sets `merge-timeout`, so a hung merge hangs the run.

Without Slurm, run the coverage command on a host with the memory it needs.

## An orphaned coverage job is only found within its own artefact tree

Under `--dispatch slurm` a coverage tail job whose head died is recorded in the artefact root's `.dispatch/coverage/` and found by the next Slurm run there (see [Interrupted runs](concepts/dispatch.md#interrupted-runs-warn-cancel-adopt)). `cov_dir/` is shared by every `--run-tag`, so a job orphaned under another tag, or untagged, is not seen and can still write `cov_dir/` during this run. Runs without a Slurm backend, including every `rb randtest -r` replay, do not check at all. Cancel a leftover `rb:coverage` job by hand (`scancel`) before re-running coverage in that directory.

## Verilator randomized runs may not reproduce

Verilator can behave differently for the same random seed. When reproducibility matters, use VCS with `-xlrm hier_inst_seed` and give instances stable explicit names. If VCS does not write `HierInstanceSeed.txt` in the simulation directory, rtl_buddy warns `sim.hier_seed_missing` and cannot record the seed. The verdict is unchanged.

## ccache entries of a Verilator build stay with its build directory

rb sets `CCACHE_NAMESPACE` to the absolute build directory of each compile of a Verilator builder (an executable named `verilator*`, which rb passes that directory as `--Mdir`, or `simulator-family: verilator`), unless the environment already sets it.

- Verilator's `verilated.mk` compiles through ccache (`OBJCACHE ?= ccache` when Verilator's build found ccache) and, for a design that splits into several C++ files, builds a precompiled header. Clang records the absolute paths of the headers in it, and ccache does not hash the build directory.
- Without a namespace, a build in another directory (another test, a shared build, another checkout) can take that header from the cache. Once the first directory is rebuilt with another design, the build stops with `fatal error: file '<other dir>/V<top>__Syms.h' has been modified since the precompiled header 'V<top>__pch.h.fast.gch' was built`.
- The cost: ccache reuses Verilator's runtime objects (`verilated.o` and the like) only within one build directory, not across them.
- ccache before 4.8 ignores `CCACHE_NAMESPACE` and can still fail this way. There, set `CCACHE_DISABLE=1` for `rb test`.
- An empty `CCACHE_NAMESPACE=` in the environment shares the cache across directories again, with the failure above.

rb drops the namespace once Verilator or ccache keeps a precompiled header to the directory that built it; rtl_buddy#1083 tracks that.

## Tool-path fallback can select another installation

A configured tool directory wins only when it contains the requested executable. Otherwise rtl_buddy may use a matching executable on `PATH` and warns once per process. After changing `root_config.yaml`, `.rtl-buddy/.env` or the environment, restart long-running `rb hub` and `rb mcp` processes.

## Hook scripts are not normal standalone scripts

`sweep` and `preproc` hooks run with the invocation directory as CWD and `__name__ == "__rtl_buddy_hook__"`. Use the injected `suite_dir`, `artifact_dir` and `run_artifact_dir` paths, and do not put required logic behind `if __name__ == "__main__":`.

Python `print()` output is captured as `hook.stdout` events, but child-process output bypasses the capture, so capture it and print it. See [Plugins](concepts/plugins.md).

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

Artifact-writing commands take `<artifact_root>/.rtl-buddy.lock` and fail at once if another process on the same host holds it.

- A lock left by a dead process on this host is reclaimed by the next run with the warning `artifact_lock.reclaimed`. A lock from another host is never reclaimed; clear it by hand once that machine is idle.
- The lock does not coordinate different NFS hosts. Dispatched worker jobs skip it, so do not start another command against a tree with a dispatch run in flight.
- A filesystem that cannot `flock` fails with `cannot lock this artefact tree`.

Give concurrent runs of one suite a [`--run-tag`](concepts/execution-context.md#namespace-concurrent-runs) so each locks its own tree.

## `--run-tag` covers the test and P&R flows, not every reader

`--run-tag` is accepted by `rb test`, `rb randtest`, `rb regression`, `rb pnr`, `rb pnr-export`, `rb power`, the dispatch job commands and `rb graph results`. Other commands do not see tagged runs:

- `rb wave`, `rb cov`, `rb phys` and other flow commands read the flat `artefacts/<test>/`. Open a tagged trace by path: `artefacts/.runs/<tag>/<test>/dump.fst`. `rb phys` never picks a tagged power run by default; pass `--phys-dir artefacts/.runs/<tag>/<run>`.
- `rb synth` has no tag, so a tagged `rb pnr`, and a tagged `rb power` with `netlist-source: synth`, read the untagged synthesis netlist.
- `rb power-regression` has no tag and reads each P&R run's untagged `artefacts/<run>/`. Run `rb power --run-tag <tag>` per suite instead.
- The hub, the MCP server and `rb graph query` read the untagged `artefacts/graph/results-overlay.json`. Publish a tagged run there with `rb graph results --run-tag <name> -o artefacts/graph`.
- A relative path in `compile-time` builder opts resolves one directory deeper under a tag. Write `${RTL_BUDDY_PROJECT_ROOT}/...`.
- Merged coverage is not namespaced: `--coverage-merge*` writes `<command_root>/cov_dir/` whatever the tag, so merge in only one concurrent run.

## Tool flows delete their previous outputs before running

`rb cdc`, `rb synth`, `rb fpga`, `rb pnr` and `rb power` remove the outputs they are about to write before invoking the tool, and `rb hub` clears the `view.json` and domain map it caches under `.rtl-buddy/cache/`. A failed rerun therefore leaves no output instead of the previous run's. Copy out anything you want to compare first.

- A failed `rb synth` leaves no netlist, so `rb pnr` and `rb power` tell you to run `rb synth` first. `rb fpga` without `--bitstream` removes a previously built `<top>.bit`.
- A rerun that fails early, on a filelist or config error, also leaves nothing. With the backend tool missing, only `rb synth` and `rb pnr` still clear.
- A previous output that cannot be deleted (permissions, or a directory where the file belongs) fails the run with a fatal error. Fix the permissions or remove it by hand.
- A `pnr` run failed by `gds-mode: strict` removes the GDS, PNG and report but keeps the routed DEF, netlist, SDC and ODB.

Runs of different commands with the same name share one artifact directory. Give an FPGA run and a power run different names; both write `power.rpt`.

## local-parallel enforces only the job count

The `local-parallel` backend ignores CPU, memory, time and array settings. `-j` or `cfg-dispatch.jobs` is the only limit, so size it for the heaviest test's memory. `SIGKILL` of the head can orphan `rb _test-job` children; find and stop them. See [Run on one host](concepts/dispatch.md#run-on-one-host).

## Oversized resource groups are split into several arrays

A resource group larger than the cluster's array limit is submitted as several arrays, and `max-jobs-per-array` throttles each one, so peak concurrency is the throttle times the number of slices. With several clusters selected, or no `scontrol` on the submit host, the limit is unknown and sbatch refuses an oversized group; set `cfg-dispatch.max-array-size`. See [Split large groups into several arrays](concepts/dispatch.md#split-large-groups-into-several-arrays).

## Quote dispatch time values

YAML 1.1 reads an unquoted `time: 4:00:00` as an integer, and rtl_buddy rejects it. Quote every `time` value in `resources:`, `compile:` and `modes:` blocks.

## Dispatch build jobs cover the whole suite

One build job compiles every build of a suite. `compile.parallel` runs that many builds at once, but only `cpus` is scaled for you: size `compile.mem` for the concurrent builds and `compile.time` for the longest batch. Each build job reserves `cpus` times `min(parallel, planned tests)`, so set `parallel` to the expected number of distinct builds. See [Compile several builds at once](concepts/dispatch.md#compile-several-builds-at-once) and [Split verilation from the C++ build](concepts/dispatch.md#split-verilation-from-the-c-build).

## Preprocessors run in every dispatched job

Under dispatch, `sweep` runs once on the head. `preproc` runs in the build job and again in every simulation job; where verilation is split off, the verilate job runs it for every config and the build job only for one config per build it still has to make. Make `preproc` idempotent, write shared generated files atomically to `artifact_dir`, and write run-dependent files to `run_artifact_dir`.

With `compile.parallel` above 1, `preproc` for later configs runs while earlier builds compile, so no config's `preproc` may modify an input that another config compiles. Configs with the same compile key share one build, and a hook that rewrites an input per config on one key makes every config after the first fail with `build_job.group_input_drift`. A hook should skip the write when a shared input would not change: a build whose inputs were rewritten while it compiled, even with identical bytes, is compiled again (`build_job.compile_inputs_moved`).

## Simulation jobs reuse the build stamp

A simulation job whose build stamp does not validate, against a build the build job recorded as built, fails with `compile.build_stamp_rejected` instead of recompiling. The usual cause is a `preproc` that writes different bytes on the simulation node. `build_job.group_leader_unstamped` means the first config of a build wrote no stamp, so the others compiled again; fix the directory as for `compile.stamp_write_failed`. There is no per-test opt-out of the shared directory under `--dispatch`. See [Recover when a gated job cannot use the build](concepts/dispatch.md#recover-when-a-gated-job-cannot-use-the-build).

## Design compile errors under dispatch are CompileFail

A design compile error is `CompileFail`; infrastructure failures stay `DispatchFail`. Simulation jobs do not recompile a config the build job recorded as failed, and the row carries the build job's error and logs. Fix the design or the build reservation, not the simulation one.

## Slurm retry reuses artifact paths

A retry overwrites the first attempt's simulation capture and per-job rtl_buddy log. Only `slurm-<tag>-retry<N>.log` stays per attempt, so diagnose retries from the scheduler logs. `max-wait` applies to each attempt. A `--begin` in `sbatch-args` overrides the retry delay, so remove it when you use retry backoff.

## Slurm memory advice depends on accounting samples

rtl_buddy requests one-second task accounting unless `sbatch-args` sets `--acctg-freq`. When the longest run ends within the sampling interval, `MaxRSS` is unreliable and memory advice is suppressed. Reduction advice needs at least 25% savings and floors of five minutes and 128 MB, so a small reservation gets none.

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

A `function` or `task` outside a class declared without `automatic` has one shared storage location per formal, and yosys-slang models this literally. Calls can alias their arguments or leave a net with conflicting drivers, which folds to `x` and can drop a register and everything downstream. Simulation is unaffected, so the defect can go unnoticed.

`rb synth` scans the filelist's sources and included headers before Yosys runs:

- With `frontend: slang`, `static-functions: error` (the default) fails the run. The `verilog` frontend only warns.
- Add `automatic` to the declaration, or set `static-functions: warn` to stage a migration.
- Yosys `multiple conflicting drivers` warnings fail the run unless `conflicting-drivers: allow` is set. Tristate buses are not counted.

The scan reports declarations, so a subroutine with one call site can still fail, and it misses declarations produced by macros or in `-y` directories. A synth.yaml `defines:` that overrides a filelist `+define+` warns `synth.filelist_defines_overridden`. See [Synthesis](concepts/synthesis.md#gate-static-lifetime-subroutines).

## read_verilog drops an interface instance's own port connections

Yosys's `read_verilog` cannot bind an interface instance to a child module's interface port. It warns ``Could not find interface instance for `<inst>' in `<module>'`` and exits 0, and the instance's own port connections are lost: `bus_if b (.clk(clk));` leaves `\b.clk` undriven, so every flop clocked from it loses its clock, with plausible area and timing numbers.

- `unresolved-interfaces` gates the warning. `warn` (the default) logs `synth.unresolved_interface` per instance, `error` fails the run, and `allow` skips the scan.
- `frontend: slang` binds the instance properly, but an interface port on the synthesis top itself needs a flat-port wrapper.

See [Synthesis](concepts/synthesis.md#gate-unbound-interface-instances).

## An overridden blackbox needs a LEF and Liberty master under OpenROAD

The OpenROAD synthesis backend passes a `(* blackbox *)` module that has no LEF or Liberty master to OpenROAD as a port-only stub. An instance that overrides its parameters keeps its `#(...)` list, which OpenROAD's `read_verilog` rejects (`STA-0171`). Give the module a LEF and Liberty, as `blocks:` does for a hardened block, or instance it with its defaults. See [Instance a parameterised block](concepts/pnr.md#instance-a-parameterised-block).

## OpenROAD drops constant assigns inside submodules

OpenROAD's `read_verilog` and `link_design` drop an `assign` of a constant inside a submodule of a hierarchical netlist, so the net it drives is left undriven and P&R ties nothing to it. A pad's output enable or a configuration input fed by such a constant floats in the routed netlist, and only gate-level simulation or LVS of the whole chip shows it. Flatten the netlist at synthesis, for example with `tool_overrides: {yosys: {synth_args: "-flatten"}}`, so the constant reaches the top level, where P&R ties it off. rtl_buddy#1132 tracks this.

## An antenna violation left after repair does not fail `rb pnr`

`rb pnr` repairs antennas after routing but passes when violations remain. They are in the run's `drt_antennas.rpt` as `VIOLATED` lines; a sign-off antenna deck or a shuttle's precheck fails on them. Reduce the routing layers' capacity with `routing-layer-adjustment` to spread the wires, or check the report before sign-off. rtl_buddy#1133 tracks this.

## Unknown synthesis overrides are ignored after a warning

`synth.yaml` `tool_overrides` uses snake_case keys such as `plugin_path` and `single_unit`, unlike the kebab-case names under `cfg-synth-tools.opts`. An unknown key logs the warning `synth_tool_config.unknown_override` and the default is used. A non-mapping block, or a non-boolean `single_unit` or `best_effort_hierarchy`, is fatal. See [Synthesis](concepts/synthesis.md).

## The mapped-run ABC script leaves out two steps of Yosys' default

The `default` ABC script of a Liberty-mapped Yosys run is Yosys' own default Liberty script without `&fraig -x` and `dc2`. ABC's `&fraig -x` SAT sweep does not finish on deep arithmetic, such as a combinational floating-point datapath, and `dc2` rebuilds the log-depth adders, negates and incrementers that `techmap` produces as ripple chains. To run Yosys' default, set `abc-script: "strash; &get -n; &fraig -x; &put; scorr; dc2; dretime; strash; &get -n; &dch -f; &nf {D}; &put"`. rtl_buddy#973 tracks returning to it. See [Synthesis](concepts/synthesis.md#choose-the-mapped-run-abc-script).

## Wide adders map as ripple chains unless `synth-args` has `-noabc`

Yosys `synth` runs its generic `abc` pass before the mapped-run ABC step, and that pass's script includes `dc2`, which rebuilds log-depth adders, negates and incrementers as ripple chains. The mapped-run default script omits `dc2`, but it cannot restore depth the earlier pass removed. Add `-noabc` to the effort's `synth-args` for timing-critical datapaths. See [Synthesis](concepts/synthesis.md#choose-the-mapped-run-abc-script).

## Prefix adders off the critical path ripple under `abc-script: default`

With the `default` mapped-run script, `&dch -f` choices and `&nf` area recovery under the module's one global required time rebuild Kogge-Stone and other `+/choices/` adders off the critical path as ripple chains. A run whose `synth-args` request a `+/choices/` map uses the `delay` preset unless `abc-script` is set. See [Synthesis](concepts/synthesis.md#keep-prefix-adders-log-depth-with-the-delay-preset).

## OpenROAD's legalizer blocks a rotated macro's unrotated footprint

OpenROAD's default legalizer treats a fixed macro turned by 90 degrees (`R90`, `R270`, `MXR90`, `MYR90`) as covering its unrotated width and height from its lower-left corner (OpenROAD#11735). Cells in that footprint but outside the macro are moved out, some far. By default `rb pnr` blocks the footprint during global placement, so the area stays empty. `placement.rotated-macro-footprint: diamond-legalizer` uses the diamond legalizer, which sees the real box, instead, in every stage over `placement.legalizer`; `none` does neither. The workaround acts only when a macro entry turns a macro or a hook before global placement could.

## Global route enters a rectilinear block's inner-edge pins through the block

OpenROAD's global router decides which side of a block a pin is entered from by the block's bounding box (OpenROAD#12544). A pin on an inner edge of a [rectilinear block](concepts/pnr.md#build-a-rectilinear-block) is then entered from the far side, through the block, and the parent overflows (`GRT-0116`) or shorts after detailed route. A pin that abuts its partner across the seam needs no route and is unaffected. Abut such pins, or keep the block's pins on its outer edges.

## Diamond search stays on for the rest of an OpenROAD session

Once `detailed_placement -use_diamond_legalizer` runs, every later legalization in that OpenROAD session uses diamond search. That includes calls without the option and OpenROAD's own, such as the one after antenna repair inserts diodes. So in a one-session run, the stages after the first one `placement.legalizer` sets to `diamond` use diamond search too, including stages it leaves unset. A one-session run that sets a later stage to `negotiation` fails at setup and names the stages. Run with `stages: true` to give each stage its own session; see [Choose the legalizer per stage](concepts/pnr.md#choose-the-legalizer-per-stage).

## A hardened block's timing model stops a forwarded clock

OpenSTA's `write_timing_model` writes a block's clock output as clock-to-output arcs: `rising_edge` and `falling_edge` related to the output itself when the SDC declares a generated clock on it, related to the clock input when it does not. Static timing does not propagate a clock through either, so a parent that instances such blocks in a chain sees the clock stop at the first block's clock input. Harden the block with [`abstract: {forwarded-clocks: arc}`](concepts/pnr.md#forward-a-clock-through-a-hardened-block), which rewrites the output's arcs as one combinational arc, or restate the clock on each instance's output in the parent's SDC.

## CTS puts a buffer in front of every input pin on a clock net

TritonCTS treats each input pin on a clock net as a sink and moves it behind a buffer it inserts. A buffer that forwards the clock to an output port then sits behind part of the tree, so the forwarded clock's delay depends on the tree, and on a dont-touch buffer CTS stops with `ODB-0370`. OpenROAD has no option to leave one pin on the root net: `set_cts_config -skip_nets` skips whole nets. Name such pins in [`cts-root-taps`](concepts/pnr.md#forward-a-clock-with-a-root-tap), which takes them off their net around CTS.

## CTS stops on a dont-touch instance whose input is on a clock net

TritonCTS moves every input pin on a clock net it buffers behind a buffer it inserts, and OpenROAD cannot reconnect a pin of a dont-touch instance, so `clock_tree_synthesis` stops with `ODB-0370`. A buffer that forwards a clock to an output port hits this once it is in [`dont-touch`](concepts/pnr.md#keep-instances-unchanged). Name its input pin in [`cts-root-taps`](concepts/pnr.md#forward-a-clock-with-a-root-tap), which takes the pin off its net around CTS and clears the mark for those steps only.

## `repair_design` does not repair the slew at an output port

OpenROAD's `repair_design` checks a net that ends at an output port only at its driver, so a long net to an output pin keeps its slew even when the SDC sets `set_max_transition` on the port. A port has no limit unless the SDC sets one, so without it the electrical counts do not list the pin either. Set the limit in the SDC and buffer the outputs with `buffer-ports: {outputs: true, hold-outputs-at-pins: true}`; see [Check and repair slew at output ports](concepts/pnr.md#check-and-repair-slew-at-output-ports).

## A `pin-constraints` file must not constrain a port that has an exact pin

rb leaves exact pins out of the `floorplan.pins` side and group rules but does not read the `pin-constraints` file. A `set_io_pin_constraint -region` there that holds an exact pin outside the region fails `place_pins` with `PPL-0107`, reported on another pin. When every signal port has an exact pin, `place_pins` is skipped and the file's constraints have no effect. See [Place IO pins](concepts/pnr.md#place-io-pins).

## Session state does not cross a P&R stage boundary

Each stage of a staged run, and each post-route repair round and the `finish` stage of a run with `post-route-repair`, is a new OpenROAD session. It reads the previous stage's database, SDC and saved flow variables. Anything an earlier session held only in memory is gone: Tcl variables, procedures and `rename` wrappers, `set_wire_rc`, `set_layer_rc` and `set_dont_use` from a hook, STA settings outside the SDC, and the resizer's state. rb warns `pnr.hook_commands_not_kept` when a hook redefines an existing command, and logs `pnr.hook_commands_added` for new ones, which later sessions do not have.

Move such state into a `session` hook, which runs at the start of every session. It then also applies to the steps before its original point: a `set_wire_rc` moved there from `after-cts` also changes placement. See [Run Tcl hooks](concepts/pnr.md#run-tcl-hooks).

## A staged P&R run can differ from a one-session run

A staged run runs the same flow commands as a one-session run and gives identical results at the same thread count, except where OpenROAD carries in-memory state across a stage boundary:

- The resizer keeps state from `repair_design` and `buffer_ports`. A hook that runs one of them in an earlier stage, such as `repair_design -pre_placement` in `after-pins`, can change a later repair. rb's own `buffer_ports` (floorplan) and `repair_design` (place) also run in different stages; the sky130hd template routes identically either way, which does not guarantee it for every design.
- OpenSTA keeps the supply ports `pdngen` creates bidirectional in the session that ran `pdngen` (OpenROAD#11850). The `finish` session re-asserts them as supply ports, so `<top>.routed.v` and a hardened `<top>.lib` do not depend on it, but a one-session hook that runs after `pdngen` sees them as signal ports.
- OpenROAD writes the supply ports after the buses in the session that ran `pdngen` and before them in a session that read the database. rb moves them last, sorted by name, in `<top>.routed.pwr.v` and a hardened `<top>.lib`, so neither depends on it. A file it cannot read that way keeps OpenROAD's order, and the run warns `pnr.supply_order_unverified` naming the file. rtl_buddy#924 tracks removing the rewrite once OpenROAD writes one order.
- Without `rcx-rules`, `finish` times on the global route restored from the route guides, which can miss a few pins (`EST-0026`), so slack can differ slightly. With `rcx-rules` both time the same SPEF.

Compare a staged run with a one-session run at the same `threads:` before relying on it to reproduce one.

## Post-route repair works around OpenROAD routing failures

Each post-route repair round runs in fresh sessions and orders its steps to avoid these OpenROAD 26Q4 failures:

- A repair in the session that ran detailed route makes the next detailed route fail with `DRT-0218`, so each round reads the routed database in a new session.
- On a routed database, `repair_timing` switches to detailed-routing parasitics and builds buffer trees from global routes that a fresh session rebuilds incompletely, failing with `RSZ-0074` (OpenROAD#11852). An `eco` round therefore replaces OpenROAD's `design_is_routed` with one that answers 0 during its repairs, keeping them on placement parasitics. When `repair_timing` does not call that procedure, rb warns `pnr.post_route_eco_unguarded`; if the round then fails `RSZ-0074`, it is set aside and the result names the fix, `post-route-repair.reroute: full`.
- `global_route -start_incremental` around a resizer command that reroutes by itself delivers each netlist change twice, and a later rip-up fails with `GRT-0229` and `usage=65535` (OpenROAD#11851). A `full` round and the global-route repair run their repairs first and open the incremental route around the legalization only, as ORFS does. An `eco` round, whose repairs do not reroute, opens it before the repairs.
- `repair_timing` on global-route parasitics fails `RSZ-0074` on nets `repair_design` split until they are rerouted, so a repair that runs both legalizes and reroutes between them.

## Post-route hold repair drops the extracted parasitics of a net it leaves unchanged

In an `eco` post-route repair round, the repairs time unchanged nets on the extracted SPEF and the nets they change on a placement estimate. On OpenROAD 26Q4, `repair_timing -hold` tries a buffer at a driver and rolls it back when the driver's slew grows by more than 20% or the worst setup slack drops below the setup margin. The rollback leaves the net on the estimate, although it has the driver and loads it had.

Where the estimate is slower than the extraction, the endpoint behind the net reads as met and the repair skips the rest of its path. The round's extraction then reports the endpoint failing by what it failed before, and every later round repeats this.

An `eco` round therefore repairs hold twice: first without a hold margin and with no signal wire RC, so no estimate is slower than its route, then with the margin at the round's RC. See [Post-route repair rounds](concepts/pnr.md#post-route-repair-rounds). An OpenROAD without `sta::scenes` or the `est::` wire RC commands (before 26Q2), and a session that sets signal wire RC per technology, run both calls at the session's RC, and `pnr.log` says so.

## Post-route `repair_design` sizes its buffering on the placement estimate

A post-route round's `repair_design`, the electrical round's included, finds max-slew and max-capacitance violators on the extracted SPEF, but on OpenROAD 26Q4 it sizes the buffers that repair them on Steiner trees at the placement wire RC. A net whose extraction is far above that estimate is left as it is when the estimate is within the limit less the margin, so a larger margin does not help. It can resize a driver that has a stronger variant, which the timer judges on the SPEF, so a driver at its strongest size, such as a `buf_16` driving a long chain, is the usual case. Running the repair on detailed-routing parasitics instead would build its buffer trees from the global routes, which a fresh session rebuilds incompletely (`RSZ-0074`, see [Post-route repair works around OpenROAD routing failures](#post-route-repair-works-around-openroad-routing-failures)).

When the electrical round is kept, its extraction lists each violator still on its SPEF that the estimate judges within the limit less `electrical-repair`'s margin, each at the scene where its extracted violation is worst; rb warns `pnr.electrical_round_unseen` and records them in `post_route_repair.electrical_round.unseen`. The list leaves out the violators `repair_design` does not repair on any parasitics: ports, and pins on constant-driven, clock, dont_touch, special or abutment nets. Raise `post-route-repair.repair-design.wire-rc` toward the RC the extraction shows, or keep such nets short from the start with `placement.repair-design.max-wire-length`. See [Repair electrical violators after routing](concepts/pnr.md#repair-electrical-violators-after-routing).

## A setup margin repair reports RSZ-0062 on a design with borrowing latches

OpenROAD's `repair_timing -setup -setup_margin` judges each endpoint by its slack. A latch whose data arrives while it is open has a setup slack of exactly 0, so with any margin above 0 every borrowing latch counts as violating, whatever time it has left. The resizer works on each such latch, finds no move that raises its slack, and ends with `[WARNING RSZ-0062] Unable to repair all setup violations`. A real violator is still in the list and still repaired, so nothing is lost but run time; on a design with many borrowing latches the warning is permanent and says nothing. This applies to `post-cts-repair`, `global-route-repair` and `post-route-repair` with a `setup-margin`.

To tell it from a real violator:

- The run's `wns_setup_ps` is not below 0: a real violator leaves a negative worst slack.
- `latch_borrow_margin_ps` is the latches' real margin, and `latch_borrow.rpt` has each latch's; see [Read setup slack on a design with latches](concepts/pnr.md#read-setup-slack-on-a-design-with-latches).

To avoid the warning, leave `setup-margin` unset or 0 on a design whose latches borrow. The fix, a resizer that measures a latch's margin to its closing edge or leaves borrowing latches out of the margin, belongs in OpenROAD.

## One setup repair call can stop with endpoints under the margin

On OpenROAD 26Q4, `repair_timing -setup` ends a pass after its first 1,000 iterations when two checks 100 iterations apart each show total negative slack improving by less than 0.01 % of the pass's starting value. Total negative slack counts slack below zero, not below the setup margin, so:

- once it reaches zero, the call stops with endpoints between zero and the margin left;
- before that, iterations on endpoints that earlier fixes already lifted above zero count as no progress, and the call can stop with negative endpoints left.

A further call starts its count again and repairs them. ORFS makes one call; `rb pnr` repeats each setup repair while endpoints remain under the margin and the call made progress, up to `setup-repair-calls` (default 3). See [Repeat setup repair until the margin is met](concepts/pnr.md#repeat-setup-repair-until-the-margin-is-met). The default returns to one call once the supported OpenROAD versions finish a margin in one call (rtl-buddy/rtl_buddy#1161).

## Corners share one SDC mode on an OpenROAD without modes

`rb pnr` gives each corner its own SDC mode only on an OpenROAD that can switch back to an earlier mode, 26Q4 or newer. On an older one, such as 26Q2, every corner is timed in one mode and rb warns `pnr.corner_modes_unsupported`:

- A generated clock's latency comes from one corner at every corner, so a forwarded clock can be timed for hold at a fast corner on a slow corner's latency.
- A per-corner `constraints:` fails setup with `pnr.corner_constraints_unsupported`.
- `STA-1140 library ... already exists` is logged once per extra corner for a macro with one Liberty. Per-corner Liberty files of one macro that share a `library` name log it in every session, with or without modes; it is harmless there, because each file is named only by its own corner's scene.
- Every `<top>.<corner>.routed.sdc` holds that one mode, and checkpoints write no per-corner SDC.

Upgrade OpenROAD, or run each corner on a single-corner platform. See [Sign off at several corners](concepts/pnr.md#sign-off-at-several-corners).

## rb power times every corner in one SDC mode

On a multi-corner platform `rb power` reads one SDC, by default the P&R run's `<top>.routed.sdc` (the primary corner's), and the routed SPEF once for all corners. Every corner then uses the primary corner's generated-clock latencies, and the corners after the first reuse the first corner's reduced parasitics. For one corner's own figures, run `rb power` on a single-corner platform of that corner with `constraints:` set to `<top>.<corner>.routed.sdc`.

## Annotated activity on a macro's outputs is not used

OpenSTA's `report_power` gives activity 0 to the output pins of a cell whose Liberty has a clock-to-output arc (`rising_edge`) but no `ff` or `latch` group, such as a RAM macro with a `memory` group, even when the SAIF or VCD annotates them. The pins those outputs drive get activity 0 too. The activity search does not cross a clock-to-output arc, and only `ff` and `latch` cells get their outputs seeded from the annotation. `report_activity_annotation` still counts the pins as annotated. `set_disable_timing` on the arcs does not change it.

`rb power` warns with the count and names (`power.trace_activity_unused`) and records them in `activity_unused`; see [Check how the trace was used](concepts/power.md#check-how-the-trace-was-used). The switching power of those nets is missing from the totals; rb has no workaround, so weigh the named nets against the totals. The same mechanism makes a hardened block's abstract Liberty hide its outputs' activity; see [Give hard macros a library](concepts/power.md#give-hard-macros-a-library).

## An annotated clock is costed at the SDC clock's rate

OpenSTA's `report_power` gives an SDC clock's network the clock's own rate, two transitions per period, even when the SAIF or VCD annotates its pins with another. A clock the trace has stopped is costed as running, and `report_activity_annotation` still counts its pins as annotated. OpenSTA seeds no activity at a clock's source, and a clock-network pin that propagation never sets falls back to the clock period.

For a SAIF, `rb power` compares those pins with the SAIF and records `activity_clock_rate`. By default a run fails when the SAIF's clock is faster than the SDC's, since the watts then understate the workload, and warns when it is slower or stopped (`power.trace_clock_rate_mismatch`); see [Check the trace's clock rates](concepts/power.md#check-the-traces-clock-rates). A run whose testbench clock is faster than its SDC clock therefore fails where it passed before: align the clock, or set `activity.clock-rate-check: warn`. A VCD run is not checked; convert the waveform with `rb saif`. When the stopped clock is the workload, the totals overstate its network's and its registers' power, under `Clock` and `Sequential` in `power.rpt`. Do not remove the clock from the SDC to get the trace's figure: the analysis times the design with the same constraints.

## rb saif leaves out names read_saif cannot read

OpenROAD's `read_saif` reads a name only if it starts with a letter or `_` and holds nothing but letters, digits and `_ $ . [ ]`; any other name fails the whole file. `rb saif` therefore leaves out a net or instance whose name, after dropping an escaped name's leading backslash, breaks that rule (`\a-b`, `\1x`), an instance with everything beneath it, and warns with the count. In a flattened netlist such a net is usually an internal wire, whose cell pins are annotated from their own instance's records, so little or nothing is lost. To keep such a record, give the signal a plain name in the netlist the simulator reads and map it back with [`activity.instance-map`](concepts/power.md#map-renamed-instances) if it is an instance. An instance named like a SAIF keyword (`NET`, `T0`) is left out too; a net gets a backslash the reader removes.

`read_saif` looks an instance name up as written, without removing backslashes, so `rb saif` writes `.` in an instance name unescaped: `u_a\.u0` would read but match no instance.

## An unconfirmed dispatched P&R run blocks later runs

While an earlier [dispatched](concepts/pnr.md#dispatch-the-stages-to-slurm) run's stage jobs may still be queued, a new `rb pnr` of the same configuration refuses to start. It also refuses when it cannot confirm the jobs have left: while `squeue` does not answer, on a host without `squeue` while that run's `dispatch/` record changed within the total `time` its jobs asked for, and for up to 11 minutes while an `sbatch` submission has no answer. Run `rb pnr` where `squeue` answers, or, once the jobs have ended, remove the `checkpoints/<run id>/dispatch/` directory the refusal names.

## `rb phys module` reports no power for an RTL module

The physical model's synthesis half holds RTL module names and its power half holds the Liberty cell of each leaf instance, so `rb phys module u_cpu` reports cell count and area with no instances and no power. Use `rb phys instance u_cpu`, which sums the leaf rows under the instance path. See [Physical Metrics](concepts/phys.md#what-the-module-join-can-answer).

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

Before `write_bitstream`, rtl_buddy downgrades Vivado DRCs NSTD-1 and UCIO-1 so designs without a complete pinout can produce a bitstream. For real hardware, treat either violation as blocking and add the missing `IOSTANDARD` and `LOC` constraints.

## FPGA timing is optional unless gated

A completed routed run reports PASS even with negative slack. Read `timing_met`, `wns_ns` and `failing_paths` for closure work, or set `require-timing-met: true` in `fpga.yaml` to fail the run on a miss. A `timing_met: null` cannot trigger the gate.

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

Verible's obfuscator renames a spelling everywhere it appears, so a name used by any file that ships unobfuscated, the release testbench included, is kept in every obfuscated file too. A testbench local called `count` keeps every design signal called `count`. `rb release` refuses a testbench that names a design module, package or interface unless `testbench.allow-design-refs` lists it, and reports the rest in the internal manifest's `forced_clear_units`. Keep the release testbench to the preserved interface and a package published for it. See [Customer releases](concepts/release.md#which-names-are-kept).

## `rb release` cannot obfuscate token-pasted macro names

Verible renames the pieces of a token-pasted name (`` `define NXT(a) a``_nxt ``) separately, so the pasted result no longer matches its declaration, and a macro string quote is renamed while the string is not. `rb release` refuses both in any file it obfuscates. Rewrite the macro, exclude the file with `obfuscate: false` and a reason, or set `obfuscation.token-paste: preserve` to keep every name the paste can form.

## Verible picks new obfuscated names on every run

`verible-verilog-obfuscate` has no seed: two runs on the same input give different names. `rb release` keeps names stable by starting each release from the previous release's map, and reproduces a past release only from that release's own map with `--reproduce`. Keep every `maps/<version>.map`.

