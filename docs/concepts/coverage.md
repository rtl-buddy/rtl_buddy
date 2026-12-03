---
description: Run the template's coverage example, find what your tests missed, and configure, merge, or export coverage for your own project.
---

# Coverage

Coverage shows what your tests exercised, such as which branches they took or which signals changed value. Use the report to find parts of the design that need another test.

## Measure coverage on the template

Start from the root of the project created in [Quick Start](../quickstart.md). Use Verilator 5.054 or newer because the template's `cov` mode uses `--coverage-branch`. This command runs four arithmetic and logic unit (ALU) tests and reads the saved coverage report.

```bash
(
  cd verif/demo_tiny_alu &&
    uv run rb -M cov test basic ops_sweep flags random &&
    uv run rb cov summary
)
```

In the example report, compare the `Line` column for the whole run and for the ALU file. The `run` row includes the testbench and its shared code. The ALU itself hits all 10 of its line coverage points in this run. See [the coverage example in the Features Tour](../tour.md#measure-coverage).

| Table | Row | Line |
| --- | --- | --- |
| Coverage — Totals | `run` | 41/55 (75%) |
| Coverage — Coldest Files | `design/demo_tiny_alu/demo_tiny_alu.sv` | 10/10 (100%) |

If the tests fail before the report appears, open `verif/demo_tiny_alu/rtl_buddy.log` for the first error.

## Query saved coverage with `rb cov`

Start with the files with the lowest coverage in `rb cov summary`. Use `rb cov module` to see the missed points in one module. For the template example, run `uv run rb cov module demo_tiny_alu --all` from `verif/demo_tiny_alu` to include the points the tests hit.

`rb cov` reads the saved artefacts without changing them. Set `--cov-dir` to select a run. Otherwise it uses the newest `cov_dir/manifest.json` under the project root. Replace `blk` and `verif/blk/cov_dir` in the examples with your module name and coverage directory.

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

Both figures use the same unit at every scope, from a single test or file to the full run. Verilator counts a line point for each block of code. An `if` arm and its `else` on one source line therefore count as two points. The per-elaboration line count equals the number of `t=line` records in the merged `coverage.dat`. `rb cov summary` shows both figures, and `--by-source` shows the coldest files' source-point figures in the same order. `--coverage-dir-summary` reports source points.

Source points come from the coverage model. A run with only LCOV fallback records no module, so its two figures are equal. If the run produced no model, the summary prints `Coverage source points: unavailable (no coverage model)`.

## Inspect coverage in the hub

After a run saves a coverage model, start the hub and open the coverage pane at `/cov`.

```bash
rb hub start --serve-viewer
```

The pane shows totals, ranked files, source annotations, points, and per-test attribution from the same model as `rb cov`. The default figures are per elaboration. Use the `figures` picker or `/cov?by=source` for source-point figures. Select a line to focus the source and schematic views, or a module to focus the graph. See [Coverage pane](hub.md#coverage-pane).

After `rb graph results`, the design graph also joins declared `covers:` relationships to observed coverage; see [Coverage on the graph](graph.md#coverage-on-the-graph).

## Inspect cover-property hits

To read hits on labeled cover properties in a script, run the tests with `--machine`. For Verilator and xezim, the output lists each labeled user cover point as `{name, file, line, module, hits}` on the test result and in the run-level aggregate. The data comes from the per-test `coverage.dat` or xezim `coverage.json`, so you can get it without merging. RTL Buddy combines hits across tests by file, line, name and module. The same included property compiled into different modules keeps separate counts.

Other simulator families omit the field. Omitted means not collected, not zero coverage.

## Enable coverage

In your own project, add a `cov` mode to the Verilator builder in `root_config.yaml`. The mode adds coverage counters to the simulation build. Add a `cfg-coverage` entry whose `name` matches the simulator family. The example also sets `use-lcov: true` for LCOV output and [HTML export](#merge-and-export-results).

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

From the directory containing `tests.yaml`, run `rb -M cov test basic`. To collect coverage across suites, run `rb -M cov regression` from the project root. Coverage follows the builder selected for the project or specified with `--builder`. See [Collect coverage](simulators.md#collect-coverage).

`--coverage` turns on every kind of Verilator coverage. If you select the kinds one by one, include each metric you expect to report.

- With Verilator 5.054 or newer, add `--coverage-branch` to count `if`/`else` and `?:` branch points. Without it, branch points are missing from `rb cov` and the coverage model. `--coverage-line` counts the two `if` and `else` blocks as line points, and the LCOV branch figure counts only lines with multiple points.
- Verilator 5.052 and earlier include branch points in `--coverage-line` and reject `--coverage-branch`.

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

Merge coverage to create a combined database for the selected tests, for example when you want to share a regression's coverage as HTML or as a Coverview archive. Choose at most one merge mode. Without one, the raw coverage files stay per test and `rb cov` can still read the saved model.

| Flag | Processing | Outputs |
|---|---|---|
| `--coverage-merge` | Raw merge for summary and HTML; info-process for Coverview | Summary, HTML, Coverview |
| `--coverage-merge-raw` | Raw Verilator merge | Summary, HTML, Coverview |
| `--coverage-merge-info-process` | info-process only | Summary, Coverview; no HTML |

- For HTML, set `use-lcov: true` and install LCOV's `genhtml`. Open `coverage_merge.html` beside the regression manifest. Use `rb tool-check --explain lcov` if the tool is missing.
- For a Coverview archive, install `info-process` and compatible Coverview tooling. Configure packaging with `cfg-coverview`. See [YAML formats](../reference/yaml.md#root_configyaml).

```bash
rb -M cov regression --coverage-merge --coverage-html
rb -M cov regression --coverage-merge --coverage-coverview
rb -M cov regression --coverage-coverview --coverage-per-test
```

`rb randtest` takes the same flags and runs the same merge, model and manifest over its seeds. Each seed is one coverage test named like its artefact directory, `<test>/run-NNNN`, so per-test exports and attribution stay apart. `--coverage-per-test` is regression-only, because it packages one Coverview dataset per test across a regression's suites; `randtest` does not accept it. A replay (`-r`) runs the tail in-process over its one seed, rewriting `cov_dir/manifest.json` and `coverage-model.json` for that seed alone, and never checks for an earlier run's coverage job (see [Interrupted runs](dispatch.md#interrupted-runs-warn-cancel-adopt)).

```bash
rb -M cov randtest basic 50 --coverage-merge
```

For all merge and export options, see the [CLI reference](../reference/cli.md).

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

## Use saved coverage artefacts

Keep `<command root>/cov_dir/manifest.json` and `cov_dir/coverage-model.json` if you want to query a run later with `rb cov` or the hub. RTL Buddy writes the manifest even when you leave coverage per test. The model holds per-file, per-module, and per-point detail. You can control how much detail is saved with [`--coverage-model`](#skip-the-model-when-nothing-will-read-it).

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

For large raw merges, RTL Buddy runs the single-threaded `verilator_coverage` tool on consecutive groups of at least 16 databases in parallel. It saves the partial databases in a hidden directory under `cov_dir/` and merges them into the same result as a single merge. A local merge uses up to 8 of the host's CPUs, and a dispatched job uses its reservation. Each process needs roughly as much memory as one merge over all inputs. `merge-timeout` limits the whole merge.

A dispatched coverage tail that leaves no answer (refused submission, killed job, `max-wait` expiry) is reported as `Coverage tail FAILED` and `tail_failed` in machine output, with the job id and log. No model or manifest is written, every test result is, and the run exits 1. The previous run's `cov_dir/manifest.json` and `coverage-model.json` are removed before the job is submitted, so `rb cov summary`, the MCP coverage tools and the hub never present them as this run's.

## Troubleshooting

- Exit 2 with a configuration error after adding a coverage flag: no non-skipped test would produce raw coverage. Check that `-M cov` is set and at least one test runs. A selection of only skipped tests is not an error.
- `Coverage merge FAILED` or `FAIL` in the summary: see [Read a failed merge](#read-a-failed-merge).
- No HTML: set `use-lcov: true`, install `genhtml`, and do not use `--coverage-merge-info-process`.
- `Coverage source points: unavailable (no coverage model)`, or `rb cov` reporting `--coverage-model none`: the run wrote no model. Rerun with `--coverage-model full` or `totals`.
- `rb cov module` exits 2: the module is not recorded. Use one of the listed candidates.
