---
description: Run multiple simulation suites from regression.yaml, filter by regression level, and choose local or parallel dispatch.
---

# Regressions

A regression runs tests from one or more suites and combines their results in one table. Use `regression.yaml` to list the suites. You can give quick and expensive tests different levels so one file serves both local checks and longer runs.

## Configure a regression

Create a `regression.yaml` that lists each suite's `tests.yaml`. A suite is a group of tests that share that file.

```yaml
rtl-buddy-filetype: reg_config

test-configs:
  - design/block_a/verif/tests.yaml
  - design/block_b/verif/tests.yaml
```

Write each suite path relative to `regression.yaml`. Look beside that file for the regression log and merged outputs. Each suite keeps its detailed log and artefacts beside its own `tests.yaml`. See [YAML Formats](../reference/yaml.md#regressionyaml) for the schema.

## Resolve the manifest

Run `rb regression` from the project directory to use the default list of suites. To run a particular list, pass its path relative to your current directory.

```bash
rb regression --reg-config path/to/regression.yaml
```

Otherwise RTL Buddy checks, in order:

1. `./regression.yaml` in the invocation directory.
2. `cfg-rtl-reg.reg-cfg-path` in `root_config.yaml`.

Other flow regressions follow the same order: explicit `-c`, then `./<flow>_regression.yaml`, then `cfg-rtl-reg.<flow>-reg-cfg-path`. Declare non-root flow manifests in `cfg-rtl-reg` so graph discovery can find them.

## Filter by regression level

Set a test's `reglvl` in `tests.yaml` to control which runs include it. Choose an upper level, or set both bounds to run only a band of tests. Tests within the inclusive range run. The rest report `SKIP`.

```bash
rb regression --reg-level 2000
rb regression --start-level 1000 --reg-level 3000
```

The default upper level is 0, so an unqualified regression runs only tests with `reglvl: 0`. A test may set one level or builder-specific levels; see [Tests](tests.md#filter-by-regression-level).

## Reuse compilation

Use `--share-build` when multiple tests use the same compile inputs. They can share one build even if they run with different simulator arguments.

```bash
rb regression --share-build
```

The console reports reuse once per build directory. Check a test's `compile.log` to see whether that test reused a build. Use `--rebuild` to force recompilation. Verilator, VCS, Icarus and xezim support sharing. See [Sharing compiled builds](tests.md#sharing-compiled-builds-across-tests) for what triggers a rebuild.

## Replay a seeded regression

Save the master seed from the run summary so you can reproduce every selected test's random seed.

```bash
rb regression --master-seed 20260914
rb regression --master-seed 20260914 --dispatch slurm
```

The master seed appears once in the run summary and machine payload. Each test's seed is independent of suite order and dispatch timing, and a dispatched plan carries the seeds to its workers. The same command on the same project layout reproduces the seeds without old artefacts. See [Run with randomized seeds](tests.md#run-with-randomized-seeds).

## Run in parallel

The default `--dispatch local` runs tests sequentially in the current process. For parallel execution:

```bash
rb regression --dispatch local-parallel -j 4
rb regression --dispatch slurm
```

- Dispatch implies shared builds. RTL Buddy expands each suite, creates one build job for the suite's unique compile keys (two chained jobs when [verilation is split off](dispatch.md#split-verilation-from-the-c-build)), runs the dependent simulation jobs and combines their results.
- `local-parallel` uses subprocesses on the current host and needs no scheduler. It cannot enforce `resources:` reservations or collect usage telemetry.
- Slurm needs a Linux submit host, Slurm client commands and a filesystem shared with the compute nodes.

See [Parallel Dispatch](dispatch.md) for cluster configuration, resources, failure recovery and job accounting.

## Run two tiers at once

Two regressions in one checkout write the same `artefacts/<test>/` paths, and the second fails on the [artefact-tree lock](execution-context.md#handle-an-artefact-lock). Give each a `--run-tag`:

```bash
rb -B verilator regression --run-tag verilator &
rb -B icarus regression --run-tag icarus &
wait
```

Each run gets its own tree, lock, log and results overlay under `artefacts/.runs/<tag>/`, while shared builds stay shared. Convert each run's results with `rb graph results --run-tag <tag>`. See [Namespace concurrent runs](execution-context.md#namespace-concurrent-runs) for the path table and tag rules.

## Read the results summary

Find the `Results:` line below the table to see how many tests passed, failed, or were skipped. The test rows above it name the suite and test for each result. The console report goes to stderr.

```text
Results: 780 PASS, 3 FAIL, 2 SKIP (785 total)
```

To hide `PASS`, `SKIP`, and `XFAIL` rows:

```bash
rb --print-failures-only regression -c regression.yaml
```

Machine mode filters by default. The tally always counts every verdict; stdout results and the log's `summary` event retain all rows. See [Machine mode](../agents.md#machine-mode).
