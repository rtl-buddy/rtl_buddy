---
description: Configure and run mutation campaigns with FPV or simulation kill oracles, curated patch mutants, scoped files, budgets, and machine-readable reports.
---

# Mutation testing

Use `rb mut` to find gaps in your tests or formal properties. It runs your checks with small, deliberate changes to the design, such as changing an addition to a subtraction. Each changed design is a mutant. If your checks still pass, inspect that change to see what they missed.

Generated mutants need `rtl-buddy-xeno[verible,slang] >= 0.1.0`. Install it through the `mut` extra. If the engine is missing or incompatible, a run that uses `operators` exits with an installation hint. To supply your own changes, use [patch mutants](#add-curated-mutants) with `git`.

```bash
uv add "rtl_buddy[mut]"
```

## Configure a campaign

Create a `mut.yaml` for the set of changes and checks you want to run. The example mutates `alu.sv` and checks each change with a proof and two simulation tests.

```yaml
rtl-buddy-filetype: mut_config

model: demo_top
model_path: ../../design/demo_top/models.yaml
design_file: ../../design/demo_top/rtl/alu.sv

operators: [arith_flip, bit_op_flip, cond_negate, cond_const]

verify:
  fpv_config: ../../fpv/demo/fpv.yaml
  verification: demo_fpv_alu_safety
  test_config: ../../verif/demo/tests.yaml
  tests: [alu_smoke, alu_random]
  assertions: true

budget:
  max_mutants: 100
  per_file_cap: null
  time_budget_minutes: null
  schedule: sequential

scope:
  include: []
  exclude: []
```

`design_file` is the baseline target and must be inside the directory containing `models.yaml`. RTL Buddy runs the baseline through your configured checks and evaluates each mutant in its own copy of that model tree. See [YAML formats](../reference/yaml.md) for the full schema.

## Choose kill oracles

An oracle is a test or a proof that can detect a change. Configure at least one under `verify`. If either of your configured checks detects a change, the report calls that mutant `KILLED`.

| Oracle | Required fields | A mutant is killed when |
|---|---|---|
| FPV | `fpv_config`, `verification` | The named baseline PASS becomes FAIL |
| Simulation | `test_config`; optional `tests`, `assertions` | A selected test fails or an SVA assertion fires |

Simulation enables Verilator assertions by default; see [Assertion-based verification](abv-simulation.md).

## Choose operators

| Operator | Mutation |
|---|---|
| `arith_flip` | Flip an arithmetic operator |
| `bit_op_flip` | Flip a bitwise or logical operator |
| `cond_negate` | Negate a condition |
| `cond_const` | Replace a condition with a constant |
| `assign_drop` | Drop an assignment |
| `port_binding_swap` | Swap two port bindings |

An operator the installed engine does not support is fatal. `operators` may be empty or omitted when `mutants` is set; a campaign with neither is fatal.

## Add curated mutants

`mutants` lists hand-written faults the operators cannot express, such as a flipped product bit or an off-by-one index. Each entry is a unified diff, scored like a generated mutant: in its own copy of the model tree, against the same baseline and kill oracles, with one entry in the report.

```yaml
operators: []
mutants:
  - name: alu_prod_bit2
    patch: mutants/alu_prod_bit2.patch
  - name: alu_lane_swap
    patch: mutants/alu_lane_swap.patch
    strip: 1
```

- `patch` is relative to `mut.yaml`; a missing file is fatal at load.
- Paths inside the diff are relative to the model directory, the one containing `models.yaml`. `strip` (default 1) removes leading path components, as `git apply -p<strip>`; the default matches the `a/` and `b/` prefixes of `git diff`. Make a patch from the model directory with `git diff --relative`.
- The diff is applied with `git apply`. A diff that no longer applies, for example after an RTL edit moved its context, makes the mutant `ERRORED`, with git's message in the mutation column and a `mut_runner.user_mutant_not_applied` warning. A diff that would write outside the model tree also errors.
- `name` must be unique and contain only letters, digits, underscore, dot or hyphen. The mutant id is `user_<name>` and its operator is `user`.
- User mutants run after the baseline and before generated mutants. The budget and `per_file` counts cover generated mutants only; `scope` needs a non-empty `operators`.

## Scope a hierarchical campaign

An empty `scope` mutates only `design_file` and does not need `rtl-buddy-view`. A non-empty `include` or `exclude` resolves files through the hierarchy graph, so `rtl-buddy-view` must be on `PATH`.

- Patterns are case-sensitive `fnmatch` shell globs. `**` is not recursive; spell out path segments.
- Patterns match both instance paths and source paths, including model-relative and absolute source paths.
- An empty `include` selects all hierarchy files; matching `exclude` entries remove files. A scope that selects no files is fatal.
- Mutation is file-based: a module instantiated several times is mutated once, in its source file.
- `schedule: sequential` processes scoped files in sorted order; `round_robin` interleaves them.
- `per_file_cap` limits each file and `max_mutants` limits the campaign. `design_file` stays the baseline target.

## Run and score

From the directory containing `mut.yaml`, use `list` to see candidate changes. To run the checks, use `run` with that file or point `-c` to it from another directory. Open the resulting `mut_report.json` to see which checks caught each change.

```bash
rb mut list
rb mut list -c mut/demo/mut.yaml
rb mut run -c mut/demo/mut.yaml
rb mut score mut/demo/artefacts/mut/demo_top/mut_report.json
```

- `list` shows candidate sites for `operators` without mutating. User mutants have no sites.
- `run` uses the `debug` builder mode by default, evaluates the baseline and the mutants, then writes the report.
- `score` recomputes the score from an existing report without rerunning verification.

Paths and artefacts anchor to the selected `mut.yaml`, not the shell directory; see [Execution Context](execution-context.md).

## Interpret results

Check that the unmodified design passed every configured check. Look for `fpv=PASS`, `sim=PASS`, or both in the baseline result. A campaign warns and continues when a baseline does not pass. Fix that baseline before interpreting the score.

Start with `SURVIVED` rows. These are changes your checks missed. Each mutant has one outcome.

- `KILLED`: an oracle caught the change.
- `SURVIVED`: every oracle passed.
- `ERRORED`: the mutant did not elaborate or compile, or the proof ended without a verdict (an sby error, a timeout, or an `UNKNOWN` other than a failed induction step). It is excluded from scoring.

```text
mutation score = killed / (killed + survived)
```

The score is `n/a` when nothing is scorable. Surviving mutants whose operator predicted observable signal changes are also reported as predicted-observable misses.

The report is `<mut.yaml dir>/artefacts/mut/<campaign>/mut_report.json`, with the baseline verdict, totals, score, and each mutant's operator, outcome, verdict, diff summary and predicted signals. A user mutant's `file` lists the model-relative files its diff touched. Under `--machine`, `mut list` returns `sites`; `mut run` and `mut score` return `report`.

## Exit codes

- `mut run` exits 0 when any result is scorable and 1 when the score is `n/a`. It does not gate on a score threshold.
- `mut list` and `mut score` exit 0 on success.
- Configuration, engine and report errors are fatal.
