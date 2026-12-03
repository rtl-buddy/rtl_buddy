---
description: Run tests on one machine or a Slurm cluster, set job reservations, and recover from failed or interrupted runs.
---

# Parallel dispatch

Use parallel dispatch when a regression takes too long to run one test at a time. Start with the cores on your own machine. If your project uses Slurm, you can send the same regression to the cluster.

## Choose a backend

| Backend | Use it when |
| --- | --- |
| `local` | You want one job at a time in the calling process. This is the default. |
| `local-parallel` | You want several jobs on the current machine, limited by `-j` or `cfg-dispatch.jobs`. |
| `slurm` | You have a cluster and want scheduler reservations and per-array concurrency limits. |

Use `--dispatch` on `rb test` or `rb elab` to opt in. Regressions and randomized tests can take their default from [`cfg-dispatch.backend`](../reference/yaml.md#parallel-dispatch).

- Dispatch implies [`--share-build`](tests.md#sharing-compiled-builds-across-tests).
- `rb pnr --dispatch slurm` runs each stage of a P&R run as a chained job, sized by the run's `resources:` over `cfg-dispatch.resources`. See [Dispatch the stages to Slurm](pnr.md#dispatch-the-stages-to-slurm).

## Run on one host

From a project with a regression configured, run:

```bash
rb regression --dispatch local-parallel -j 4
```

Read the usual regression results when the run finishes. If a build fails, open the test's `compile.log`. Tests that share a build compile once. A simulation waits for its suite's build job to finish if the suite has one.

`-j` limits concurrent jobs across all suites. Choose a number whose heaviest jobs fit in your machine's memory. The local pool doesn't enforce Slurm reservations. Press Ctrl-C to stop the run and its children.

## Meet the Slurm requirements

Run `rb tool-check --explain slurm` from the submit host. Make `sbatch`, `squeue`, and `scancel` available there. Use `sacct` for accounting and reservation advice. Put `scontrol` on the submit host to read array limits and on the build nodes to let simulations start as their builds finish.

Use shared storage. The project, tools, Python environment, and artefacts must be accessible at the same absolute paths on the submit and compute hosts. Workers use the Python interpreter that started the run.

## Follow a Slurm run

```bash
rb regression --dispatch slurm
rb randtest my_test 500 --dispatch slurm
rb test smoke reset_error --dispatch slurm
```

The terminal prints job IDs. Each suite builds once per distinct set of compile inputs. Slurm groups simulations with matching reservations into arrays, which are groups of jobs the scheduler manages together. A compile failure marks the tests that need that build as failed and leaves unrelated builds running. A compile failure and a scheduler failure both report `FAIL`. Check `fail_stage` in the result for `compile` or `dispatch` and read the corresponding log.

Start with the final results table, just as you would for a local run. If a job has no result or stalls in the queue, see [Monitor and stop a run](#monitor-and-stop-a-run).

## Configure dispatch

For example, set the partition and default simulation and compile reservations in `root_config.yaml`:

```yaml
cfg-dispatch:
  backend: slurm
  sbatch-args: [--partition=verif, --account=chip]
  resources: {cpus: 2, mem: 4G, time: "01:00:00"}
  compile: {cpus: 8, mem: 16G, time: "02:00:00"}
  max-jobs-per-array: 200
```

Quote every `time` value. The array throttle applies separately to each array, including when Slurm's [array-size limits](../reference/yaml.md#array-limits) split one group. See the [YAML reference](../reference/yaml.md#parallel-dispatch) for defaults and valid fields.

## Set per-test resources

Start from the project defaults. Override the testbench in `tests.yaml` when most of its tests need similar resources, or override a single test when it needs more. In this fragment of an existing suite, the tests keep the same CPU request and use different amounts of memory and time.

```yaml
testbenches:
  - name: axi_tb
    resources: {cpus: 2, mem: 8G, time: "00:30:00"}
tests:
  - name: axi_smoke
    testbench: axi_tb
  - name: axi_soak
    testbench: axi_tb
    resources: {mem: 24G, time: "04:00:00"}
```

Use `modes: {cov: {mem: 32G}}` inside a reservation if the extra memory is only needed for a coverage build. See [Per-mode reservations](../reference/yaml.md#per-mode-reservations) for how builder modes and overrides combine.

## Set compile resources per suite and testbench

Set top-level `compile:` in `tests.yaml` when a suite needs more time or memory than the project default. Set `testbenches[].compile:` when one testbench needs an exception. A simulator that builds inside its simulation job reserves enough for both phases.

The suite reservation is the floor for its build jobs. When several builds run at once, allow for their combined memory and total elapsed time. Follow the [compile reservation reference](../reference/yaml.md#compile-reservations) if you set both suite and per-testbench limits.

## Compile several builds at once

Set `compile.parallel` at the project or suite level to compile several distinct builds in one build job. Start with a size that fits the partition's nodes and, for VCS, the available licenses. With no per-testbench memory overrides, `compile.mem` must cover the whole job. Allow enough `compile.time` for all the batches of builds to finish.

Keep `preproc` hooks from editing another test's compile inputs while it builds. When a hook generates a build input, skip the write if the bytes would stay the same. Write changed inputs to a temporary file, then rename it over the target. If an input changes during compilation, its build may run again.

## Split verilation from the C++ build

Verilator first translates RTL to C++, then builds the executable. Slurm gives these phases separate jobs by default. Tune `compile.verilate.mem` when translation runs out of memory. Use `compile` for the C++ build and set `compile.cpus` to match the threads each build uses, before the `parallel` multiplier.

Set `compile.split-verilate: false` if you want one build job. If the log says `compile.build_phase_fallback`, that build ran both phases in its build job.

With `scontrol` available on the build node, a completed build can release its simulations while the remaining builds continue. If you need your own Slurm dependency to hold simulations, set it in `sbatch-args`. See [`sbatch-args` behavior](../reference/yaml.md#sbatch-args-behavior).

## Check that every build compiles

```bash
rb -E comp regression --dispatch slurm
rb -E comp regression --dispatch local-parallel -j 4
```

This runs the builds and skips simulation. A successful compile reports `NA` with `early_stop: true` in its `result.json`. An unexpected compile failure reports `FAIL` and the command exits 1. A configured [expected compile failure](expected-failures.md#expect-a-compile-failure) can report `XFAIL`. A later full run can reuse the builds for unchanged inputs. Use `--dispatch local` for the other early stops.

## Run the coverage tail as a job

On Slurm, RTL Buddy submits coverage merging and report generation after the simulations finish. A run with only a manifest to write stays in the submitting process. Without Slurm, run on a host with enough memory for the merge.

Size the Slurm job with `cfg-dispatch.coverage`. Check `cov_dir/` for the reports and `artefacts/.dispatch/coverage/` for the job logs. See [Read a failed merge](coverage.md#read-a-failed-merge) for which memory or timeout setting to change.

## Use a non-default or several Slurm clusters

Select a cluster with `-M name` in `sbatch-args` or with `SBATCH_CLUSTERS`. The submit arguments win. When you pass a list of clusters, their array limits may differ. Set [an array limit](../reference/yaml.md#array-limits) that works on any cluster Slurm can select.

## Tag job names for one caller

When CI shares a Slurm account with developers, use a job tag to find the pipeline's Slurm jobs:

```bash
RTL_BUDDY_JOB_TAG=ci-1234-1 rb regression --dispatch slurm
squeue --me --noheader --format='%i %j' | grep ' ci-1234-1:'
```

Use 1 to 64 letters, digits, dots, underscores, or hyphens. A [run tag](execution-context.md#namespace-concurrent-runs) changes artefact paths. A job tag changes names in the scheduler. A custom `--job-name` replaces the tag on simulation jobs.

## Monitor and stop a run

Watch the console for submitted job IDs, progress, and cancellation or timeout messages. Use the printed `squeue` command if a run reaches `max-wait`. On timeout or Ctrl-C, RTL Buddy attempts to cancel outstanding jobs. If jobs survive, the log names them. A process killed before it can cancel jobs can leave them running.

| What to inspect | Where to look |
| --- | --- |
| Submission and collection | Suite `rtl_buddy.log` |
| Simulation worker and scheduler output | `artefacts/<test>/dispatch/rtl_buddy-<tag>.log` plus `slurm-<tag>.log` or `local-parallel-<tag>.log` |
| Build or translation worker | `artefacts/.dispatch/build-rtl_buddy-*.log` or `verilate-rtl_buddy-*.log` |

In the simulation paths, `<tag>` is the run ID or `single`. With [`--run-tag`](execution-context.md#namespace-concurrent-runs), look under `artefacts/.runs/<name>/`. Runs with several test configs in one directory can also have suite-specific subdirectories in `.dispatch/`.

## Interrupted runs: warn, cancel, adopt

If the submitting process dies, Slurm jobs may keep running. Use the same artefact tree and add one of these options to the next Slurm command.

| Policy | What it does |
| --- | --- |
| `--orphans warn` (default) | Lists live jobs and submits a fresh run. |
| `--orphans cancel` | Cancels the previous jobs before submitting. If cancellation fails, cancel the reported IDs before rerunning. |
| `--orphans adopt` | Collects the results from one matching interrupted run without submitting more jobs. |

Adoption needs the same tests, seeds, build settings and reservations. A fresh random-seed run can't adopt its previous jobs. A compile-only run can be adopted by another compile-only run.

An orphaned coverage job can still write to `cov_dir/`. If only the coverage job survived, choose `warn` to wait for it or `cancel` to stop it. Adoption requires an interrupted test run. Check other run tags and local reruns yourself, because they can share that output directory. See [Orphaned jobs](../reference/yaml.md#orphaned-jobs).

## Retry license-queue timeouts

Set `cfg-dispatch.retry.attempts` to retry simulation jobs that ran out of time waiting for a VCS license. The [retry settings](../reference/yaml.md#parallel-dispatch) control the delay. Read the per-attempt scheduler log, such as `slurm-<tag>-retry<N>.log`. On `local-parallel`, the filename starts with `local-parallel-`. Retries reuse the simulation log and get a separate `max-wait` window. For builds that wait on licenses, give `compile.time` headroom, lower `compile.parallel`, or request a license through Slurm if your cluster supports it.

## Apply reservation advice

After a Slurm run with accounting, RTL Buddy suggests CPU, memory, or time changes. Apply the reported `edit_hint` and rerun with representative tests and seeds. Smoke-test usage may underestimate what a full regression needs. The hint names the setting that actually controls the reservation, including a builder mode or an [`sbatch-args` override](../reference/yaml.md#sbatch-args-behavior).

Fix increases first. If there's no CPU advice for a parallel build, try a representative run with `compile.parallel: 1` to size one build. Review VCS time limits with license waits in mind. An accounting interval longer than the run can also leave too little data for advice.

In machine output, read `payload.reservation_advice`. Each `edit_hint.file` is absolute and `edit_hint.path` is the controlling YAML field. An environment override uses `path: env` without a file. `phase` is `sim`, `compile+sim`, `compile`, or `verilate`. Inapplicable `reg_level`, `allocated`, `suggested_total`, and `aggregate_delta` are omitted. Findings have no `event` field. The log's `rightsize.summary` event counts increases and reductions. Enable `--debug` to log each finding. A CPU suggestion gives the whole-job count, so check the tasks and CPUs per task before applying it.

<details>
<summary>Examples of CPU advice when submit flags override a reservation</summary>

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

</details>

## Troubleshoot reservations, arrays, and waits

| Symptom | What to do |
| --- | --- |
| `OUT_OF_MEMORY` on Slurm or a local job exits 137 | On Slurm, raise the compile, translation, or test reservation named in the advice. For `local-parallel`, lower `-j`. |
| Slurm refuses an array | Check the site limit and set [`max-array-size` or `max-array-tasks`](../reference/yaml.md#array-limits). |
| `dispatch.submit_deferred` | The controller is temporarily refusing submissions. RTL Buddy retries for up to 30 minutes. Rerun after the controller accepts jobs if that window expires. |
| `dispatch.submit_unanswered` | The controller may have queued the job. Use the printed `squeue` command to check. If you find a leftover job, cancel it before rerunning. |
| `dispatch.wait_poll_failed` | Check the submit host and cluster connection. The run still treats those jobs as outstanding. |
| `dispatch.result_missing` | Inspect the job log and Slurm state for a kill, node failure, or failed dependency. A missing result counts as a failure. |

## Troubleshoot builds

- **`dispatch.build_job_deduped` or `compile.build_lock_wait`** means another run is building for the same suite or directory. Check the job in `squeue` or `scontrol show job <id>`. If it's running or waiting for resources, let it finish and reuse its build.
- **`build_job.group_input_drift`** means tests sharing a build ended up with different inputs. Check for a hook that generates different bytes per test or host. Give tests that need different inputs their own builds.
- **`compile.build_stamp_rejected`** means the worker couldn't use the shared build it was assigned. Use the logged reason to check for a missing or invalid build record, changed inputs, or a path that differs across hosts.
- **`compile.stamp_write_failed`** means the build could not save its result for the simulations. Check for a full or read-only filesystem and rerun.
- **`build_job.released_build_changed` or `dispatch.binary_mismatch`** can mean another run rebuilt or removed files while simulations were using them. Rerun once the build directory is stable. Preserve compiled files while jobs still use them.
- **`compile.prebuilt_stamp_invalid`** means the simulation job retried compilation with its own reservation. See its `compile.retry.log` for the result. Fix the changed inputs or give that job enough memory and time to compile.

Use [`--rebuild`](tests.md#sharing-compiled-builds-across-tests) to bypass reuse when an input isn't tracked. For several checkouts sharing one cache, [`compile.serialise-checkouts`](../reference/yaml.md#parallel-dispatch) makes builds from the same Slurm user wait in the queue instead of racing.
