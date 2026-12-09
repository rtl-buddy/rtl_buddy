## External tools by feature

Install the tools for the workflow you want to run first. To simulate a design, start with the simulator your project uses. The example in Quick Start uses Verilator.

To check whether RTL Buddy can find a tool and see its installation instructions, run `uv run rb tool-check --explain verilator`. Replace `verilator` with the name of the tool you want to check. See [Tool dependency check](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/tool-check/).

| Workflow | Required tools | Notes |
| --- | --- | --- |
| `test`, `randtest`, `regression` | The simulator your project is configured to use (Verilator, Icarus Verilog, xezim, or VCS) | Add `lcov` for HTML coverage reports with Verilator or xezim. |
| `elab`, `elab-regression` | `rtl_buddy[elab]` | Run `uv add "rtl_buddy[elab]"`. Supports pyslang 10.x and 11.x. |
| Slurm dispatch | `sbatch`, `squeue`, and `scancel` | Use a Linux submit host and a shared filesystem. See [Slurm dispatch tools](https://rtl-buddy.github.io/rtl_buddy/latest/install/#slurm-dispatch-tools) for `sacct` and `scontrol`. |
| `verible` | Verible | On macOS, run `brew tap chipsalliance/verible && brew install verible`. |
| `synth`, `synth-regression` | [rtl-buddy Yosys fork](https://github.com/rtl-buddy/yosys) | Add OpenROAD for `tool: openroad`. See [Synthesis](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/synthesis/#install-the-tools). |
| `pnr`, `power` | OpenROAD 25Q1 or newer | KLayout is optional for P&R GDS and PNG output. |
| `signoff` | KLayout for `klayout-*` checks, Magic for `magic-drc`, Magic and Netgen for `lvs` | Install the tools for the checks you select. See [Sign-off](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/signoff/#install-the-sign-off-tools). |
| `phys` | None | Reads the `phys-model.json` and `phys-manifest.json` written by `rb synth` and `rb power`. See [Physical Metrics](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/phys/). |
| `cdc`, `cdc-regression` | `uv add "rtl-buddy-cdc[slang]"` and the [rtl-buddy Yosys fork](https://github.com/rtl-buddy/yosys) | An analysis with a `blackbox` list also needs yosys-slang. See [Clock-domain crossing lint](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/cdc/#install-the-analyzer). |
| `fpv`, `fpv-regression` | SymbiYosys 0.40 or newer and at least one SMT solver | Yosys supports cone-of-influence analysis. Some project configurations also need yosys-slang. |
| `wave` | Surfer | Use the [rtl-buddy fork of Surfer](https://github.com/rtl-buddy/surfer/tree/rtl-buddy) to see live signal values in your editor. `rb nvim-install` needs Git and network access. |
| `hier`, `hier-query`, `hier-regression` | `uv tool install rtl-buddy-sch` | Add Graphviz to render DOT files, pyslang for the slang frontend, or `verible-verilog-kythe-extractor` for cross-reference queries. |
| `graph build` | `rtl-buddy-sch` | Add `rtl_buddy[graph-extract]` for optional extraction features. Query commands can read an existing graph. |
| `mcp` | `rtl_buddy[mcp]` | `uv add "rtl_buddy[mcp]"`. |
| `fpga` | Vivado, or Yosys + nextpnr-xilinx + prjxray for `tool: openxc7` | Missing optional FPGA tools produce `SKIP`. `out-of-context` runs need Vivado. |
| `release` | `verible-verilog-obfuscate` (Verible) and Synopsys VCS | VCS performs the IEEE-1735 encryption. Constraint rewriting needs a Python with `tkinter`. See [Customer releases](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/release/). |
| `axi-profile` | `uv tool install rtl-buddy-axi-profiler` | Extras add Parquet and notebook support. |
| `mut` | `rtl_buddy[mut]` | Run `uv add "rtl_buddy[mut]"`. Add the tools for the simulation or formal checks you use to detect mutations. |
| Coverview packaging | Coverview and its `info-process` dependency | Install these when you want to export coverage to Coverview. |
