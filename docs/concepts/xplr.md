---
description: Record, compare, reproduce, and prune design-space experiments with the `rb xplr` ledger.
---

# Design-Space Exploration (`rb xplr`)

Use `rb xplr` to compare design changes and recover the settings behind a result. For example, you can compare timing and resource use for several FIFO depths. You choose each change and run the tool that measures it. RTL Buddy records the settings, Git revision and results so you or an agent can pick up the experiment later.

## Run the experiment lifecycle

From the project directory, save a [manifest](#declare-an-experiment) that describes the change to try. Register it, run your evaluation, then save the measurements as an [outcome](#attach-an-outcome). Use the ID returned by `register` in place of `exp-0001` below. If your project has no Git root, provide `source.git_sha` in the manifest. To try this without EDA tools, start with the [mock flow](#test-a-policy-with-the-mock-flow).

```bash
rb --machine xplr register --json manifest.json
# Run rb synth, rb fpga, a vendor flow, or another evaluator.
rb --machine xplr attach-outcome exp-0001 --json outcome.json
rb --machine xplr show exp-0001
```

- `register` allocates an `exp-NNNN` ID, pins the source, records the changes and sets `outcome.status: pending`.
- After `attach-outcome`, `show` reports the saved `success` or `failed` status and the measurements you supplied. Replacing an attached outcome needs `--force`.
- Use `failed` only when the flow did not complete. A completed but infeasible point is `success` with `routed: false`, which keeps it off the Pareto frontier and preserves its measurements.
- Records live at `<project root>/artefacts/xplr/<id>/record.json` whatever directory you run from. Ledger writes have their own lock and do not contend with suite artefact locks.

## Declare an experiment

List the settings you changed in `knobs`. Save the full set of settings in `config_snapshot` so you can reproduce the result. If you started from another experiment, name it as `parent`. For a first experiment, omit `parent` and start from your design's current settings.

```json
{
  "parent": "exp-0002",
  "hypothesis": "Reducing FIFO depth should improve delay without increasing LUT use.",
  "knobs": [
    {
      "name": "fifo_depth",
      "from": 6,
      "to": 2,
      "layer": "flow",
      "rationale": "The previous unroll change exhausted the source-level delay improvement."
    }
  ],
  "config_snapshot": {
    "fifo_depth": 2,
    "unroll_factor": 1,
    "place.directive": "default"
  },
  "provenance": {
    "tools": [{"name": "vivado", "version": "2022.1"}],
    "agent": "timing-search"
  }
}
```

Write a hypothesis you can check against the measured result. Tie each knob's rationale to an earlier result or observation. Knob values are JSON scalars, and the optional `layer` is `source`, `flow` or `impl`.

## Pin the source revision

A `source.git_sha` in the manifest is recorded verbatim. Otherwise `cfg-xplr.commit-mode` decides:

- `auto` records `HEAD` when the configured source scope is clean. If it is dirty, xplr snapshots the scope onto an `exp/<id>` branch without changing the working tree.
- `self-managed` rejects an uncommitted source scope.

`source.diff_from` defaults to the parent's pinned revision; `--baseline <ref>` overrides it.

The ledger directory, the xplr worktree root and `rtl_buddy.log` are excluded from the dirtiness check and from snapshots. Agent scratch files are not, so keep `artefacts/`, logs, worktrees and temporary manifests gitignored. `register` warns when the ledger or log is inside a repository but not ignored.

## Attach an outcome

The outcome gives terminal status, metrics, their directions and units, and artefact paths:

```json
{
  "status": "success",
  "metrics": {
    "routed": true,
    "wns_ns": -0.21,
    "lut_pct": 71.4,
    "wall_clock_s": 900
  },
  "metric_meta": {
    "wns_ns": {"direction": "max", "unit": "ns"},
    "lut_pct": {"direction": "min", "unit": "%"}
  },
  "artifacts": ["post_route.dcp", "timing_summary.rpt"]
}
```

Metrics are numbers or booleans. Give each number you want to optimize a direction in `metric_meta`. In the example, higher slack is better, so `wns_ns` uses `max`. Lower LUT utilization is better, so `lut_pct` uses `min`. The frontier compares only numeric metrics with a direction. Other metrics remain in the record for reporting and comparison.

## Read the ledger

Use machine mode so each result is one stable JSON envelope:

```bash
rb --machine xplr list
rb --machine xplr show exp-0003
rb --machine xplr frontier
rb --machine xplr diff exp-0002 exp-0003
rb --machine xplr knob-effect fifo_depth
```

- `list` returns compact experiment summaries.
- `show` returns the complete record, including the reproducible `config_snapshot`.
- `frontier` shows which feasible experiments are worth comparing. On the Pareto frontier, no other experiment is at least as good on every selected metric and better on at least one. The output also lists dominated, infeasible and excluded experiments. Use `--metrics name:min,...` to override directions or `--prefer` to sort the frontier without dropping points.
- `diff` compares knob manifests, direction-aware outcome deltas and pinned Git revisions. `--patch` adds the source diff.
- `knob-effect` reports every declared change to one knob with its metric delta from the parent. An unknown knob returns an empty list plus known names and suggestions.

An empty frontier with a populated `excluded` list usually means the successful experiments lack directed metrics. Fix `metric_meta` before drawing conclusions.

## Use the exploration loop

Pick a candidate with `frontier` and recover its configuration with `show`. Use `knob-effect` before retrying a change and `diff` to compare related experiments. Apply one change you can evaluate and [record the result](#run-the-experiment-lifecycle) so another reader can continue.

## Materialize revisions and reclaim disk

Every pinned experiment can be recreated as a detached worktree:

```bash
rb xplr materialize exp-0003
rb xplr release exp-0003
rb xplr gc --dry-run
rb xplr gc --policy keep-frontier --target-gb 40
```

- `materialize` is idempotent and defaults to `artefacts/xplr/worktrees/<id>`.
- `release` removes that worktree and keeps the source branch and the record.
- `gc` always keeps `record.json`. The default `keep-frontier` policy also protects frontier members, their direct lineage and non-terminal experiments, and removes eligible worktrees and listed outcome artefacts oldest-first until usage is below the target.
- `register` runs the configured policy automatically above the high watermark, and blocks only when a hard-cap overrun cannot be reclaimed.

## Test a policy with the mock flow

To try a complete experiment without EDA tools, run the synthetic benchmark from a test project. `--register` saves the measurement as an experiment, and `score` compares the recorded results against the benchmark's known answer.

```bash
rb --machine xplr mock info --scenario zdt1
rb --machine xplr mock run --scenario zdt1 --register
rb --machine xplr mock score --scenario zdt1
```

- `mock info` returns knob domains, costs, infeasible combinations and the analytic ground truth.
- `mock run` deterministically evaluates a knob vector. `--noise` adds seeded objective noise. `--register` records the experiment and outcome together; without it, pass the payload's `outcome` to `attach-outcome`.
- Scenarios: `rastrigin` (single-objective WNS maximization) and `zdt1` (LUT/delay minimization).
- `mock score` reports regret for one objective, or hypervolume and distance-to-front for several.
- Outside a Git repository, `--register` needs `--source-sha` and optionally `--source-branch`.

## Configure xplr

Set source pinning and storage policy in the optional [`cfg-xplr` block](../reference/yaml.md#xplr-experiment-storage). `rb xplr` needs only a `root_config.yaml` or a Git root. To run from somewhere else, pass the project directory:

```bash
rb xplr --root /path/to/project frontier
```

See the [CLI reference](../reference/cli.md) for the full command surface.

## Record and machine contracts

Use `schema_version` and the bundled `rtl_buddy/xplr/xplr-experiment-1.0.json` schema when reading `record.json` from automation. Breaking changes to the record require a schema-version change.

`rb --machine xplr ...` prints one [machine envelope](../agents.md#machine-mode). Exit 0 means success. Exit 2 reports invalid inputs in `payload.error`, including unknown keys and schema errors. Minor releases may add optional payload keys.
