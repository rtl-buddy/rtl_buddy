---
description: Find the files a run writes, resolve relative paths in YAML and on the command line, and keep concurrent runs in separate directories.
---

# Execution Context

Look for a test’s results and logs beside its `tests.yaml`, even if you start `rb` from another directory. Other flows use the same rule for their own configuration files. Give concurrent runs different tags so each writes to its own directory.

## Resolve command paths

For example, run `basic` from `repo/design/block` and point to its suite in `repo/verif/block`.

```bash
cd repo/design/block
rb test basic -c ../../verif/block/tests.yaml
```

Open `repo/verif/block/artefacts/basic/` for the test output and `repo/verif/block/rtl_buddy.log` for the suite log. Relative input and output paths on the command line start from your shell directory. For example, `rb filelist model out.f ...` writes `out.f` in `repo/design/block` when run there.

The path names in this guide identify those directories.

| Anchor | Meaning |
| --- | --- |
| `invocation_cwd` | The shell directory where you run `rb` |
| `command_root` | The directory containing the command's primary configuration, such as `tests.yaml` |
| `artifact_root` | `<command_root>/artefacts/`, or `<command_root>/artefacts/.runs/<tag>/` under `--run-tag` |

RTL Buddy uses the command root to place artefacts, build scratch files, and `rtl_buddy.log`.

## Find each command root

| Command | Command root | Artefact or tool directory |
| --- | --- | --- |
| `test`, `randtest`, `wave` | Directory containing `tests.yaml` | `artefacts/<test>[/run-NNNN]` |
| `regression` | Directory containing `regression.yaml` | Each suite's own artefact tree |
| `synth`, `fpv`, `pnr`, `power` | Directory containing that flow's YAML | `artefacts/<run>` |
| `mut` | Directory containing `mut.yaml` | `artefacts/mut/<campaign>` |
| `hier --view dut` | Directory containing `models.yaml` | `artefacts/hier/<model>` |
| `hier --view tb` | Directory containing `tests.yaml` | `artefacts/hier/<model>/tb/<testbench>` |
| `axi-profile run` | Directory containing `tests.yaml` | `artefacts/axi/<test>` |
| `axi-profile discover` | Directory containing `models.yaml` | `artefacts/axi/<model>` |
| `filelist`, `saif` | Config root for reads; shell CWD for explicit output | Explicit output path |
| `hub` | Project root | `.rtl-buddy/` |

External tools run inside the listed artefact directory. Look beside each suite’s config for its results and detailed log. A regression writes its final log and merged outputs beside `regression.yaml`.

## Resolve config paths

A relative path in YAML starts from the directory containing that YAML file. RTL Buddy uses absolute paths as written.

- Regression manifests resolve their suite and flow configs from the manifest directory.
- `tests.yaml` resolves testbench filelists, hook scripts and suite assets from the suite directory.
- `models.yaml` resolves model filelist entries from its own directory.
- `synth.yaml`, `fpv.yaml`, `pnr.yaml`, `power.yaml` and similar flow configs resolve their fields from their own directory.

## Write hook outputs safely

Build input paths from `suite_dir` and output paths from `artifact_dir`. Hooks run in the current process's working directory, which can be the suite directory when a worker runs `preproc`. The supplied paths work from either directory.

```python
out = os.path.join(artifact_dir, "gen.sv")
```

A configured `postproc` script is accepted but not executed; built-in post-processing decides results. See [Hook execution context](plugins.md#handle-hook-execution-context).

## Namespace concurrent runs

To run the same suite twice at once, give each run a different `--run-tag`. The tag puts its outputs under `artefacts/.runs/<tag>/`. The example runs one regression with each simulator. You can also give each P&R variant its own tag. [Concurrent P&R runs](pnr.md#run-several-pr-calls-at-once)

```bash
rb -B verilator regression --run-tag verilator &
rb -B icarus regression --run-tag icarus &
wait
rb graph results --run-tag verilator
rb graph results --run-tag icarus
```

See the [CLI reference](../reference/cli.md) for commands that accept `--run-tag`. [Run-tag caveats](../known-issues.md#--run-tag-covers-the-test-and-pr-flows-not-every-reader) apply when reading outputs from a tagged run.

| Path | Without `--run-tag` | With `--run-tag sim-a` |
| --- | --- | --- |
| Per-test artefacts | `<suite>/artefacts/<test>[/run-NNNN]` | `<suite>/artefacts/.runs/sim-a/<test>[/run-NNNN]` |
| Result envelope | `<suite>/artefacts/<test>/result.json` | `<suite>/artefacts/.runs/sim-a/<test>/result.json` |
| Tree lock | `<suite>/artefacts/.rtl-buddy.lock` | `<suite>/artefacts/.runs/sim-a/.rtl-buddy.lock` |
| Command log | `<command_root>/rtl_buddy.log` | `<suite>/artefacts/.runs/sim-a/rtl_buddy.log` |
| Dispatch head outputs | `<suite>/artefacts/.dispatch/` | `<suite>/artefacts/.runs/sim-a/.dispatch/` |
| Results overlay | `<root>/artefacts/graph/results-overlay.json` | `<root>/artefacts/.runs/sim-a/graph/results-overlay.json` |
| Shared builds | `<suite>/artefacts/.shared-builds/` | unchanged, shared across tags |
| `graph.json` | `<root>/artefacts/graph/graph.json` | unchanged, not per-run |

- A tag is one path segment of letters, digits, `.`, `_` and `-`, at most 64 characters. `.`, `..` and anything containing a path separator are rejected before any directory is created.
- Shared builds stay shared. The build key includes the toolchain executable, so two simulators get separate `obj_dir`s, and two tags compiling the same thing reuse one build.
- Under a tag the compile runs one directory deeper, so a relative path in a builder mode's `compile-time` opts names a different file. Write project files as `${RTL_BUDDY_PROJECT_ROOT}/design/waive.vlt`; see [Simulator builders](../reference/yaml.md#simulator-builders).

## Handle an artefact lock

Artefact writers lock their whole output tree with `<artifact_root>/.rtl-buddy.lock`. A second writer on the same host reports the holder and stops before touching the log. Wait for the holder or give each run its own [run tag](#namespace-concurrent-runs). Use your own coordination when launching from several hosts that share the same filesystem.

The lock releases when the process exits. The next run can reclaim a record for a dead process on the same host. For a record from another host, confirm that the writer has exited there before clearing it. The metadata file can stay between normal runs.

Read-only commands don't take the lock. `rb filelist`, `rb saif`, and `rb verible filelist -o` take it if you write their output inside the artefact tree. Tagged P&R runs may briefly lock a second tree while reading its inputs or running synthesis. [Concurrent P&R runs](pnr.md#run-several-pr-calls-at-once)

## Find the log

Read `<command_root>/rtl_buddy.log` for the most recent run. A regression puts test details in each suite's log and the final summary beside the regression manifest. With `--run-tag`, read the log under the tagged artefact root.

Logs are plain text by default and JSON Lines under `--machine`. Read-only and listing commands report to the console. See [which commands write a log](../agents.md#know-which-commands-write-a-log).
