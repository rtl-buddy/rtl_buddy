---
description: Collect Verilator or xezim coverage, merge and export results, and inspect saved coverage by file, module, point, and test.
---

# Coverage

Use coverage to see which parts of your design the tests exercised, such as a branch or a signal changing value. RTL Buddy can collect coverage with Verilator or xezim and combine it across tests. Read the results with `rb cov`, the hub, or the machine-readable interfaces.

For this example, start in a project with a regression configured. For HTML output with Verilator, select a builder mode called `cov` that enables coverage, set `use-lcov: true`, and install `genhtml` from LCOV. The next section shows how to set up the Verilator mode.

```bash
rb -M cov regression --coverage-merge --coverage-html
rb cov summary
```

Open `coverage_merge.html` beside the regression manifest for the HTML report, or read the `rb cov summary` table for totals and files with the lowest coverage.

## Enable coverage

To collect coverage with Verilator, add a `cov` mode under your builder and a `cfg-coverage` entry in `root_config.yaml`. The mode adds coverage counters to the simulation build. Run the test or regression with `-M cov`.

```yaml
cfg-rtl-builder:
  - name: verilator
    builder: verilator
    builder-simv: obj_dir/simv
    builder-opts:
      cov:
        compile-time: --binary -sv -o simv --coverage
        run-time: +verilator+rand+reset+2

cfg-coverage:
  - name: verilator
    use-lcov: true
```

```bash
rb -M cov test basic
rb -M cov regression
```

`cfg-coverage.name` must match the simulator family. `use-lcov: true` enables LCOV conversion and HTML generation.

`--coverage` turns on every kind of Verilator coverage. If you select the kinds one by one, include each metric you expect to report.

- With Verilator 5.054 or newer, add `--coverage-branch` to count `if`/`else` and `?:` branch points. Without it, branch points are missing from `rb cov` and the coverage model. `--coverage-line` counts the two `if` and `else` blocks as line points, and the LCOV branch figure counts only lines with multiple points.
- Verilator 5.052 and earlier include branch points in `--coverage-line` and reject `--coverage-branch`.

To configure Coverview packaging, use `cfg-coverview`. See [YAML formats](../reference/yaml.md#root_configyaml).

## Collect coverage with xezim

For xezim, add a builder mode whose `compile-time` options include one starting with `--code-coverage` or `+cover`. Enable this mode even if you already set `assertions:` on the test. Add a `cfg-coverage` entry named `xezim`.

```yaml
cfg-rtl-builder:
  - name: xezim
    builder: xezim
    builder-simv: simv
    builder-opts:
      cov:
        compile-time: --code-coverage=all
        run-time: ""

cfg-coverage:
  - name: xezim
    use-lcov: true
```

Each run writes `artefacts/<test>/coverage.json` (`run-NNNN/coverage.json` for `randtest`) through `XEZIM_COV_DB`. The merge flags work as for Verilator. `--coverage-merge` sums the per-test files in Python into `cov_dir/coverage_merged.json`; there is no xezim merge tool, and `merge-timeout` bounds the merge. The points read differently from Verilator's:

| Metric | xezim points |
|---|---|
| Line | One point per statement, so a line with two statements has two points. `column` numbers the statements on a line from 0. |
| Branch | One point per arm, on the arm's line, named by the arm (`if`, `else`, a case item). |
| Toggle | One point per bit, named `sig[i]`. A bit is hit only when it rose and fell. xezim counts each direction separately, so its own toggle percentage is higher. Toggles have no source line: they are filed under the module's file at line 0. |
| Cover | One point per `cover` statement, named by its label (`label: cover property ...`): from the `name` field xezim writes since 0.11.3 (git 8082de3c), else read back from the source line; an unlabelled point is `cover@<line>`. These give the `F:` figure. Covergroups are not imported. |
| Expression | Not collected. Shows as `UNSP`. |

LCOV export, and the HTML built from it, has line and branch data only. A line's count is its highest statement count, and each branch construct is one block on the construct's line. Coverview gets no toggle or expression datasets.

## Merge and export results

Merge coverage to see what the selected tests exercise together. Choose at most one merge mode. Without one, coverage stays per test.

| Flag | Processing | Outputs |
|---|---|---|
| `--coverage-merge` | Raw merge for summary and HTML; info-process for Coverview | Summary, HTML, Coverview |
| `--coverage-merge-raw` | Raw Verilator merge | Summary, HTML, Coverview |
| `--coverage-merge-info-process` | info-process only | Summary, Coverview; no HTML |

```bash
rb -M cov regression --coverage-merge --coverage-html
rb -M cov regression --coverage-merge --coverage-coverview
rb -M cov regression --coverage-coverview --coverage-per-test
```

`rb randtest` takes the same flags and runs the same merge, model and manifest over its seeds. Each seed is one coverage test named like its artefact directory, `<test>/run-NNNN`, so per-test exports and attribution stay apart. `--coverage-per-test` is regression-only, because it packages one Coverview dataset per test across a regression's suites; `randtest` does not accept it. A replay (`-r`) runs the tail in-process over its one seed, rewriting `cov_dir/manifest.json` and `coverage-model.json` for that seed alone, and never checks for an earlier run's coverage job (see [Interrupted runs](dispatch.md#interrupted-runs-warn-cancel-adopt)).

```bash
rb -M cov randtest basic 50 --coverage-merge
```

`verilator_coverage` is single-threaded, so a raw merge of many tests runs in parallel shards: the databases are split into contiguous groups of at least 16, each group is merged into a partial database in a hidden directory under `cov_dir/`, and the partials are merged into the result, which is the same database. In the head it uses up to 8 of the host's CPUs; a [dispatched tail](dispatch.md#run-the-coverage-tail-as-a-job) uses its reservation. Each process needs roughly as much memory as one merge over all inputs, and `merge-timeout` bounds the whole merge.

To write `coverage_merge.html` beside the run's configuration, set `use-lcov: true` and install `genhtml`. Use `rb tool-check --explain lcov` if the tool is missing. To export an archive for Coverview, install `info-process` and the compatible Coverview tools. For interactive inspection, use `rb cov` or the hub. See the [CLI reference](../reference/cli.md) for all options.

## Add directory and source-point summaries

`--coverage-dir-summary` adds rollups for repo-relative directory prefixes. Repeat the flag, or list one prefix per line in a file. No merge flag is needed:

```bash
rb -M cov regression \
  --coverage-dir-summary src/core \
  --coverage-dir-summary src/mem

rb -M cov regression --coverage-dir-summary-file coverage_dirs.txt
```

Each prefix sums the coverage model's source points (`source_totals`) over the files under it, so the rollup agrees with `coverage-model.json` and `rb cov summary --by-source`. The console prints `Coverage <prefix>: L:… B:… T:… F:…`, where `F` is cover points. In machine output, each `payload.coverage.dir_summary` entry has those ratios as `line`, `branch`, `toggle` and `functional`, and `source_totals` with `found`, `hit` and `ratio` per metric, so disjoint prefixes can be summed. A metric with no points under the prefix, such as line coverage of a directory holding only an interface, is null and prints `UNSP`. If the run produced no model, the summary prints `Coverage directory summary: unavailable (no coverage model)`.

`--coverage-source-summary` adds source-point figures, which differ from the default per-elaboration ones (see [Per-elaboration vs source-point figures](#per-elaboration-vs-source-point-figures)):

```bash
rb -M cov regression --coverage-merge --coverage-source-summary
```

## Read a failed merge

If a run shows `FAIL` in place of a coverage number, check whether the coverage merge failed. The summary distinguishes a failed measurement from a metric the run never collected.

| Token | Meaning |
|---|---|
| `UNSP` | The metric was never measured: not instrumented, or not representable in the source. An LCOV `.info` has no toggle, expression or functional coverage. |
| `FAIL` | The metric was measured, but the only tool run that produced it failed. |

Under `--coverage-merge` and `--coverage-merge-raw`, `verilator_coverage --write` is the only source of toggle, expression and functional coverage. If it is killed, runs out of memory or exits non-zero, those metrics read `FAIL`. Line and branch still report when `use-lcov` or `--coverage-html` is on; otherwise they read `FAIL` too.

```text
Merged Coverage: L:0.92 B:0.95 T:FAIL F:FAIL
Coverage merge FAILED: verilator_coverage --write wrote no merged database, so toggle, expression, functional read FAIL (measurement lost), not UNSP (not instrumented) — see the coverage.merge.failed event
```

The run exits 1, even when every test passed. Results and saved coverage are still written, and the `coverage.merge.failed` event carries the tool's return code and output. If the cause is memory or a killed process, rerun the coverage command on a compute node instead of the submit host; under `--dispatch slurm` the merge already runs in its own job, so raise its reservation in `cfg-dispatch.coverage` (see [Run the coverage tail as a job](dispatch.md#run-the-coverage-tail-as-a-job)). A merge stopped by `cfg-coverage` `merge-timeout` fails the same way. Machine output reports the failure as `merge_failed`.

A dispatched coverage tail that leaves no answer (refused submission, killed job, `max-wait` expiry) is reported as `Coverage tail FAILED` and `tail_failed` in machine output, with the job id and log. No model or manifest is written, every test result is, and the run exits 1. The previous run's `cov_dir/manifest.json` and `coverage-model.json` are removed before the job is submitted, so `rb cov summary`, the MCP coverage tools and the hub never present them as this run's.

## Per-elaboration vs source-point figures

Use the source-point figure to ask whether any test reached a point in the RTL. Use the per-elaboration figure when you need to see coverage for each compiled variant. Verilator records its points per elaborated module, so a parameter change or a different set of defines can give the same source point more than one entry. Here is an example from a suite with seven distinct builds.

| Metric | Source points | Per elaboration |
|---|---|---|
| line | 355/399 (89.0%) | 760/924 (82.3%) |
| branch | 351/374 (93.9%) | 792/954 (83.0%) |
| toggle | 140715/145692 (96.6%) | 290437/313312 (92.7%) |

RTL Buddy reports both figures.

- **Per elaboration** (`totals`) counts a point separately for each build that contains it. A build that missed a block leaves its copy uncovered even if another build hit it.
- **Source point** (`source_totals`) counts a point as covered when any elaboration hit it. Use this figure for a coverage target stated across the whole suite.

Both figures use one unit at every scope, so a test's figure compares with its file's and the run's. A line point is one block of code, not one source line: an `if` arm and its `else` on one line are two points, and the per-elaboration line count equals the `t=line` records in the merged `coverage.dat`. `rb cov summary` shows both figures, and `--by-source` shows the coldest files' source-point figures in the same order. `--coverage-dir-summary` reports source points.

Source points come from the coverage model. A run with only LCOV fallback records no module, so its two figures are equal. If the run produced no model, the summary prints `Coverage source points: unavailable (no coverage model)`.

## Inspect cover-property hits

For Verilator and xezim, machine output lists each labeled user cover point as `{name, file, line, module, hits}` on the test result and in the run-level aggregate. The data comes from the per-test `coverage.dat` (or xezim `coverage.json`); no merge flag is needed. Hits are combined across tests by file, line, name and module, so the same included property compiled into different modules stays separate.

Other simulator families omit the field. Omitted means not collected, not zero coverage.

## Use saved coverage artefacts

Every coverage run writes `<command root>/cov_dir/manifest.json`, even without merging, and `cov_dir/coverage-model.json` with the per-file, per-module and per-point detail. `rb cov` and the hub read these; you do not need to open them.

Toggle, expression and labeled cover detail need the raw per-test files (`coverage.dat`, or `coverage.json` for xezim). Without them the model falls back to LCOV and holds only unnamed line and branch data.

## Skip the model when nothing will read it

Per-test attribution grows with points times tests, and for a large toggle-instrumented suite it can dominate the run's output and post-dispatch time. `--coverage-model` on `test`, `randtest` and `regression` chooses how much to write:

- `full` (default): every point with per-test hit counts.
- `totals`: every point and hit count, without per-test attribution.
- `none`: no `coverage-model.json`; a model left by an earlier run is removed.

Console summaries, merges and the directory and source summaries are unchanged. Use `none` for a CI job that records the suite figure and discards its artefacts:

```bash
rb -M cov regression --coverage-merge --coverage-model none
```

`rb cov` and the hub `/cov` pane need a model. Under `totals` they show points and totals without attribution; under `none` they exit with an error.

## Query saved coverage with `rb cov`

Use `rb cov` after a run to find coverage totals and the files or points that need more tests. It reads the saved artefacts without changing them. Set `--cov-dir` to select a run. Otherwise it uses the newest `cov_dir/manifest.json` under the project root.

```bash
rb cov summary
rb cov summary --limit 0
rb cov summary --by-source
rb cov summary --cov-dir verif/blk/cov_dir
rb cov module blk
rb cov module blk --all
```

- `summary` reports run and test totals and the coldest files. `--limit 0` shows all files. `--by-source` shows the same files with source-point figures.
- `module` reports the points of exactly the named module, and `--all` includes hit points as well as misses. Module figures are per elaboration.

An unknown module exits 2 and lists close candidates. With `--machine`, both totals blocks are always present. `rb mcp` exposes the same data as `cov_summary` and `cov_module`, with no hub needed; see [The MCP server](graph.md#the-mcp-server).

## Inspect coverage in the hub

After a run saves a coverage model, start the hub and open the coverage pane at `/cov`.

```bash
rb hub start --serve-viewer
```

The pane shows totals, ranked files, source annotations, points, and per-test attribution from the same model as `rb cov`. The default figures are per elaboration. Use the `figures` picker or `/cov?by=source` for source-point figures. Select a line to focus the source and schematic views, or a module to focus the graph. See [Coverage pane](hub.md#coverage-pane).

After `rb graph results`, the design graph also joins declared `covers:` relationships to observed coverage; see [Coverage on the graph](graph.md#coverage-on-the-graph).

## Troubleshooting

- Exit 2 with a configuration error after adding a coverage flag: no non-skipped test would produce raw coverage. Check that `-M cov` is set and at least one test runs. A selection of only skipped tests is not an error.
- `Coverage merge FAILED` or `FAIL` in the summary: see [Read a failed merge](#read-a-failed-merge).
- No HTML: set `use-lcov: true`, install `genhtml`, and do not use `--coverage-merge-info-process`.
- `Coverage source points: unavailable (no coverage model)`, or `rb cov` reporting `--coverage-model none`: the run wrote no model. Rerun with `--coverage-model full` or `totals`.
- `rb cov module` exits 2: the module is not recorded. Use one of the listed candidates.
