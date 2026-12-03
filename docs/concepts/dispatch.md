---
description: Run tests concurrently on one host or Slurm, configure resources and retries, and diagnose dispatched builds and jobs.
---

# Parallel dispatch

Run tests in parallel to finish a regression sooner. Use `local-parallel` on your machine or `slurm` to send work to a cluster. Tests that use the same build can share one compilation.

To try it on one machine, run this from a project directory with a regression configured.

```bash
rb regression --dispatch local-parallel
```

Read the regular regression results table when the run finishes. If a build fails, look at `compile.log` in the test’s output directory.

## Choose a backend

| Backend | Execution | Concurrency | Resources enforced | Reservation advice |
|---|---|---|---|---|
| `local` | Current process | 1 | No | No |
| `local-parallel` | Subprocesses on this host | `--jobs` or `cfg-dispatch.jobs` | No | No |
| `slurm` | Cluster jobs | Per-array throttle | Yes | From `sacct` |

- `local` is the default. `rb test` dispatches only when `--dispatch` is given; it does not inherit `cfg-dispatch.backend`.
- `rb test` takes the same name list or regex filter locally and under dispatch. See [Run tests](tests.md#run-tests).
- Of the early stops, dispatch takes only `-E comp`, which runs the build jobs and no simulation. See [Check that every build compiles](#check-that-every-build-compiles).
- Dispatch implies [`--share-build`](tests.md#sharing-compiled-builds-across-tests).
- `rb pnr --dispatch slurm` runs each stage of a P&R run as a chained job, sized by the run's `resources:` over `cfg-dispatch.resources`. See [Dispatch the stages to Slurm](pnr.md#dispatch-the-stages-to-slurm).

## Run on one host

Use `--jobs` or `-j` to set how many jobs can run at a time on your machine. The pool covers all suites and defaults to `min(4, CPU count)`.

```bash
rb regression --dispatch local-parallel -j 8
rb randtest my_test 20 --dispatch local-parallel -j 4
```

- Builds run first. A simulation starts only after its build succeeds; if the build fails, its simulations are reported as failed.
- CPU, memory, and time reservations are not enforced. Choose `--jobs` for the memory demand of your heaviest concurrent tests.
- `Ctrl-C` stops the run and its child processes. `SIGKILL` can leave children running.
- Verilation is never split off and simulations are never released early.

## Meet the Slurm requirements

Run `rb tool-check --explain slurm` from the submit host. To submit, track, and cancel jobs, make sure `sbatch`, `squeue`, and `scancel` are on `PATH`. Use `sacct` for job accounting and reservation advice. `scontrol` can read the cluster’s array limits and let simulations start as their builds finish.

Use a shared filesystem that exposes the project, artefacts, and Python environment at the same absolute paths on the submit and compute hosts. Each worker runs `python -m rtl_buddy` using the interpreter that started the run. On the compute host running the build, put `scontrol` on `PATH` so the build can release its simulations individually. [Start simulations as each build finishes](#start-simulations-as-each-build-finishes)

## Follow a Slurm run

Choose whether to run a whole regression, repeat one test with new seeds, or run named or filtered tests from a suite.

```bash
rb regression --dispatch slurm
rb randtest my_test 500 --dispatch slurm
rb test smoke reset_error --dispatch slurm
rb test --filter '^smoke_' --dispatch slurm
```

Watch the job IDs and progress in the terminal. For each suite, Slurm runs one build job that compiles each distinct build once. Simulations with the same resource settings run in a job array, a group of jobs Slurm manages together. The array waits for the build job, which can release individual simulations as their builds become available. A split Verilator build uses two chained jobs. The final summary and exit status report the same test results as a local run. [Split verilation from the C++ build](#split-verilation-from-the-c-build)

A compile or verilate failure fails its tests with the compiler's exit status and error lines. Unrelated builds continue; the build job exits 0 so dependent jobs can report results. Tests with identical inputs reuse the latest failed compile's status and transcript in `compile.log`.

License waits and out-of-memory failures are treated as transient, so the next test recompiles. Recognized memory signatures include `Killed signal terminated program`, `virtual memory exhausted`, `out of memory`, `Cannot allocate memory`, and make's `Error 137`. A transient failure cannot replace a recorded non-transient failure, including when a test with different inputs attempts compilation. A job that returns no result (scheduler kill, node failure, dependency failure) counts as failed.

`max-jobs-per-array` throttles each array, so total concurrency can approach the throttle times the number of arrays (or slices, for [large groups](#split-large-groups-into-several-arrays)).

Verilator, VCS, Icarus, and xezim can share a build. Other builders, and builders with an absolute `builder-simv`, compile inside each simulation job, which then reserves the field-wise maximum of its simulation and compile reservations. If no planned test can share a build and none is fanned out over seeds, no build job is submitted (`dispatch.build_job_skipped`).

## Check that every build compiles

`-E comp` under dispatch submits each suite's build job, and its verilate job where [verilation is split off](#split-verilation-from-the-c-build), and no simulation:

```bash
rb -E comp regression --dispatch slurm
rb -E comp regression --dispatch local-parallel -j 4
```

- Each test reports as an in-process `-E comp` run does: `NA` with `early_stop: true` once its build compiled, and `FAIL` with the build job's error line when it did not, or with the `preproc` or filelist error that stopped it first. A failure exits 1.
- Each test gets its `result.json`, and the earlier logs and coverage of its `randtest` runs are removed. No simulation job runs, so no `dispatch/result-<tag>.json` is written.
- The build job compiles every planned test, including those whose builder cannot share a build. Tests on one compile key share its build and its result.
- Builds compile `compile.parallel` at a time in each suite's build job (see [Compile several builds at once](#compile-several-builds-at-once)). `-j` runs several suites' build jobs at once; it does not raise the concurrency within one suite.
- A later full run reuses the builds and compiles nothing for unchanged inputs. Under Slurm its verilate job finds them built and releases their simulations at once.
- `-E pre` and `-E sim` are rejected under dispatch. Run them with `--dispatch local`.
- A compile-only run is adopted only by another compile-only run, and a full run only by a full run (see [Interrupted runs](#interrupted-runs-warn-cancel-adopt)).

## Configure dispatch

Set defaults in `root_config.yaml`:

```yaml
cfg-dispatch:
  backend: slurm
  jobs: 4
  resources:
    cpus: 2
    mem: 4G
    time: "01:00:00"
  compile:
    cpus: 8
    mem: 16G
    time: "02:00:00"
    parallel: 4          # builds compiled at once in the build job
    split-verilate: true # Verilator suites verilate in their own Slurm job
  sbatch-args:
    - --partition=verif
    - --account=chip
  max-jobs-per-array: 200
  max-array-size: 1001   # omit to read MaxArraySize from `scontrol show config`
  progress-interval: 60
  max-wait: 7200
  retry:
    attempts: 2
    backoff-sec: 60
  rightsize:
    report: true
    over-threshold: 0.5
    near-limit: 0.9
    margin: 1.5
```

`jobs` sizes the local-parallel pool. `max-jobs-per-array` throttles each Slurm array. See [YAML formats](../reference/yaml.md#root_configyaml) for defaults and validation.

Quote every `time` value; an unquoted `4:00:00` is rejected.

## Run the coverage tail as a job

Under Slurm, `test`, `randtest`, and `regression` submit one coverage job after collecting all simulations. It merges raw coverage, builds `coverage-model.json`, exports LCOV, and writes the manifest. The head waits under `max-wait`, then reads its summary and machine payload.

No job is submitted without recorded coverage. A manifest-only tail (`--coverage-model none` without merge, LCOV, HTML, Coverview, directory or source summaries) runs in the head, as do tails without Slurm dispatch.

Size it with `cfg-dispatch.coverage`, which inherits `cfg-dispatch.resources` field by field and takes a `modes:` block. The tail only exists under a coverage build, so `modes.cov` is the usual place:

```yaml
cfg-dispatch:
  coverage:
    time: "01:00:00"
    modes:
      cov: {mem: 8G}
```

The raw merge runs up to `cpus` concurrent `verilator_coverage --write` processes, limited by `mem` at about eight times the largest raw database per process. The default is one. See [Merge and export results](coverage.md#merge-and-export-results).

The job writes `cov_dir/` under the head's command root, logs to `.dispatch/coverage/` under the artefact root, and is named `rb:coverage`. If it fails, see [Read a failed merge](coverage.md#read-a-failed-merge).

Once accepted, the job is recorded in `.dispatch/coverage/run-<pid>-<token>.json`, like a fleet. If the head dies while waiting on it, the next run finds it there (see [Interrupted runs](#interrupted-runs-warn-cancel-adopt)).

## Set per-test resources

Set `resources:` on a test that needs more memory or time than the rest of its testbench. In this suite, `axi_smoke` uses the testbench settings and `axi_soak` asks for more memory and time while keeping the same CPU count. For each field, RTL Buddy checks the test, testbench, `cfg-dispatch.resources`, and built-in defaults in that order.

```yaml
testbenches:
  - name: axi_tb
    resources: {cpus: 2, mem: 8G, time: "00:30:00"}

tests:
  - name: axi_smoke
  - name: axi_soak
    resources: {mem: 24G, time: "04:00:00"}
```

Tests with identical resolved reservations share an array.

## Size a reservation per builder mode

A `modes:` sub-block sizes the same test for the builder mode it runs in. A `-M cov` build carries coverage counters and a `-M debug` build dumps waves, so a test that fits in 1 GB under `-M reg` can need far more memory and about twice the wall clock. Every reservation block takes one: `cfg-dispatch.resources`, `.compile` and `.coverage`, a suite's `compile:`, and a testbench's or test's `resources:` and `compile:`.

```yaml
resources:
  cpus: 1
  mem: 1G
  time: "00:15:00"
  modes:
    cov: {mem: 16G, time: "00:30:00"}
    debug: {mem: 4G}
```

- Any mode block beats every base field. Layers resolve most specific first: `test.modes[m] > testbench.modes[m] > cfg-dispatch.modes[m] > test > testbench > cfg-dispatch > built-in default`. A field a mode block omits keeps its base value.
- The mode is the effective `--builder-mode`: `debug` for `rb test` and `reg` for `rb regression` when the flag is absent.
- Mode names are your own `cfg-rtl-builder.builder-opts` keys and are not checked. Quote a name that YAML reads as a boolean (`on`, `no`).
- A mode block takes `cpus`, `mem`, and `time`, plus `verilate` inside `compile:` (`compile.modes.cov.verilate`). Other keys are rejected at load.

## Set compile resources per suite and testbench

`cfg-dispatch.compile` is one reservation for every suite's build job. A suite that needs something different sets `compile:` at the top level of its `tests.yaml`:

```yaml
compile:
  mem: 48G          # cpus and time inherited
  parallel: 1       # builds run at once in this suite's build job
```

A testbench can set its own `compile:` when a suite's entries verilate at different scales:

```yaml
compile:
  mem: 8G           # the small geometry, which most runs use

testbenches:
  - name: tb_chip_t1
    compile:
      mem: 256G
      time: "06:00:00"
```

- Fields resolve in this order: testbench `compile`, suite `compile`, `cfg-dispatch.compile`, `cfg-dispatch.resources`, built-in defaults.
- A testbench block wins over the suite block field by field, in both directions. Each field must be greater than zero, and `parallel` is not allowed there.
- `compile.verilate` sizes the verilate job of a split suite and `compile` sizes the C++ build alone. See [Split verilation from the C++ build](#split-verilation-from-the-c-build). `compile.split-verilate` belongs to `cfg-dispatch.compile` or the suite block, not a testbench.

The suite block is the floor for the build job. The job aggregates the testbench blocks of the tests in the run:

- `cpus`: the largest block, times `compile.parallel`.
- `mem`: the sum of the largest `min(parallel, n)` builds, since concurrent builds each hold their own peak.
- `time`: the finish time of the job's work queue, where each build starts on the first free of `parallel` workers in plan order. Builds of 30, 30, and 20 minutes on two workers take 50 minutes.

Only testbenches with selected tests count, so a run that skips `tb_chip_t1` reserves the suite's `8G`. The head counts one build per distinct testbench, plusdefines, builder, model and `assertions`, except that a test with a `preproc` hook counts as its own build, because the hook may set plusdefines. Set `preproc-sets-plusdefines: false` on the test or the suite when the hook only writes stimulus, so twenty such tests on one testbench reserve one build, not twenty. With no testbench `compile:` block, suite `compile.mem` is the whole job, so size it for `parallel` concurrent builds from elaboration, not simulation. Once any testbench states its own `mem`, the suite value is read as one build's peak for each build that has none. A 256G testbench beside an unannotated build under `compile: {mem: 8G, parallel: 2}` reserves 264G.

## Compile several builds at once

The build job compiles one build at a time by default. `compile.parallel` raises that to N concurrent builds. Set it in `cfg-dispatch.compile` or a suite's `compile:` block, which wins. It must be at least 1.

- Only `cpus` is scaled by `parallel`. Keep the total within the widest node of the partition.
- `compile.time` should cover the longest batch, not one build. `ceil(distinct builds / N)` times the slowest build is a safe upper bound.
- A suite that compiles one build sets `parallel: 1` so it does not reserve `cpus` times the cluster-wide value.
- At `parallel: 1`, each config runs `preproc` and then compiles before the next starts. Above 1, `preproc` runs config by config while builds compile: a build starts as soon as the first config that resolves to it is through `preproc`. Hooks must not modify another config's inputs.
- Above 1, a `preproc` hook that writes a file a build reads must leave the file untouched when its content would not change, and write a changed file atomically (to a temporary file, then rename it over the target). A build whose inputs were rewritten while it compiled, even with the same bytes, discards that build and compiles again once every `preproc` has run (`build_job.compile_inputs_moved`), which costs one extra compile of that build.
- Configs that resolve to the same build are compiled once. A config whose inputs differ from that build fails with `build_job.group_input_drift`.

## Split verilation from the C++ build

Verilator first translates the RTL into C++, then compiles and links that C++. The translation step is called verilation here. Give the C++ build its own Slurm job so it can reserve more cores than the single-threaded translation step. A split suite runs the two jobs in order.

| Job | Reservation | Work |
|---|---|---|
| `rb-verilate-<hash>` | `compile.verilate` | Emits C++ sources and the Makefile, builds nothing |
| `rb-build-<hash>` | `compile` | Compiles and links what the verilate job emitted |

Simulation arrays wait on the build job unless a job releases them earlier (see [Start simulations as each build finishes](#start-simulations-as-each-build-finishes)). `compile.verilate.cpus` defaults to 2; its `mem` and `time` inherit the resolved `compile` values, and `compile.parallel` applies to each phase.

- The verilate job runs `preproc` for every config. The build job runs it for one config per build it still has to make, and the other configs of that build take the result without running it. A config whose recorded inputs differ from that build's runs `preproc` and is checked like any other (`build_job.group_input_drift`).
- The verilate job can hand off a completed build it found in the cache or compiled in full because it had no separate build step. Before the build job reuses it, it checks the stamp recorded by the verilate job, the executable named in that stamp, the inputs the build consumed, and the files under `+incdir+` and `-y`. A directory listing refreshed by another config of the same build still counts as the same stamp. When the checks pass, the build job records the result, skips `preproc` and the compiler, and releases the simulations the verilate job could not release.
- If the stamp is missing or has changed, the build job recompiles and logs `build_job.settled_build_changed`. A build with a simulation already released is held as-is. The build job skips `preproc` for every test that uses it, including a test the verilate job failed, and skips recompilation. This also applies if the verilate job died before writing its final record. Running `preproc` could clear outputs of a running simulation, and recompiling could replace the executable it uses. Look for `build_job.released_build_changed` and the recorded reason. A simulation that finds the build unusable fails with that reason. [Recover when a gated job cannot use the build](#recover-when-a-gated-job-cannot-use-the-build)
- A config the verilate job left no usable build for, such as one whose `preproc` failed there, runs `preproc` in the build job, because its build is unknown until then. If that `preproc` puts it in a build with a released simulation, the build job does not compile it and holds it as above: `build_job.released_build_changed` with `preproc_ran: true`. Its simulations run on that build if it validates for them, and otherwise fail with the reason. Such a config's own simulations were never released, so its `preproc` clears no running simulation's outputs.
- When every build is already complete and its record is on disk, the verilate job reduces the pending build job to 1 node, 1 CPU per task, and 1G (`dispatch.build_job_shrunk`). It reduces the scheduler’s actual reservation, including any `sbatch-args` overrides, so the job can finish without waiting for a full build allocation. If the scheduler refuses, the run logs `dispatch.build_job_shrink_failed` and waits for the original reservation. If a stamp changes after the reduction and no simulation for that build was released, the build job compiles it with 1 CPU and 1G (`build_job.settled_build_changed`). A build with a released simulation follows the handling above.

- If the verilate output is missing or stale, or the Verilator lacks `--no-verilate`, the build job verilates that build itself and warns `compile.build_phase_fallback`.
- With a `shared-build-root` shared by several checkouts, only a finished, stamped build is reused across checkouts. Verilate output from another checkout whose build job has not finished is never built on. The verilate job defers to it (`compile.verilate_deferred`) without verilating or overwriting it. The build job then reuses that checkout's stamp if it has finished by then, and otherwise compiles in full (`marker-foreign`). However many checkouts race on one key, the key is verilated at most twice, and no job waits for another checkout.
- To have checkouts queue instead of race, set `compile.serialise-checkouts: true` in `cfg-dispatch.compile`. With a cache root in force, a suite's verilate and build jobs are then named after its cache directory (`<cache root>/<suite namespace>`) rather than the checkout. Every checkout sharing the cache submits under the same names, so `--dependency=singleton` holds a later checkout's jobs in the queue, with no allocation, until the earlier checkout's jobs end. The later build job then reuses the earlier stamp: one verilation and one C++ build per key. If the earlier checkout fails or is cancelled, its jobs end and the later one builds for itself. It is off by default because the name covers the whole suite: a checkout with different sources queues behind an unrelated build of the same suite. `singleton` only orders jobs of one user, so checkouts run by different users still race. The setting does nothing without a cache root or off Slurm.
- Builds that differ only in `-CFLAGS`/`-LDFLAGS` share one verilation (see [Changing only C++ compile or link flags](tests.md#changing-only-c-compile-or-link-flags)). The verilate job verilates it once, into the build directory of the compile line without those options, and each build job copies it into its own build directory and runs only the make.
- Set `compile.split-verilate: false` in `cfg-dispatch.compile` or a suite's `compile:` block to run one build job instead.

An `OUT_OF_MEMORY` on a large design is normally a `compile.verilate.mem` edit; `compile.mem` then only needs one compiler process's memory. Size the build job's `cpus` at the Verilator `-j` or `--build-jobs` value in `builder-opts.<mode>.compile-time` times `compile.parallel`.

## Split large groups into several arrays

Slurm refuses an array larger than `MaxArraySize` or `SchedulerParameters=max_array_tasks`. rtl_buddy reads both from `scontrol show config` and splits a larger group into arrays of at most `min(max_array_tasks, MaxArraySize - 1)` elements.

- Each slice logs under `slice-N/` in the run's dispatch directory and has a `/N` job-name suffix. Summary, cancellation, and advice treat the slices as one group.
- `cfg-dispatch.max-array-size` and `max-array-tasks` override the probed values independently. Either alone is enough to slice.
- If neither limit is known, the group is submitted whole. If sbatch refuses it, or refuses an array within every known limit, the error names the field to set or lower. A cluster can enforce a ceiling it does not report.

## Use a non-default or several Slurm clusters

When `sbatch-args` selects a cluster (`-M name` or `--clusters=name`), or `SBATCH_CLUSTERS` does, the array-size probe, polling, cancelling, and accounting all target that cluster. `sbatch-args` wins over the environment. A `max-wait` failure prints ready-to-run commands, such as `squeue -M alpha -j '77_[1-2]'`.

With several clusters selected (`--clusters=a,b` or `all`), Slurm picks the cluster at submit and no single array limit applies. Set `cfg-dispatch.max-array-size`, or `max-array-tasks` alone if that is the ceiling you know. The `dispatch.build_job_deduped` warning that names the job being waited on is not printed. The build job is still submitted with singleton, but a site with `disable_remote_singleton` may not serialise across clusters.

## Tag job names for one caller

Set `RTL_BUDDY_JOB_TAG` to prefix every Slurm job name an invocation submits with the tag and `:`. A CI system that submits as the same user as developers uses it to find one pipeline's jobs. The tag leads because default `squeue` output shows only the first eight characters of a name.

```bash
RTL_BUDDY_JOB_TAG=ci-1234-1 rb regression -c regression.yaml --dispatch slurm
squeue --me --noheader --format='%i %j' | grep ' ci-1234-1:'
sacct -X --noheader --format=JobID,JobName%80,State | grep ' ci-1234-1:'
```

| Job | Untagged name | Tagged name |
|---|---|---|
| Build | `rb-build-<hash>` | `<tag>:rb-build-<hash>` |
| Verilate | `rb-verilate-<hash>` | `<tag>:rb-verilate-<hash>` |
| Single simulation or elaboration | `rb:<name>` | `<tag>:rb:<name>` |
| Array | `rb:<first>+<N>[/<slice>]` | `<tag>:rb:<first>+<N>[/<slice>]` |

- A tag is 1 to 64 characters from `A-Z a-z 0-9 . _ -`. Any other value fails the command with exit code 2 and `dispatch.job_tag_invalid` before anything is submitted. Unset or empty leaves names untagged.
- Build jobs serialise per user, tag and suite. A tagged CI run and an untagged developer run of one suite do not wait for each other; if they share a build tree, the build lock serialises them instead.
- The tag is independent of `--run-tag`, which never changes a job name, and does not affect [adoption](#interrupted-runs-warn-cancel-adopt). A `--job-name` in `sbatch-args` replaces a simulation job's whole name, tag included.
- `local-parallel` names no jobs and ignores the variable.

## Reuse shared builds and force a rebuild

A shared build is reused when no tracked input under the project root has changed. Inputs are compared by content, so a `preproc` hook that regenerates a file identically still reuses the build. See [Sharing compiled builds](tests.md#sharing-compiled-builds-across-tests).

- `compile.build_reused` names the reused directory and its age; the test's `compile.log` adds the command a rebuild would run.
- `--rebuild` compiles even where the build would be reused, once per build directory per run. Under dispatch the build job performs the rebuild, or the simulation jobs do when the suite has no build job.
- `compile.build_lock_wait` means another process is compiling into the same directory. It is not a hang.
- Build jobs are named `rb-build-<hash>` from the suite directory, behind any [job tag](#tag-job-names-for-one-caller), and use `--dependency=singleton`, so one build job per suite and tag runs at a time per cluster. A re-run after `Ctrl-C` waits for the interrupted build job, then reuses its build if the inputs are unchanged. Concurrent `--run-tag` runs of one suite serialise their builds while their simulations overlap.
- A `--dependency` in `sbatch-args` or `SBATCH_DEPENDENCY` is combined with the singleton (`afterok:7,singleton`). An expression using `?` cannot be combined, so the singleton is dropped. A `--job-name` in `sbatch-args` renames simulation jobs only, replacing any job tag.
- A site with `DependencyParameters=disable_remote_singleton` may not serialise across clusters. Pin one cluster with `-M` in `sbatch-args`, or see [known issues](../known-issues.md).
- When a build fails, Slurm removes the dependent jobs. Override with `--kill-on-invalid-dep=no` in `sbatch-args`.

## Start simulations as each build finishes

Simulation jobs wait on the suite's build job, but the build job releases each build's simulations as soon as that build is done, so a fast build does not wait for the slowest. Where verilation is split off, the verilate job releases the simulations of every build it finds already built, so a warm run's simulations do not wait for the build job at all. A released array element still honours the array's throttle.

These jobs start only when the build job ends:

- Jobs whose build failed or left no usable build, and retried jobs.
- Every job of a suite whose `sbatch-args` has its own `--dependency=...`, because clearing it would drop your gate (`dispatch.gates_skipped`). An exported `SBATCH_DEPENDENCY` does not disable release (`dispatch.env_dependency_overridden`); put the expression in `sbatch-args` if it must hold these jobs.
- All jobs, when `scontrol` is not on the PATH of the compute node running the build or verilate job (`dispatch.release_unavailable`).

## Recover when a gated job cannot use the build

When a simulation job finds the build unusable, the outcome depends on what the build job recorded for that test, or, for a job the verilate job released before the build job recorded anything, what the verilate job recorded. The job keeps its simulation reservation.

- **The build failed on the same inputs.** The job does not recompile. Its row reports the build job's exit status and error lines.
- **The build succeeded but is missing or does not match.** The job does not recompile. The row and `compile.build_stamp_rejected` say what was found. A mismatch usually means `preproc` generates different bytes on this node, or an edit landed mid-run.
- **The build changed after the verilate job released its simulations.** The build job did not rebuild it (`build_job.released_build_changed`), and the job does not recompile. The row names the reason the build job found.
- **The build succeeded but could not be recorded.** The build job logged `compile.stamp_write_failed`, usually from a read-only or full filesystem. Fix it and re-run.
- **Nothing proves the build cannot work.** This covers a crashed or cancelled build job, a `preproc` or filelist error, and inputs changed since the failure. The job recompiles at its simulation size, writes `compile.retry.log` in its run directory, and logs `compile.prebuilt_stamp_invalid`.

`cfg-dispatch.compile` does not size that recompile. Fix whatever changes the inputs, or size the simulation reservation for compilation.

## Interrupted runs: warn, cancel, adopt

If the head process dies (late `Ctrl-C`, dropped SSH session, login node reboot), its Slurm jobs keep running. Every `--dispatch slurm` run checks the suite's `artefacts/.dispatch/` records at start-up for other runs whose jobs are still queued. `--orphans` (or `cfg-dispatch.orphans`) chooses what to do with them:

| Policy | Effect |
|---|---|
| `warn` (default) | Logs `dispatch.orphans_found` with the run and job IDs, then submits a fresh fleet. The old jobs keep running. |
| `cancel` | Cancels the old jobs and waits until the queue no longer holds them, then submits. If jobs remain after 30 seconds, nothing is submitted and the run fails with `dispatch.orphans_cancel_failed` naming the IDs to cancel by hand. |
| `adopt` | Submits nothing. Waits on the old jobs, collects their results, and reports them as this run's (`dispatch.orphans_adopted`). |

The head records each array slice as soon as the scheduler accepts it, and a retry round's jobs before each wait to resubmit a refused `sbatch` and before it waits on the round. `cancel` therefore reaches every job a killed head had queued, except retry jobs accepted since the round's last record when the head was killed during a later `sbatch` of that round. A run that died while still submitting can never be adopted. `--orphans` has no effect for `local` and `local-parallel`; `--orphans adopt` there is a fatal error.

A head can also die while it waits on its [coverage tail job](#run-the-coverage-tail-as-a-job), which keeps writing `cov_dir/`. `rb test`, `rb randtest` and `rb regression` check the command root's `artefacts/.dispatch/coverage/` records at start-up too:

- `cancel` cancels that job before submitting anything, as for a fleet.
- `warn` logs `dispatch.coverage_orphan_found` and leaves it running. This run's coverage tail then waits for it to leave the queue before writing `cov_dir/` (`coverage.tail_awaiting_orphan`). If `max-wait` expires first, this run's tail fails as `tail_failed` (exit 1) and the job is left running; it may still write its own manifest and model into `cov_dir/` afterwards.
- `adopt` logs the same warning, but a coverage job cannot be adopted: the head that would read its answer is gone. `adopt` still needs an interrupted fleet to collect, so with only a coverage job left the run stops with the usual `--orphans adopt found no interrupted run` error. When it does adopt a fleet, the coverage tail waits as under `warn`.
- Under `--run-tag` the records live in that tag's `artefacts/.runs/<tag>/.dispatch/coverage/`, while `cov_dir/` is shared by every tag. A coverage job orphaned under another tag, or untagged, is not seen.
- Without a Slurm backend (`local`, `local-parallel`, and always for a `rb randtest -r` replay) nothing is checked: the tail writes `cov_dir/` even if an earlier Slurm run's coverage job is still running there.

`adopt` needs exactly one orphan recorded from the same invocation: the same test config, tests, run IDs, per-test plan, builder options, `--extra-sim-timeout`, `--rebuild`, and reservations. Any difference is a fatal error naming the test and field. A `rb randtest` run that draws fresh seeds can never be adopted, and two orphans with live jobs are also fatal.

## Retry license-queue timeouts

Retry is off until `retry.attempts` is nonzero. It applies to simulation jobs only and only when the evidence points at a VCS license wait: the Slurm state is `TIMEOUT`, `NODE_FAIL`, or `PREEMPTED`, the captured output ends in license-queue banner text after the last `-licqueue` marker, and the suite's build job succeeded or, for a build the verilate job released, the verilate job recorded it built. For `local-parallel`, the queue text alone is enough.

Retry delay grows as `backoff-sec * 2^(n-1)` up to `backoff-max-sec`, with jitter; a `--begin` in `sbatch-args` overrides it. `max-wait` bounds each collection round, not the whole run. Each retry writes `slurm-<tag>-retry<N>.log`, and `rtl_buddy.log` gives the reason. An exhausted retry stays a failure.

Where available, prefer Slurm `Licenses=` with `--licenses=<name>:1`, so jobs wait without holding an allocation. VCS waits under `-licqueue` count against the time limit, so give `compile.time` headroom and keep `parallel` within the license pool.

## Monitor and stop a run

At normal verbosity the console shows submission lines with job IDs, progress at each `progress-interval`, a line when each suite drains, and a warning with outstanding IDs when `max-wait` expires. Set `progress-interval: 0` to silence progress; events stay in the log.

On timeout or `Ctrl-C`, the head cancels the outstanding jobs. If jobs survive `scancel`, `dispatch.orphans_cancel_failed` names them, and the next run finds them as orphans.

Logs are separated by process:

| Process | rtl_buddy log | Related files |
|---|---|---|
| Head | `<suite>/rtl_buddy.log` | Console output |
| Simulation | `artefacts/<test>/dispatch/rtl_buddy-<tag>.log` | `result-<tag>.json`, `slurm-<tag>.log` or `local-parallel-<tag>.log` |
| Verilate | `artefacts/.dispatch/verilate-rtl_buddy-<pid>.log` | `verilate-<pid>.log` |
| Build | `artefacts/.dispatch/build-rtl_buddy-<pid>.log` | `build-<pid>.log` |

`<tag>` is the run ID or `single`; `<pid>` is the head process ID. In `.dispatch`, every `<pid>` is followed by `-<token>`, for example `build-rtl_buddy-<pid>-<token>.log`; use a glob.

- Regressions that list several test configs from one directory get a namespace directory under `.dispatch`, such as `artefacts/.dispatch/tests-7a91c2d4e6f8/`. If two configs expand tests onto the same per-test directory, the regression exits before submitting; rename one test or separate the configs.
- `--run-tag <name>` moves these paths into `artefacts/.runs/<name>/`. The shared build directory stays put, so tagged runs reuse one build. See [Namespace concurrent runs](execution-context.md#namespace-concurrent-runs).
- Each test's `result-<tag>.json` includes its build record, which [`rb graph results`](graph.md#results-overlay) shows.

## Apply reservation advice

After a Slurm run, rtl_buddy compares reservations with `sacct` usage and reports suggested edits. It never changes configuration. Disable advice with `rightsize: {report: false}`; it requires accounting data. Query `sacct` without `-X` for step rows.

Advice uses each test's peak across this invocation:

- Below `over-threshold`, reduce the reservation. Lower the threshold to report fewer reductions.
- Above `near-limit`, or after `TIMEOUT` or `OUT_OF_MEMORY`, raise it. Increases appear first because under-reservation fails work.
- Suggestions are peak times `margin`, floored at 5 minutes and 128 MiB.
- Simulation time advice requires Verilator; VCS license waits distort elapsed time. Memory advice needs a run longer than the accounting interval, except after an OOM kill.

Apply the explicit `edit_hint`, rerun, and confirm the finding clears. Use representative levels and seeds; a smoke run cannot size a nightly reservation.

Machine output always includes all findings in `payload.reservation_advice`:

- `edit_hint.file` is absolute; `edit_hint.path` names the controlling YAML field. Environment overrides use `path: env` without a file. Never derive the target from a test name: inheritance and modes can point elsewhere.
- `phase` is `sim`, `compile+sim`, `compile`, or `verilate`.
- Inapplicable `reg_level`, `allocated`, `suggested_total`, and `aggregate_delta` are omitted; treat absence as null. Regression levels are per finding; build jobs have no simulation-level filter. Findings have no `event` field.

A nonempty list logs one INFO `rightsize.summary` with `total` and direction `counts` (`raise`, `reduce`). Individual `rightsize.advice` events require `--debug`.

## Read advice for the build and verilate jobs

The build job gets a row named `(build job)` with `phase: compile`, and a split suite also gets `(verilate job)` with `phase: verilate`. Both suggest `time` in either direction, `cpus` only downward, and `mem` upward after an `OUT_OF_MEMORY` kill. Memory suggestions use the larger of the reservation and observed peak, multiplied by the configured margin; sampled memory alone produces no build advice.

- The `cpus` suggestion appears only when the job ran one build at a time. With `compile.parallel` above 1, size `parallel` first, then read `cpus` from a `parallel: 1` run.
- A `reduce` is withheld when every build was reused, when the head has no per-build records, or when the job ended within one accounting interval. `rightsize.build_advice_withheld` records why. `raise` advice is unaffected.
- When the value is a sum of several builds, or a figure that two builds or the whole-job floor produce equally, no single entry can lower it, so `reduce` is withheld. A `raise` names the contributing testbench and translates the total into that entry's own new value.
- `edit_hint` identifies the winning testbench, suite, or root compile field, including its mode and `.verilate` layer where applicable.

## Judge cpu advice against requested cpus

Cpu efficiency is measured against the cpus requested, not allocated, so a partition that allocates whole cores does not make single-threaded runs look half used. The table shows `4 (8 allocated)` when the two differ. `mem` and `time` advice use the scheduler's own figures.

## Handle cpu overrides in sbatch-args

`cfg-dispatch.sbatch-args` is appended after the generated reservation flags, so these options change what jobs actually request:

- `-c` / `--cpus-per-task`
- `-n` / `--ntasks`, `--ntasks-per-node`, `-N` / `--nodes`
- A GPU count with `--ntasks-per-gpu` and no `--ntasks`

`SBATCH_NTASKS`, `SBATCH_NTASKS_PER_NODE`, and `SBATCH_NODES` count too; a command-line option beats its variable. `SBATCH_CPUS_PER_TASK`, `--exclusive`, `--overcommit`, and placement options do not.

While an override is in force, `cpus` findings point at `cfg-dispatch.sbatch-args` (`path: env` when only the environment set it) and say which field it superseded. `suggested` is the whole-job cpu count, and the note says which fields can take it:

```
sbatch-args `--cpus-per-task=4` sets this job's cpu request, superseding
tests[name=wr_single].resources.cpus; change it there. Suggested value is
the whole-job cpu count.

`--ntasks=4` multiplies this job's cpu request: the generated --cpus-per-task
from tests[name=wr_single].resources.cpus still applies, so the request is 8
per task x 4 tasks. Suggested value is the whole-job cpu count — lower
tests[name=wr_single].resources.cpus, the task count in sbatch-args, or both;
no single one of them takes it.

sbatch-args supersedes tests[name=wr_single].resources.cpus: `--ntasks=4` and
`--cpus-per-task=2` set this job's cpu request together. Suggested value is the
whole-job cpu count — decompose it across them per sbatch's own precedence; no
single one of them takes it.
```

A test whose retries ran under different cpu requests gets no `cpus` row (`rightsize.cpus_advice_withheld`). A direct `--cpus-per-task` in `sbatch-args` also removes the compile `cpus` floor.

## Troubleshoot reservations, arrays, and waits

- **`config.unknown_key_rejected`:** an unknown reservation or `cfg-dispatch` key stops configuration loading with exit code 2. Rename it to the suggested key or remove it. See [Parallel dispatch](../reference/yaml.md#parallel-dispatch).
- **`dispatch.reservations_ignored`:** `local-parallel` does not enforce `cpus`, `mem`, or `time`. Lower `--jobs` if memory runs out.
- **`OUT_OF_MEMORY` (Slurm) or `Killed` / exit 137 (local):** raise the field named by `reservation_advice[*].edit_hint`, not `sim_timeout`. Elaboration of large generated structures can be the memory peak.
- **sbatch refuses an array:** set `cfg-dispatch.max-array-size` or `max-array-tasks`. `dispatch.max_array_size_unknown` (INFO) means no limit could be read.
- **`dispatch.submit_deferred`:** sbatch refused a submission because the cluster's job queue is full (`MaxJobCount`) or the controller reported `I/O error writing script/environment to file`. Every submission is retried this way: verilate, build, sim and elab jobs and arrays, test retries, the coverage job and P&R stage jobs. The head waits 30 s, doubling up to 5 min, and resubmits. It stops 30 min after the first attempt; the run then exits 2 with a message naming the job (`sbatch failed for build job ...`, `sbatch failed for sim job <test> ...`, `sbatch array submit failed (<N> jobs, ...)`), the retry count and sbatch's message, and cancels what it already submitted. Rerun once the controller accepts submissions again. For `rb pnr --dispatch slurm`, a cancel or `Ctrl-C` ends the wait at once. Other refusals are not retried.
- **`dispatch.submit_unanswered`:** sbatch reported `Socket timed out on send/recv operation`, so the controller may have queued the job without answering. Resubmitting could run the job twice, so the head never does. It searches the queue for a job with the submission's name and directory, submitted by you since the attempt, after 30 s, 90 s and 210 s. A job found is taken as the submission's (`dispatch.submit_adopted`) and the run goes on. With several clusters in `sbatch-args` there is no one queue to search. Otherwise, or when several such jobs are found, the run exits 2 with `sbatch failed for <job> (... not resubmitted ...)` and the `squeue` command that finds the job if the controller queued it after all; cancel it before rerunning. A P&R stage submission stopped by its own timeout (`sbatch did not answer within ...`) fails at once, since its job may already be queued.
- **`dispatch.max_wait_exceeded`:** jobs were still outstanding at `max-wait`. Run the printed `squeue` command. The head cancels them.
- **`dispatch.wait_poll_failed`:** `squeue` timed out, the cluster is unreachable, or the head could not start `squeue` (`squeue could not be started: ...`, such as `Resource temporarily unavailable` on a submit host out of processes). The jobs are still treated as outstanding, never as finished, and polling continues until `max-wait`.
- **`dispatch.wait_states_unfiltered`:** an old `squeue` refused the state filter, so a held job can be reported finished early.
- **`dispatch.result_missing`:** a job produced no result. It counts as a failure unless the message says it is being retried.
- **`dispatch.retry_abandoned`:** a retry could not be submitted; the earlier result stays scored.
- **`dispatch.orphans_found` / `dispatch.orphans_cancel_failed` / `dispatch.coverage_orphan_found`:** see [Interrupted runs](#interrupted-runs-warn-cancel-adopt).

## Troubleshoot builds

- **`dispatch.build_job_deduped` and the build job stays `PENDING`:** inspect the job it waits for with `squeue -j <ids> -O JobID,State,Reason` and `scontrol show job <id>`. `RUNNING`, or `PENDING` for `Resources` or `Priority`, is normal; cancelling it discards a build this run will reuse. `scancel` it only if it is held (`JobHeldUser`, `JobHeldAdmin`), unschedulable (`PartitionConfig`, `BadConstraints`), or an abandoned run.
- **`build_job.group_input_drift`:** configs that share one build have different inputs. Give the config its own build, or fix the hook that rewrites the input per test.
- **`build_job.group_failure_adoption_declined`:** a config shares a build whose most recent compile failed (the event's `leader` names that compile's test), but its inputs differ, the compiler was killed by a signal, or the failure may be transient (a license wait or an out-of-memory signature in the transcript), so it compiles again. A hook that rewrites a listed input per test causes the first; for an out-of-memory failure, raise `compile.mem` or lower `compile.parallel`.
- **`compile.build_stamp_rejected`, `compile.stamp_write_failed`, `compile.prebuilt_stamp_invalid`:** see [Recover when a gated job cannot use the build](#recover-when-a-gated-job-cannot-use-the-build).
- **`build_job.released_build_changed`:** a build with a released simulation changed before the build job checked it, because another run rebuilt or pruned the shared directory, or an input the build consumed was edited mid-run. With `preproc_ran: true`, the verilate job left the test no usable build, often because its `preproc` failed there, and its `preproc` in the build job put it in that build. Simulations that found the build usable ran on it; those that did not fail naming the reason. Re-run, and find what touches the directory, or why the verilate job's `preproc` failed, if it recurs.
- **`postproc.log_unreadable`:** a simulation ran but its `test.log` could not be read when it was graded, so the row has no verdict. Under a split compile the row names the build job's log, which says whether that job ran the test's `preproc` meanwhile.
- **`dispatch.binary_mismatch`:** runs of one build directory did not all use the same executable, because one run rebuilt it while others used it. Results are scored as they ran; re-run to confirm.
- **`compile.verilation_incomplete`:** the successful verilation record lacks a generated-file inventory, or a recorded makefile, C++ source, or header is missing, including hierarchical sub-model files. The event names the record and missing files. The job regenerates under the build lock with `--no-skip-identical`, so Verilator's timestamp shortcut cannot preserve incomplete output; do not delete another running job's cache. A record without an inventory requires one regeneration before reuse.
- **`compile.build_phase_fallback`** (`marker-missing`, `marker-stale`, `marker-foreign`, `verilation-incomplete`, `no-verilate-unsupported`, and for a build with `-CFLAGS`/`-LDFLAGS` `verilation-missing`, `verilation-foreign`, `verilation-unusable`): the build job verilated for itself. The result is correct but unsplit.
- **`compile.verilate_failed`:** verilation failed; the build job reports it per test.
- **`compile.verilate_marker_write_failed`:** the verilate output could not be recorded, so the build job compiles that build in full.
- **`compile.license_queued`:** a VCS build waited for a license. Add `compile.time` headroom or lower `parallel`.
- **`build_job.compile_worker_error`:** the build job's compile raised an error. The test counts as a compile failure and its simulation job retries the compile.

## Troubleshoot early release

- **`dispatch.gates_unavailable` / `dispatch.release_failed`:** the build or verilate job could not release its simulations, or the scheduler refused. Those jobs start when the build job ends. A timeout or unusable `scontrol` turns release off for the rest of that job.
- **`dispatch.release_skipped`:** a build's record could not be written, so its jobs are not released.
- **`dispatch.release_unavailable`:** `scontrol` is not on the compute node's PATH; nothing is released early.
- **`dispatch.build_result_partial` / `dispatch.build_result_final_write_lost`:** the build job did not finish, or its final record was lost. The head uses the records it has; tests without one count as missing results.
