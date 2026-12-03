---
description: Check external-tool availability and versions, diagnose blocked subcommands, and gate CI with rb tool-check.
---

# Tool dependency check

Before you start a workflow, use `rb tool-check` to see whether RTL Buddy can find the tools it needs. Run it from your project to include the tool paths and version pins in `root_config.yaml`. You can also run it on its own to check the built-in requirements.

## Check the environment

To check whether you’re ready to run formal verification, run this from the project.

```bash
rb tool-check --required-for fpv
```

Exit 0 means the declared tools for `fpv` are ready. If the check exits 2, look for the missing or incompatible tools under **Subcommand readiness**. Run `rb tool-check --explain sby`, replacing `sby` with the tool named in the report, for its detected location, version, and installation hints.

Run `rb tool-check` for the full report. Under **Tools**, look for the detected path, version, minimum version, and status. A status of `missing` means the tool wasn’t found. `outdated` and `unsupported` mean the version falls outside the supported range, as with pyslang 12 and later. An optional tool can still block the commands that need it. For example, `rb elab` and `rb elab-regression` need pyslang.

Optional tools appear by default. Pass `--no-include-optional` to hide them. `--explain <tool>` also lists the commands that use the tool and accepts aliases such as `rtl-buddy-sch` for `rtl-buddy-view`. An unknown name exits 1.

Versions are cached per binary path and modification time. `--no-probe-versions` skips probing for a faster presence-only check; versions show as unknown.

## Optional binaries

A tool may list `Optional binaries (not required; not detected as this tool)` and describe what each adds to the workflow. These binaries leave the tool’s status unchanged. For example, a host with only `scontrol` still reports Slurm as `missing`.

Slurm's `scontrol` is the main case:

- Without it, dispatch cannot read the cluster's array limits. Set `cfg-dispatch.max-array-size` and, if the cluster caps tasks per array lower, `cfg-dispatch.max-array-tasks`.
- Without `scontrol update`, simulation jobs wait for the whole build job instead of starting as soon as their build finishes. The call runs on the compute node, so a passing check on the submit host does not prove it works there.

## In-process readers

The report ends with an `In-process readers` section:

```text
In-process readers
----------------------------------------------------------------------
  constraint reader: tcl (Tcl 9.0.3)
```

`constraint reader` is the backend that reads SDC/XDC files:

- `tcl`: a safe Tcl interpreter in a short-lived worker process.
- `tokenizer`: a word splitter used when no interpreter can start, typically a Python without `_tkinter`. It does not evaluate `$variables` or `[expr ...]`.

`RTL_BUDDY_CONSTRAINT_READER=tokenizer|tcl` pins the choice. See [How the SDC is read](synthesis.md#how-the-sdc-is-read).

## Gate scripts and CI

| Invocation | Exit | Meaning |
|---|---:|---|
| `rb tool-check` | 0 | Informational, regardless of tool state |
| `rb tool-check --strict` | 0 | All required tools are ready |
| `rb tool-check --strict` | 1 | A required tool is missing, outdated or unsupported |
| `rb tool-check --required-for <subcommand>` | 0 | That command's required tools are ready |
| `rb tool-check --required-for <subcommand>` | 2 | That command is blocked |

`--required-for` implies enforcement. Optional dependencies do not fail the global `--strict` check, but do fail a focused check for a command that requires them.

```bash
rb tool-check --required-for fpv --strict || {
  echo "rb fpv is not ready"
  exit 1
}
```

## Read the JSON payload

Agents should use `rb --machine tool-check`; `--format json` prints the same payload bare.

- The payload has `tools`, `subcommands` and `exit_code`. `exit_code` is the result an enforced run would give, even when the informational command exits 0.
- Each `tools` entry has `status`, `version`, `path`, `optional` and, when declared, `minimum_version`.
- When subcommands of one tool need different versions, the tool stays `ok` and the affected `subcommands` entry reports `outdated` with the missed minimum. `rtl-buddy-view` 0.3.0 is enough for `rb hier`, `rb hier-query` and `rb hub`, but `rb graph` needs 0.4.0.
- `rb --machine tool-check --explain <tool>` returns the human explanation, optional binaries included, in `instructions`. An unknown tool lists the known names and aliases.

## Apply project configuration

Inside a project, tool-check merges the built-in tool list with `root_config.yaml`:

- `cfg-verible` and the active `cfg-surfer` entry add preferred locations; `PATH` remains a fallback. Absolute paths work.
- `cfg-tools` overrides minimum versions. An entry qualified by platform applies only to that OS and beats an unqualified one.
- `cfg-fpv-tools[*].opts.solver-versions` sets solver versions. FPV runs require exact equality; tool-check shows a mismatch as `outdated`.
- Other `cfg-*-tools` blocks are not consulted, because each flow picks its entry at run time.

Without `root_config.yaml`, built-in locations and version floors apply. See [YAML formats](../reference/yaml.md#root_configyaml) and the [CLI reference](../reference/cli.md).

## Troubleshooting

| Symptom | Action |
|---|---|
| ``<tool> not found — run `rb tool-check --explain <tool>` for install instructions`` | Run the suggested command and install the tool |
| Tool `missing` although installed | Put it on `PATH`, or set its path in `root_config.yaml` (see [Apply project configuration](#apply-project-configuration)) |
| Tool `outdated` or `unsupported` | Install a version in the supported range, or adjust `cfg-tools` minimums |
| Command blocked by an optional tool | Install that tool, or do not run the command |
| `--explain` exits 1 | The tool name is unknown; use a name or alias from `rb tool-check` |
| `--required-for` exits 2 | The named command is blocked; read the readiness section |
| Slurm reports `missing` with only `scontrol` present | None of `sbatch`, `squeue`, `sacct` or `scancel` was found on `PATH`; install them, since `scontrol` alone is not detected as Slurm |
