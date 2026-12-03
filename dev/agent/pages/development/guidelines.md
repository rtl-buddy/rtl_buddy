---
description: Engineering contracts for rtl_buddy paths, artifacts, subprocesses, dependencies, logging, validation, and releases.
---

# Engineering Guidelines

Preserve these contracts in runtime and documentation changes. Treat an implementation mismatch as a bug or a documented exception.

## Public Contracts

CLI behavior, YAML loading, artifact layout, machine output, event names, and bundled-skill behavior are public interfaces. For intentional changes, update tests, docs, generated references, and downstream validation assets in the same PR.

## Quirks and Known Issues

Record surprising defaults, limitations, and workarounds in [Quirks & Known Issues](../known-issues.md). Give each quirk one H2 section that states the effect and the action to take.

## Tool Defaults

Give each underlying tool's commands the behaviour their users expect: the tool's own default, or the setting its reference flows commonly use (for OpenROAD, OpenROAD-flow-scripts). A knob that departs from both is unset or off by default, so a project chooses it. A default that departs from both works around a named tool bug, has its section in [Quirks & Known Issues](../known-issues.md), and has an issue that tracks dropping it once the supported tool versions fix the bug. A value rb derives from the project's own inputs is an input, not a default: ABC's delay target is the SDC's shortest clock period, as OpenROAD reads the same SDC.

## Execution Contexts

Use explicit contexts, never ambient `os.getcwd()`:

- `invocation_cwd`: the directory where the user ran `rb`. Use it to resolve relative CLI arguments before they become absolute.
- `command_root`: the directory containing the command's primary config file.
- `suite_dir`: the command root for per-suite flows such as `tests.yaml`, `synth.yaml`, `fpv.yaml`, `pnr.yaml`, `power.yaml`, and `fpga.yaml`.
- `artifact_dir`: the generated workspace for one command item, normally `suite_dir/artefacts/<name>`.

Config-driven commands use their primary config's directory as `command_root`. Managed outputs go below it, external tools run from their artifact directory, and explicit CLI paths resolve from `invocation_cwd`.

`--run-tag <name>` namespaces one invocation's artefact root to `<command_root>/artefacts/.runs/<name>/`. `test`, `randtest`, `regression`, `pnr`, `pnr-export`, `power`, the dispatch job commands, and `graph results` accept it.

- Every per-run path in the table below, and the command's `rtl_buddy.log`, moves below the tagged root.
- Shared builds (`artefacts/.shared-builds/`, keyed on the compile fingerprint) and `graph.json` are shared and never namespaced.
- Classify every new path builder under `artefacts/` as per-run or shared. Per-run paths go through `run_artifact_root()` or `test_artifact_dir(..., run_tag=...)`; shared paths do not.
- Without `--run-tag`, the flat layout is unchanged.

## Command Roots

Use these roots unless a command documents a narrower exception:

| Command | Command root | Artifact root | External tool CWD |
|---|---:|---:|---:|
| `test` | `dirname(tests.yaml)` | `<suite>/artefacts/<test>` | compile: `<artifact>`; sim: `<artifact>` |
| `randtest` | `dirname(tests.yaml)` | `<suite>/artefacts/<test>` | compile: `<artifact>`; sim: `<artifact>/run-NNNN` |
| `regression` | `dirname(regression.yaml)` | each suite's `<suite>/artefacts/<test>` | same as `test` per suite |
| `elab` | `dirname(models.yaml)` | `<model_root>/artefacts/elab/<model>/<base-or-profile>` | `<artifact>` |
| `elab-regression` | `dirname(elab_regression.yaml)` | each model's `artefacts/elab/<model>/<profile>` | each profile artifact |
| `wave --resim` | `dirname(tests.yaml)` | `<suite>/artefacts/<test>` | same as `test` |
| `synth` | `dirname(synth.yaml)` | `<suite>/artefacts/<synth>` | `<artifact>` |
| `fpv` | `dirname(fpv.yaml)` | `<suite>/artefacts/<fpv>` | `<artifact>` |
| `pnr` | `dirname(pnr.yaml)` | `<suite>/artefacts/<pnr>` | `<artifact>` |
| `power` | `dirname(power.yaml)` | `<suite>/artefacts/<power>` | `<artifact>` |
| `fpga` | `dirname(fpga.yaml)` | `<suite>/artefacts/<fpga>` | `<artifact>` |
| `fpga-regression` | `dirname(fpga.yaml)` | `<suite>/artefacts/<fpga>` | `<artifact>` |
| `hier --view dut` | `dirname(models.yaml)` | `<model_root>/artefacts/hier/<model>` | `<artifact>` |
| `hier --view tb` | `dirname(tests.yaml)` | `<suite>/artefacts/hier/<test-or-model>` | `<artifact>` |
| `axi-profile run` | `dirname(tests.yaml)` | `<suite>/artefacts/axi/<test>` | `<artifact>` |
| `axi-profile notebook` | `dirname(tests.yaml)` | `<suite>/artefacts/axi/<test>` | `<artifact>` |
| `axi-profile discover` | `dirname(models.yaml)` | `<model_root>/artefacts/axi/<model>` | `<artifact>` |
| `axi-profile gen-monitor` | `dirname(models.yaml)` | configured or explicit output; fallback artifact dir | `<artifact>` |
| `graph build` | project root | `<root>/artefacts/graph/` | viewer: `<model_root>/artefacts/hier/<model>` |
| `graph results` / query commands / `mcp` | project root | `<root>/artefacts/graph/` | none, except viewer-backed MCP tools |
| `filelist` | `dirname(models.yaml)` for config reads | explicit output path | no hidden tool CWD |
| `saif` | invocation CWD for explicit paths | explicit output path | no hidden tool CWD |
| `hub` | project root | `.rtl-buddy/...` | project root or `.rtl-buddy`, depending subcommand |
| `docs`, `skill` | no project execution context | none | none |

## Path Ownership

Resolve config-owned paths from the config file that owns them:

- `root_config.yaml` is discovered from the command root for config-driven commands.
- `regression.yaml` resolves listed suite configs relative to itself.
- `tests.yaml` resolves testbench filelists, hook script paths, and suite-local runtime assets relative to the suite directory.
- `models.yaml` resolves model filelist entries relative to the `models.yaml` file that defined them.
- `models.yaml` also owns elaboration profile sources, include directories, and output artifacts; profiles never carry another model path.
- `elab_regression.yaml` resolves its explicit `model-configs` relative to the manifest.
- `synth.yaml`, `fpv.yaml`, `pnr.yaml`, `power.yaml`, and `fpga.yaml` resolve their own fields relative to their config directory.

Pass absolute paths to external tools unless a value is intentionally artifact-relative.

## Artifact Layout

Write generated outputs under `artefacts/<name>/`, or `artefacts/.runs/<tag>/<name>/` under `--run-tag`. Keep compile outputs (`run.f`, `compile.log`, builder output) in the test root and randomized simulation output in `run-NNNN/`. Latest-run symlinks are conveniences, not durable storage.

A reserved directory under `artefacts/` is dot-prefixed (`.shared-builds`, `.dispatch`, `.runs`) so it can never collide with a run named after it and so every scan that classifies directories by name keeps skipping it.

Every run writes `result.json` beside its durable output. A tagged run's envelope also carries `run_tag`; an untagged run's does not, so its bytes are unchanged. Consumers use this envelope, not log parsing, for verdicts. Envelope writes are best-effort and must not turn a passing run into a failure. A dispatched simulation job also writes its envelope to `<test>/dispatch/result-<tag>.json`, which the head collects. A run with no simulation job (in-process, or `-E comp` under dispatch) writes only `result.json`, so a consumer that reads both takes the newer as the run's record, as `rb graph results` does.

## Subprocesses

Pass an explicit `cwd` to every external tool. Use the artifact directory unless the command documents another location. Use `run_managed_process()` for long-running tools; reserve `subprocess.run()` for short probes and helpers.

## Dependencies

Required Python dependencies install with RTL Buddy. Integrated tools are chosen by a workflow. Projects select pluggable tools through a supported interface. Curated pluggable tools also have tool-specific handling. Keep required Python dependencies minimal and use optional tools for feature-specific functionality.

For every external tool, update `docs/install.md`, `src/rtl_buddy/tool_manifest.py`, and `tests/test_tool_manifest.py` together. Keep `used_by`, optional status, minimum version, detector, install hint, and notes aligned. Document:

- the command or feature that needs it;
- whether it is integrated, pluggable, or pluggable curated;
- any required version or fork;
- optional sub-dependencies such as coverage, rendering, or notebook extras;
- the concept page that explains build or setup details.
- the `rb tool-check --explain <tool>` recovery hint.

Update [Tool Dependency Check](../concepts/tool-check.md) when manifest behavior changes.

## Logging

Send runtime events through `log_event()` in `logging_utils.py`; do not call `logger.info()` directly. Human mode renders readable text and machine mode writes JSON Lines.

When adding events:

- Use dotted names such as `compile.start`, `sim.timeout`, or `suite_config.load_failed`.
- Include structured fields that are stable and useful for agents.
- Add a dedicated human-message case for WARNING or ERROR events.
- Use `log_console_event()` only for default-verbosity liveness signals and for output that belongs on stdout, such as captured hook `print()` calls.
- Keep DEBUG and INFO events concise enough for machine logs.

## Error Handling

Fatal config and environment errors should log at ERROR and raise `FatalRtlBuddyError`.
The top-level command exits with code 2.

Convert recoverable per-item failures into structured results. Use `FilelistError` for filelist failures caught by `TestRunner`, and return setup-failure strings from sweep or preproc failures so the suite records `SetupFailResults`.

## Validation And Follow-Through

Let validation scale with risk:

- Docs-only edits: run the frontmatter check and `npm run build`.
- CLI help changes: regenerate `docs/reference/cli.md` and run the generated-reference check.
- Path, artifact, or subprocess changes: add focused tests proving roots, generated paths, and subprocess `cwd`.
- Shared command-dispatch or config-loader changes: run the affected test module subset, then broaden if the change crosses command families.

Report skipped checks and the reason. Complete the applicable follow-through:

1. If CLI command names, flags, help text, or output behavior changed, regenerate `docs/reference/cli.md` with `uv run python scripts/gen_cli_reference.py`.
2. If a feature, command, optional extra, or external tool dependency changed, update `docs/install.md`.
3. If an external tool dependency changed, update `src/rtl_buddy/tool_manifest.py`, `tests/test_tool_manifest.py`, and `docs/concepts/tool-check.md` when tool-check behavior or coverage changes.
4. If docs changed, keep frontmatter valid and run the docs build. See [Documentation Guidelines](docs.md).
5. If behavior, YAML schema, version expectations, or validation workflows changed, update user docs and the bundled skill if agents rely on the behavior.
6. If release or packaging behavior changed, verify wheel inclusion rules and update downstream integrations after release.
7. Record new non-conventional behavior in `docs/known-issues.md`.
8. For `version/major`, add a complete `## vN to vM` section to `docs/migrations.md`.

## Test Design

Each test protects an observable contract or failure mode. Use the lowest layer that proves it, with representative integration tests for CLI, process, tool and protocol boundaries. Keep distinct inputs and failures separate; give parameter cases readable IDs.

Combine related result, artifact and event assertions after the same expensive action. Share immutable inputs or completed outputs through small domain support modules; keep mutable applications, environments, projects and servers isolated. Do not import helpers from collected test modules when adding shared support.

Failure-path tests must prove that the injected failure occurred. Assert exact verdicts, structured payloads and expected outputs; negative assertions must also establish that required output exists. Fakes reject unexpected calls and replace the boundary production actually uses.

Collection performs no external capability subprocesses. Tests control package and tool availability, relevant environment variables and project roots, including ancestor repository markers. Probe optional tools only in fixtures used by their integration tests; retain those integration checks and report their skips.

Bound subprocesses, pipe and socket reads, and thread joins. Clean up children and transports even when an assertion fails. Use events or pipes for ordering and fake clocks for polling arithmetic. Preserve real process, locking, cancellation and compatibility tests where the boundary itself is the contract.

Before deleting a case, identify its retained assertions and compare affected line and branch coverage. Identical execution paths alone do not establish equivalent assertions. Validate important failure-path replacements with a deliberately bad result or fault. Parametrization reduces boilerplate, not the number of executed cases.

Measure collection, setup and calls separately with the same interpreter and tool profile. Compare runtime without coverage instrumentation; keep coverage enabled in CI, including Python subprocesses. Large fixtures and wall-clock assertions need a specific scaling, boundary or resource contract. See [Environment Setup](setup.md#tests) for focused, timing and coverage commands.

## Bundled Skills

The bundled skill family ships from `src/rtl_buddy/skill/`; there is no separate source repository. Keep the primary skill focused on feature routing and each specialist on non-obvious topic guidance. Every member must stay below 8 KiB and link to local docs instead of copying reference material.

Project installs are overrides; user scope remains the default.

## Issue Triage

Set these GitHub fields on every issue:

- **Type** — the org-level Issue Type: `Bug`, `Feature`, or `Docs`. Set once on every issue.
- **Priority** — the org-level Issue Field: `Urgent`, `High`, `Medium`, or `Low`. Reflects how soon the work should land, not how big it is.
- **Effort** — the org-level Issue Field: `High`, `Medium`, or `Low`. Optional; fill it in when the answer is non-obvious.

Type, Priority, and Effort are fields, not labels. Apply one preferred `area/*` label when possible. Edit the shared taxonomy in `.github/labels.json` and run `.github/sync-labels.sh`; do not create labels by hand.

| Label | Covers |
|---|---|
| `area/test` | `test`, `randtest`, `regression`, and the compile/sim runner pipeline |
| `area/wave` | waveform viewing and integration (surfer, WCP) |
| `area/fpv` | formal property verification (`rb fpv`, sby plus commercial backends) |
| `area/abv` | assertion-based verification (SVA, properties) in sim |
| `area/mut` | mutation testing (`rb mut`) |
| `area/pd` | ASIC physical design: `synth`, `pnr`, `power` |
| `area/fpga` | FPGA implementation flow (`rb fpga`, Vivado + open backends) and FPGA-specific checks |
| `area/hier` | `hier` viewer and `rtl-buddy-view` integration |
| `area/axi-profile` | `axi-profile` discover, run, notebook, and monitor generation |
| `area/hub` | the hub server, marimo integration, hub event plumbing |
| `area/skill` | the bundled agent skill and `skill install` |
| `area/workflow` | spec-driven / end-to-end workflow orchestration |
| `area/config` | `root_config.yaml`, suite YAML loading, `filelist`, and model resolution |
| `area/tooling` | `tool-check`, `tool_manifest.py`, and external-tool integration |
| `area/infra` | CI workflows, packaging, release mechanics, dependencies, machine-mode logging, and the rtl-buddy CLI |

Use `discussion` for scope or design conversations. Reserve `version/*` labels for PRs.

## Pull Requests

Put `Closes #NN` in the PR description, one line per issue. Titles and ranges do not autoclose issues.

## Milestones

Use theme-named milestones for multi-issue efforts, not single issues or releases. Open one after the first issues are scoped; close it when the work finishes and move remaining work to a follow-up milestone.

## Releases

Merge stable releases to `main` with one `version/patch`, `version/minor`, or `version/major` label. Cut prereleases from feature branches by workflow dispatch. Do not merge a prerelease branch to release it or push a downstream pin before the PyPI release exists.

A `version/major` PR must add one `## vN to vM` section to `docs/migrations.md` covering every moved output, changed default, removed or renamed field, and downstream contract change.
