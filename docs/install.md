---
description: Install RTL Buddy with uv, verify it, and add the external tools required by each workflow.
---

# Installation

Add RTL Buddy to your own project. If you want to try a test first, the example project in [Quick Start](quickstart.md) already includes RTL Buddy.

## Install and verify

RTL Buddy needs Python 3.11 or newer. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run these commands in the directory containing your project's `pyproject.toml`. If your project does not have one yet, create it there with `uv init --bare --python 3.11`.

```bash
uv add rtl_buddy
uv run rb --version
```

The second command prints the installed version. When you add RTL Buddy, `uv` also installs the Python packages it needs.

## External tools by feature

Install the tools for the workflow you want to run first. To simulate a design, start with the simulator your project uses. The example in Quick Start uses Verilator.

To check whether RTL Buddy can find a tool and see its installation instructions, run `uv run rb tool-check --explain verilator`. Replace `verilator` with the name of the tool you want to check. See [Tool dependency check](concepts/tool-check.md).

| Workflow | Required tools | Notes |
| --- | --- | --- |
| `test`, `randtest`, `regression` | The simulator your project is configured to use (Verilator, Icarus Verilog, xezim, or VCS) | Add `lcov` for HTML coverage reports with Verilator or xezim. |
| `elab`, `elab-regression` | `rtl_buddy[elab]` | Run `uv add "rtl_buddy[elab]"`. Supports pyslang 10.x and 11.x. |
| Slurm dispatch | `sbatch`, `squeue`, and `scancel` | Use a Linux submit host and a shared filesystem. See [Slurm dispatch tools](#slurm-dispatch-tools) for `sacct` and `scontrol`. |
| `verible` | Verible | On macOS, run `brew tap chipsalliance/verible && brew install verible`. |
| `synth`, `synth-regression` | [rtl-buddy Yosys fork](https://github.com/rtl-buddy/yosys) | Add OpenROAD for `tool: openroad`. See [Synthesis](concepts/synthesis.md#install-the-tools). |
| `pnr`, `power` | OpenROAD 25Q1 or newer | KLayout is optional for P&R GDS and PNG output. |
| `signoff` | KLayout for `klayout-*` checks, Magic for `magic-drc`, Magic and Netgen for `lvs` | Install the tools for the checks you select. See [Sign-off](concepts/signoff.md#install-the-sign-off-tools). |
| `phys` | None | Reads the `phys-model.json` and `phys-manifest.json` written by `rb synth` and `rb power`. See [Physical Metrics](concepts/phys.md). |
| `fpv`, `fpv-regression` | SymbiYosys 0.40 or newer and at least one SMT solver | Yosys supports cone-of-influence analysis. Some project configurations also need yosys-slang. |
| `wave` | Surfer | Use the [rtl-buddy fork of Surfer](https://github.com/rtl-buddy/surfer/tree/rtl-buddy) to see live signal values in your editor. `rb nvim-install` needs Git and network access. |
| `hier`, `hier-query`, `hier-regression` | `uv tool install rtl-buddy-sch` | Add Graphviz to render DOT files, pyslang for the slang frontend, or `verible-verilog-kythe-extractor` for cross-reference queries. |
| `graph build` | `rtl-buddy-sch` | Add `rtl_buddy[graph-extract]` for optional extraction features. Query commands can read an existing graph. |
| `mcp` | `rtl_buddy[mcp]` | `uv add "rtl_buddy[mcp]"`. |
| `fpga` | Vivado, or Yosys + nextpnr-xilinx + prjxray for `tool: openxc7` | Missing optional FPGA tools produce `SKIP`. `out-of-context` runs need Vivado. |
| `release` | `verible-verilog-obfuscate` (Verible) and Synopsys VCS | VCS performs the IEEE-1735 encryption. Constraint rewriting needs a Python with `tkinter`. See [Customer releases](concepts/release.md). |
| `axi-profile` | `uv tool install rtl-buddy-axi-profiler` | Extras add Parquet and notebook support. |
| `mut` | `rtl_buddy[mut]` | Run `uv add "rtl_buddy[mut]"`. Add the tools for the simulation or formal checks you use to detect mutations. |
| Coverview packaging | Coverview and its `info-process` dependency | Install these when you want to export coverage to Coverview. |

## Slurm dispatch tools

To run tests in parallel on one machine, use `--dispatch local-parallel`. To send jobs to a Slurm cluster, use `--dispatch slurm` with `sbatch`, `squeue`, and `scancel` on the machine where you submit jobs. Add these tools if your cluster provides them.

- `sacct` supplies past job usage so RTL Buddy can suggest resource settings.
- `scontrol` tells RTL Buddy the cluster's job array limits. If RTL Buddy cannot read those limits, set `cfg-dispatch.max-array-size` and, if your cluster sets a lower limit on tasks per array, `cfg-dispatch.max-array-tasks`.

Make `scontrol` available to the build on the compute node as well. It lets each set of simulation jobs start when its build is ready. See [Parallel dispatch](concepts/dispatch.md#meet-the-slurm-requirements).

## Update RTL Buddy

To install the newest version allowed by your project's current version requirement, run this from the project directory.

```bash
uv sync --upgrade-package rtl_buddy
```

If your project pins RTL Buddy to an exact version, update that pin with `uv add` and the version you want. Commit the updated `uv.lock` and any changes to `pyproject.toml`. See [Migrations](migrations.md) for changes between major versions.

## Install a pre-release

To try a release candidate, give `uv add` its exact version. For example, this command requests version `2.3.0rc1`.

```bash
uv add "rtl_buddy==2.3.0rc1"
```

## Install the agent skills

The bundled skills guide Claude Code and Codex through RTL Buddy workflows and help them find the docs for the version they’re using. Run this command to make the skills available across your projects.

```bash
uv run rb skill install
```

If a project uses a different major version of RTL Buddy, run this from that project to install skills that match it.

```bash
uv run rb skill install --project
```

Run the skill installation command again after upgrading RTL Buddy. See [Agent Use](agents.md#bundled-agent-skills) for install locations and status checks.

## Dependency types

Contributors use these terms when deciding how to add support for an external tool or package.

- Required Python dependencies install with RTL Buddy.
- An integrated tool is chosen by the workflow.
- Pluggable tools can be selected by a project and use a supported interface.
- Curated pluggable tools also have tool-specific handling in RTL Buddy.
