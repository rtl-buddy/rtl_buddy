---
description: Define and run tests from tests.yaml, control timeouts and seeds, read verdicts, and reuse compiled builds.
---

# Tests

Use `rb test` to run a simulation and see one verdict per test. Group tests into suites with a `tests.yaml` in each suite directory. Define each testbench once, then give each test a name, a model, and the testbench it uses.

## Define a suite

Create a `tests.yaml` in your suite directory. The example runs the `my_design` model with the `tb_top` testbench and names the test `smoke`.

```yaml
rtl-buddy-filetype: test_config

testbenches:
  - name: tb_top
    toplevel: tb_top
    filelist:
      - +incdir+../../../verif/tb
      - tb_top.sv

tests:
  - name: smoke
    desc: sanity test
    reglvl: 0
    model: my_design
    model_path: ../src/models.yaml
    testbench: tb_top
    plusargs:
      test_cycles: 50
    plusdefines:
      FEATURE_X: 1
    sim_timeout: 120
```

- `plusargs` are runtime arguments. `plusdefines` are compile-time defines.
- `model_path`, testbench filelists and hook paths resolve from the directory containing `tests.yaml`. A model's filelist entries resolve from the directory containing that filelist.
- `toplevel` names the module to elaborate: Verilator `--top-module`, VCS `-top`, Icarus and xezim `-s`. Declare it on every testbench, naming the bench and not the DUT. Without it the simulator picks a top from filelist order, and recomposing a filelist can rename the model or raise a `MULTITOP` error. A top pinned in the builder's `compile-time` opts wins; see [Pinning the elaboration top](../reference/yaml.md#pinning-the-elaboration-top).

See [YAML Formats: tests.yaml](../reference/yaml.md#testsyaml) for all fields and [cocotb Testbenches](cocotb.md) for Python-driven tests.

## Run tests

From the directory containing `tests.yaml`, list the tests with `--list`, then choose one from the list. To try the template's first test, see [Quick Start](../quickstart.md#run-your-first-test).

```bash
rb test --list
rb test smoke
rb test smoke reset_error timeout
rb test --filter '^smoke_|_error$'
rb test
```

Look for `PASS` beside the named test in the results table. For `smoke`, open `artefacts/smoke/test.log` to read the simulation output. If compilation fails, start with `artefacts/smoke/compile.log`. See [Inspect artefacts](#inspect-artefacts).

- With no selection, `rb test` runs the whole suite.
- Named tests run in command-line order and produce one table.
- `--filter` is a case-sensitive Python regex search over test names. Matches keep their `tests.yaml` order.
- Names and `--filter` are mutually exclusive. Duplicate or unknown names, an invalid regex, or a regex matching nothing exits 2 before any test runs.
- Selection applies to configured names, before sweep expansion.

From another directory, pass the suite explicitly. Outputs still land beside `tests.yaml` (see [Execution Context](execution-context.md)):

```bash
rb test smoke --test-config path/to/tests.yaml
```

## Override a plusarg for one run

`--plusarg KEY=VALUE` adds or replaces a runtime plusarg for one invocation:

```bash
rb test e2e --plusarg mutate=1 --dispatch slurm
```

- `--plusarg KEY` alone is the valueless `+KEY`. Repeat the flag for several; the last value wins over the YAML and earlier flags.
- The override applies to every selected test, reaches the `preproc` hook (`test_cfg.get_plusarg("mutate")`) and the simulator, and is forwarded to `--dispatch` jobs. It never invalidates a shared build.
- A `sweep` hook does not see the override, and a `preproc` hook that sets the same key wins.
- It cannot be combined with `--list`. Overriding the plusarg named by `sim-rand-seed-plusarg` exits 2; use `--master-seed` or `sim-rand-seed`.

Overrides are recorded as `plusarg_overrides` in `result.json`, the summary footer and `--machine` results.

## Filter by regression level

Use `reglvl` in `tests.yaml` to group quick and expensive tests into levels. Give a test one level, or use a mapping if it should run at different levels on different builders.

```yaml
reglvl:
  default: 2500
  vcs: 3500
```

```bash
rb test --reg-level 2000
rb test --start-level 1000 --reg-level 3000
```

The range is inclusive, and tests outside it report `SKIP`. Without either flag `rb test` runs every test. An unqualified [regression](regressions.md#filter-by-regression-level) defaults to level 0.

## Set simulation timeouts

Set `sim_timeout` on a test in `tests.yaml` to limit the simulation's elapsed time in seconds. The default is 60 seconds. If a licensed simulator can queue before running, set `extra-sim-timeout` for its builder in `root_config.yaml`.

```yaml
cfg-rtl-builder:
  - name: vcs
    extra-sim-timeout: 900
```

- `--extra-sim-timeout N` overrides it for one command. 0 disables a configured allowance; negative values are rejected.
- It applies to simulation only, not compilation, and is forwarded to dispatch jobs.
- With VCS `-licqueue`, the timeout pauses while the license-queue banner is printing, for at most one hour.

### Triaging `Sim hit timeout`

`Sim hit timeout` means the simulation reached its elapsed time limit. Check whether the test is making progress before raising the limit.

1. Compare sibling tests under the same builder. If they also stall, inspect the shared build, tool or environment.
2. Check whether `test.log` keeps advancing. Steady progress suggests a slow test; repeated activity suggests the design is stuck.
3. Find the last completed phase or transaction and inspect its RTL or testbench condition.
4. Confirm the resolved timeout, including builder and CLI allowances.

A killed simulator may not flush its output, so `test.log` can end mid-line and its last bytes are not the exact stop location.

## Simulate a gate-level netlist

To check the behavior of a synthesized or routed design, run the same testbench on its gate-level netlist. Run synthesis or place-and-route first. In `models.yaml`, add a separate model whose `netlist:` block points to that run. RTL Buddy compiles the netlist with cell models from the process design kit (PDK).

```yaml
models:
  - name: counter
    filelist: [counter.sv]
  - name: counter_gl
    top: counter
    filelist: []
    netlist:
      pnr: counter_pnr
      config: ../pnr/pnr.yaml
      power-pins: true
```

- `pnr` names a `pnr.yaml` run and takes its `<top>.routed.v`; with `power-pins: true` it takes `<top>.routed.pwr.v`, which has supply pins. `synth` names a `synth.yaml` run and takes its `synth_netlist.v`. `config` is that YAML file, relative to `models.yaml`.
- The PDK is the one the run's platform names. Its `sim-models:` block lists the cell models and the defines they need; `power-defines` are added for a netlist with supply pins. See [PDK sign-off and simulation models](../reference/yaml.md#pdk-sign-off-and-simulation-models).
- The model's filelist holds, in order: the defines, the cell models, the netlist, then the model's own `filelist:` entries. `rb elab` reads the same entries, so an elaboration checks the netlist against the cell models.
- A netlist that is not on disk fails the filelist and names the command that writes it, such as `rb pnr counter_pnr -c ../pnr/pnr.yaml`.

Cell models often use user-defined primitives and timing constructs that Icarus handles and Verilator handles poorly; select the `icarus` builder for gate-level tests (see [Select a builder](simulators.md#select-a-builder)). With `power-pins: true` the model's top has supply ports; whether the bench must drive them depends on the PDK's models.

## Produce a verdict

If your SystemVerilog testbench does not use UVM or cocotb, report the result by printing exactly one `PASS` or `FAIL` marker at the start of a line on stdout.

```systemverilog
if (test_passed) begin
  $display("PASS smoke completed");
end else begin
  $display("FAIL smoke completed");
  $display("ERR: expected done=1 before timeout");
end
```

- `ERR:` or `FAT:` lines after `FAIL` put the reason in the summary.
- If both markers appear, `FAIL` wins and a warning is logged.
- If neither appears, the result is `NA` and the run exits 1. A nonzero simulator exit with no marker is an abort and reports `FAIL`.
- A simulator that exits nonzero or is killed by a signal fails the test even after a `PASS` line. The simulator reported an error the marker does not cover, such as a `final`-block assertion, `$stop` or an abort. The desc names the exit status and the first assertion failure or Verilator `%Error`/`%Fatal` line, which the result also carries as `first_error`. End a passing test with `$finish`: Verilator treats `$stop` as an error and exits 1.
- UVM tests are judged by thresholds on the UVM Report Summary; a missing or malformed summary fails the test.
- cocotb tests are judged from `cocotb_results.xml`. Do not print markers.

```yaml
uvm:
  max_warns: 0
  max_errors: 0
```

Setup hooks, filelist validation, compilation and timeouts can also produce `FAIL` before any transcript is parsed.

## Interpret results

Read the result next to each test name. If a test reports `FAIL`, the description helps you decide whether to open the compile log or the simulation log.

| Status | Meaning |
| --- | --- |
| `PASS` | Simulation completed with a passing transcript, UVM or cocotb verdict |
| `FAIL` | The verdict failed, or setup, filelist, compile or simulation failed |
| `XFAIL`, `XPASS` | Remapped by an [expected-failure](expected-failures.md) marker |
| `SKIP` | Excluded by regression-level or flow filtering |
| `NA` | No verdict: a successful early stop (exits 0) or an unknown outcome (exits 1) |

| Exit code | Meaning |
| --- | --- |
| 0 | No real `FAIL`; may include `PASS`, `XFAIL`, `SKIP` or an early-stop `NA` |
| 1 | A test or tool-flow failure, an unknown `NA`, a strict `XPASS`, or a failed coverage merge |
| 2 | Fatal configuration or environment error |

The exit code is coarse. Under `--machine`, read `payload.results` for per-test verdicts. A setup or compile failure, a sim killed at `sim_timeout` and a job the scheduler lost all exit 1. A requested coverage merge that produced nothing also exits 1 even when every test passed; see [Read a failed merge](coverage.md#read-a-failed-merge).

## Stop after a stage

`-E` / `--early-stop` stops after `pre`, `comp`, `sim` or `post`:

```bash
rb -E comp test smoke
```

A successful early stop reports `NA` with `early_stop: true` in its result row and exits 0. Under [`xfail_stage: compile`](expected-failures.md#expect-a-compile-failure), a stop after a successful compile is `XPASS` instead. A stage failure still reports `FAIL` and exits 1. An `NA` without that marker is an unknown outcome and exits 1. `NA` is never evidence the DUT passed.

Under dispatch only `-E comp` is accepted; it compiles every build in parallel jobs and runs no simulation. See [Check that every build compiles](dispatch.md#check-that-every-build-compiles).

## Sharing compiled builds across tests

Use `--share-build` to avoid recompiling when several tests use the same sources and build settings. For example, tests that differ only in runtime plusargs can use the same executable.

```bash
rb test --share-build
rb regression --share-build
```

`--dispatch` implies it. Verilator, VCS, Icarus and xezim support it; with another builder, or an absolute `builder-simv`, the test uses its own build directory and logs why sharing was declined.

- Builds live in `artefacts/.shared-builds/obj_dir_<hash>/`. Plusargs, seeds and simulation timeouts do not affect the build; compile options, plusdefines, the simulator and the resolved filelist do.
- The simulator is identified by its executable's name and real path. Two spellings of one install, such as a bare name and the path `PATH` finds or a symlink from another tool tree, share a build. Another install gets its own build directory, and an upgrade in place rebuilds in the same one.
- Reuse requires that no tracked input under the project root changed by content. Regenerating a file byte-for-byte reuses the build; any real edit rebuilds it.
- Verilator reports the files it read, so headers, `-y` library files and the Verilator binary itself invalidate the build.
- VCS, Icarus and xezim report none, so every file under each `+incdir+` directory (recursively) and `-y` directory (flat) is tracked. Editing, adding or removing any of them rebuilds.
- After a change rtl_buddy cannot see, such as a toolchain change or an include reached through a path no `+incdir+` names, force a compile with `--rebuild`.

### See whether a build was reused

Reuse is announced once per build directory:

```bash
rb test smoke --share-build
# smoke: reused shared build obj_dir_b21cded073f27c1c (built 2m14s ago, Verilator 5.026 2024-11-05 rev v5.026); nothing compiled

rb test smoke --share-build --rebuild
```

The test's `compile.log` records the same message with the command a rebuild would run. A compile that ran leaves its transcript there. `--rebuild` forces one rebuild per build directory per invocation, and dropping `--share-build` under `--dispatch` does not stop reuse.

### Changed Verilator toolchain

If a Verilator build directory was compiled by a different Verilator (an upgrade, another install, or the same checkout built on a laptop and a cluster node) or runs under `--rebuild`, rtl_buddy deletes its `*.o`, `*.d` and `*.a` files first, in every subdirectory too (a `--hierarchical` build makes each sub-model in one). The verilation's own `*__ver.d` stays. This prevents make errors such as `No rule to make target '.../include/verilated.cpp'`. The console reports it:

```text
basic: dropped 12 stale object/dependency files from … (built by …, now …); the C++ build starts clean
```

An ordinary source edit keeps the objects and stays incremental unless [intermediate pruning](#pruning-verilator-intermediates) is enabled.

### Failed or killed C++ build

If the C++ build dies while writing an object file, a later build could try to link that incomplete file. RTL Buddy tracks builds while make is running so it can clear incomplete output after a disk, quota, or compiler failure. This applies to shared and per-test build directories.

- A failed make has its `*.o`, `*.d`, `*.a`, precompiled headers and `*__ALL.cpp` deleted at once, in every subdirectory of the build directory (a `--hierarchical` build makes each sub-model in one), together with the executable the compile line links (`-o`, else `--prefix`, else `V<top>`). The next build of that key rebuilds them.
- A make killed before rtl_buddy saw it fail leaves the mark, and the next build deletes the same files before its make runs and reports `dropped … (an earlier make there did not finish)`.
- A compile that failed in Verilator's front end ran no make and keeps its objects.

### Changing only C++ compile or link flags

Verilator passes `-CFLAGS` and `-LDFLAGS` only to the C++ compile and link of the model. A Verilator build that differs from another only in those options reuses that build's verilation and reruns just the C++ build:

```text
basic: reusing the verilation in obj_dir_c6d5c70100b51c6d; only the C++ build runs, since the compile line differs from it only in -CFLAGS/-LDFLAGS
```

- Each set of C++ flags still gets its own build directory, keyed on the whole compile line, so builds with different flags never share object files or an executable. Existing build directories keep their keys.
- The verilation lives in the build directory of the same compile line without its `-CFLAGS` and `-LDFLAGS`. A build with neither option verilates there as before and records its verilation in `.rb-verilation.json`. A build with them verilates there without them if no recorded verilation matches the current inputs, then copies the generated C++ into its own directory, rewrites the C++ flag lists in `V<top>.mk` to its own, and runs `verilator ... --no-verilate`. The resulting executable is stamped like any other build.
- The copy rewrites only files whose content changed, so after a source edit make recompiles only what the new verilation changed.
- A verilation whose make failed is still recorded, so after a link failure (for example, a model too large for the default code model) adding a flag such as `-CFLAGS -mcmodel=large` does not verilate again.
- In YAML, compile options are split on whitespace, so give each flag its own option: `-CFLAGS -O2 -CFLAGS -g`, not `-CFLAGS "-O2 -g"`.
- The full compile runs as before under `--rebuild`, with `--hierarchical`, with a Verilator without `--no-verilate`, when a `-f` file or a library or object named on the compile line precedes a `-CFLAGS`/`-LDFLAGS` option (the flag order could differ from Verilator's), and when the verilation belongs to another checkout sharing a [persistent cache](#persistent-build-cache).
- Only `-CFLAGS` and `-LDFLAGS` are treated this way. `-MAKEFLAGS` and every other option still key the verilation.

## Pruning Verilator intermediates

Enable intermediate pruning when shared Verilator builds consume too much disk space and you only need their executable for later simulations:

```yaml
cfg-rtl-reg:
  reg-cfg-path: regression.yaml
  shared-build-prune: true
```

The [configuration reference](../reference/yaml.md#regression-manifest-defaults) defines the setting. It defaults to false and applies with `--share-build`, including dispatch and persistent caches. Only a newly completed, successfully stamped Verilator build is pruned; existing cache hits, other simulators, and the verilate-only half of a split build are left intact. Use `--rebuild` to rebuild and prune an existing entry.

Pruning removes generated C++ sources, headers, makefiles, object files, static archives, dependency files and precompiled headers from the build directory's top level. Generated sources are identified by Verilator's prefix metadata and file headers. It also removes each `--hierarchical` sub-model directory (`V<block>/`, `V<top>__hier.dir/`) whole, recognised by the `*__verFiles.dat` or `*_classes.mk` Verilator writes at its top; the executable already links the sub-model's archive. It preserves `simv`, the compile stamp, toolchain metadata, the build lock, other subdirectories, shared libraries and other runtime assets. Symlink targets are never traversed.

The saved stamp still tracks consumed RTL and headers, so unchanged inputs reuse the executable and edited inputs rebuild correctly. A rebuild regenerates the removed files and performs a full C++ compile. Waveforms and coverage remain available from the executable, but generated C++ is unavailable for debugging until pruning is disabled and the build is forced again.

Cleanup holds the build lock and invalidates split-verilation, skip-identical and [reusable-verilation](#changing-only-c-compile-or-link-flags) metadata before removing generated sources. A directory that only holds a verilation for builds with other C++ flags is never pruned. If the filesystem cannot acquire the lock, pruning is skipped. Cleanup errors warn without failing the compiled simulation. `compile.shared_build_pruned` records `removed_files` and `removed_bytes` in the run log.

## Persistent build cache

To reuse builds in a CI job that starts with a clean checkout, put the build cache outside the workspace. Set `shared-build-root` in `root_config.yaml` or pass `--shared-build-root`. The default `artefacts/.shared-builds/` is inside the workspace.

```yaml
cfg-rtl-reg:
  reg-cfg-path: regression.yaml
  shared-build-root: /shared/nfs/rb-build-cache
```

```bash
rb regression --share-build --shared-build-root /shared/nfs/rb-build-cache
```

- Precedence: `--shared-build-root`, then `RTL_BUDDY_SHARED_BUILD_ROOT`, then the config key. An empty flag or variable turns the cache off for that run.
- A relative root resolves against the project root (the directory holding `root_config.yaml`). The root is created on demand and applies only with `--share-build`.
- Builds land in `<root>/<suite-namespace>/obj_dir_<key>/`, where the namespace is the suite directory relative to the project root with `/` replaced by `__`.
- Every checkout on the host shares the cache. Checkouts with identical inputs reuse each other's build.
- Switching the cache on or off recompiles once.
- [Intermediate pruning](#pruning-verilator-intermediates) can reduce each entry's size; entries themselves are never expired automatically. Remove old entries between runs, never during one (see [Known issues](../known-issues.md)):

```bash
find /shared/nfs/rb-build-cache -mindepth 2 -maxdepth 2 -name 'obj_dir_*' -mtime +14 -exec rm -rf {} +
```

### What keys an entry

The key is built from input contents and project-relative paths, so the same inputs give the same key in any checkout. It covers filelists (expanded recursively), include and library directories, sources, and the values of defines and parameters.

- A generated input that is not byte-reproducible, such as a `preproc` hook stamping a timestamp into a header, changes the key every run and leaves one directory per run behind.
- A path outside the project root is keyed as written, so checkouts that name the same absolute path still share a key.
- A `-f`/`-F` filelist chain nested deeper than the depth bound is only partly read, and the unread entries enter the key as absolute paths. That suite's key becomes checkout-specific, and the console reports `compile.cache_key_depth_bound`.
- An input over 64 MB, such as a ROM image, is keyed by size and modification time. Checkouts with different mtimes stop sharing that suite's builds.

## Run with randomized seeds

Use a new seed to exercise another input sequence. Replay a saved seed to investigate a failure.

```bash
rb test smoke --rnd-new
rb test smoke --rnd-last
rb randtest smoke 20
```

`--rnd-new` records a generated seed and `--rnd-last` reuses it. `randtest` runs repeated seeded iterations; see the [CLI reference](../reference/cli.md#randtest) for replay and selection options.

To replay a test or regression without old artefacts, pass one master seed:

```bash
rb test smoke --master-seed 20260914
rb regression --master-seed 20260914 --dispatch slurm
```

- Each runtime seed is derived from the master seed, the `tests.yaml` path relative to the project root, the sweep-expanded test name and the run ID. Selection, ordering, checkout location and dispatch timing do not change it.
- A master seed is a nonnegative integer. Derived seeds, and a fixed `sim-rand-seed`, are 1 through 2147483647.

### Seed a preprocessor

For a `preproc` hook that generates random stimulus, name the plusarg that carries the seed:

```yaml
tests:
  - name: smoke
    sim-rand-seed-plusarg: stimulus_seed
```

- Before `preproc` runs, `test_cfg.get_resolved_seed()` and `test_cfg.get_plusarg("stimulus_seed")` return the resolved seed. The simulator gets that value even if the hook changed the plusarg.
- The seed is written to `test.randseed`, `result.json` and machine results.
- With no master or fixed seed, the plusarg gets the builder's default integer, including `0`.
- `--rnd-new` and `--rnd-last` are rejected for such a test. `randtest` needs a fixed `sim-rand-seed`.

Set `sim-rand-seed` to keep stimulus fixed:

```yaml
tests:
  - name: command_timing
    sim-rand-seed: 41
    sim-rand-seed-plusarg: stimulus_seed
```

A fixed seed overrides the invocation's master, new or replay policy, including for mutation baselines and mutants.

## Inspect artefacts

Open `artefacts/<test>/` beside `tests.yaml` to find the logs and inputs for one test. Repeated runs put each iteration's results in its own `run-NNNN/` subdirectory.

- `test.log`, `test.err`: simulator output.
- `test.randseed`: resolved seed.
- `compile.log`: compile output, or the reuse message when nothing compiled.
- `compile.retry.log`: the recompile of a dispatched simulation job whose shared build was stale.
- `run.f`: generated, non-portable filelist.
- `coverage.dat`: raw coverage, when enabled.

Before PRE, a run removes the previous run's `test.log`, `test.err`, `coverage.dat`, `compile.retry.log`, `result.json` and, for cocotb, `cocotb_results.xml`, so a test that stops at setup or compile leaves no earlier verdict beside its own. `test.randseed` is kept for `--replay`. Under `--dispatch` the build job clears the test's directory and each simulation job clears its run's, so a run whose job never started keeps the previous run's files; the summary and `--machine` output always describe this run.

Symlinks to the latest test log, error log and seed stay at the test's artefact root. `rtl_buddy.log` beside `tests.yaml` holds orchestration events; `--machine` makes it JSON Lines and returns structured stdout. See [Agent Use](../agents.md#machine-mode).

## Troubleshooting

| Symptom | Action |
| --- | --- |
| `rb test` exits 2 before running | Fix the selection: duplicate or unknown name, invalid regex, no `--filter` match, or names combined with `--filter` |
| `Sim hit timeout` | Follow [Triaging `Sim hit timeout`](#triaging-sim-hit-timeout) |
| Result `NA`, exit 1 | The test printed neither `PASS` nor `FAIL`; add a terminal marker |
| Warning that both markers appeared | Print one marker. `FAIL` was used |
| `MULTITOP` error | Declare `toplevel` on the testbench |
| `No rule to make target '.../verilated.cpp'` | Rerun with `--rebuild` to clear objects from another Verilator |
| Stale build reused | Rerun with `--rebuild` after changes rtl_buddy cannot see |
