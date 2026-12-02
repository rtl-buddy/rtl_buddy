---
description: RTL Buddy runs Verilog and SystemVerilog simulation, regressions, formal verification, synthesis, place-and-route, sign-off, and power analysis from YAML.
---

# RTL Buddy

RTL Buddy gives an RTL project one command surface for simulation, regressions, synthesis, formal verification, physical design, coverage, and debug tooling. The project describes models, tests, and flows in YAML; RTL Buddy resolves filelists, runs the external tools, records artefacts, and reports results the same way for local, CI, and agent runs.

## Supported workflows

- Simulation and randomized testing with Verilator, Icarus Verilog, xezim, or VCS
- Multi-suite regressions with local, local-parallel, or Slurm dispatch
- Yosys synthesis and OpenROAD timing, place-and-route, and power analysis
- Sign-off with KLayout DRC, Magic DRC and Netgen LVS, up to a GDS a shuttle accepts
- SymbiYosys formal verification and mutation testing
- Verilator coverage collection, merge, query, and export
- Surfer waveform viewing and RTL hierarchy queries
- Verible linting, spec traceability, FPGA implementation, and AXI profiling
- Machine-readable output, a design knowledge graph, and an MCP server for agents

Each workflow needs its own external tools. See [Installation](install.md#external-tools-by-feature).

## Which release supports my workflow?

| Workflow | First tagged stable release |
| --- | --- |
| [Simulation and regressions](concepts/tests.md) | v2.1.4 |
| [Synthesis](concepts/synthesis.md) | v3.3.0 |
| [Place-and-route](concepts/pnr.md) | v4.0.0 |
| [Formal property verification](concepts/fpv.md) and [power analysis](concepts/power.md) | v4.0.1 |
| [Mutation testing](concepts/mut.md) | v5.2.0 |
| [FPGA implementation](concepts/fpga.md) | v6.13.0 |
| [Standalone physical sign-off](concepts/signoff.md) | v8.12.0 |

For configuration changes between major versions, see [Migrations](migrations.md).

## Start here

- [Tour](tour.md) — see the real output of every workflow on the template project before setting one up
- [Installation](install.md) — install RTL Buddy and the tools your workflow needs
- [Quick Start](quickstart.md) — run a test, regression, or synthesis entry in an existing project
- [Tape Out on wafer.space](wafer-space.md) — take a chip from RTL to a GDS that wafer.space's GF180MCU shuttle accepts
- [Root Config](concepts/root-config.md) — configure platforms and tools
- [Tests](concepts/tests.md) — define and run a verification suite

## Reference

- [CLI Reference](reference/cli.md) — commands and options
- [YAML Formats](reference/yaml.md) — configuration schemas
