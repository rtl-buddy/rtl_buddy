---
description: Follow an example design through simulation, regression, coverage, formal checks, synthesis, place-and-route, and power analysis, then see how sign-off checks a chip layout.
---

# Features Tour

Start with a test of a small arithmetic and logic unit (ALU), then see how RTL Buddy takes the same design through verification and layout. You can read the examples and their results here, or run the steps that interest you. To explore waveforms, schematics, and reports on screen, see [GUI Features](gui-features.md).

## Follow along

Install [uv](https://docs.astral.sh/uv/) and clone the [example project](https://github.com/rtl-buddy/rtl-buddy-project-template). You’ll need Verilator, Clang, and Make to run the first test. Each later example names the extra tools or results it uses.

```bash
git clone https://github.com/rtl-buddy/rtl-buddy-project-template
cd rtl-buddy-project-template
uv sync --locked --python 3.11
```

Run each example from the template root. Use `uv run rb tool-check` to see which external tools RTL Buddy can find. For example, `uv run rb tool-check --explain verilator` shows which version it found and gives installation hints. [Tools by workflow](install.md#external-tools-by-feature)

## Run one test

The `basic` test checks that the ALU gives the expected result for each operation. RTL Buddy reads the test from `tests.yaml`, builds the simulation, and reports the result.

```bash
uv run rb test basic -c verif/demo_tiny_alu/tests.yaml
```

Look for `PASS` beside `basic` in the results table. If it fails, start with the compile or simulation log in `verif/demo_tiny_alu/artefacts/basic/`. The same directory holds the trace you can open in the [waveform viewer](gui-features.md#look-at-the-waveform). [Tests](concepts/tests.md)

## Run a regression

A regression runs tests from several suites and puts their results in one table. This example runs the template’s basic checks. The `basic_sc` test also needs [a SystemC installation and Verilator with SystemC support](https://github.com/rtl-buddy/rtl-buddy-project-template/tree/main/verif/demo_tiny_alu_sc#prerequisites). Set `SYSTEMC_HOME` to that installation before you run the regression. Without it the run stops at `basic_sc` with a `could not resolve home` error and prints no results table.

```bash
uv run rb regression -c regression.yaml
```

Here are a few rows from the regression. `SKIP` means the test is outside the selected level. Add `-l 1000` to include the larger examples after setting up their tools. [Regressions](concepts/regressions.md)

| Suite | Test | Result |
| --- | --- | --- |
| `verif/ip_async_fifo/tests.yaml` | `smoke` | `PASS` |
| `verif/demo_tiny_alu/tests.yaml` | `basic` | `PASS` |
| `verif/demo_tiny_alu_sc/tests.yaml` | `basic_sc` | `PASS` |
| `verif/demo_tiny_alu_cocotb/tests.yaml` | `cocotb_random` | `SKIP` |

## Measure coverage

Coverage shows which parts of the design your tests exercised. The template’s `cov` mode uses Verilator 5.054 or newer to collect branch coverage.

```bash
(
  cd verif/demo_tiny_alu &&
    uv run rb -M cov test basic ops_sweep flags random &&
    uv run rb cov summary
)
```

Start with the line-coverage column. In this run the tests exercised all 10 lines in the ALU file. The 75% total includes testbench code, which is also measured. [Coverage](concepts/coverage.md)

| Scope | Lines exercised |
| --- | --- |
| All measured files | 41/55 (75%) |
| `demo_tiny_alu.sv` | 10/10 (100%) |

## Lint clock-domain crossings

The larger example puts the processor interface and the ALU on separate clocks. Use clock-domain crossing (CDC) lint to see where signals cross between those clocks and which crossings break the rules. The template installs the CDC checker when you sync the environment. One analysis, `demo_cdc_mem_macro_lint`, treats a memory as a blackbox and needs the template’s [Yosys slang plugin](https://github.com/rtl-buddy/rtl-buddy-project-template/tree/main/tools/yosys-slang). Without the plugin that row reports `FAIL` and the other four still run.

```bash
uv run rb cdc-regression -c lint/cdc/cdc_regression.yaml
```

The `demo_tiny_alu_subsys_lint` row reports eleven crossings, zero violations, and two findings suppressed by the project’s waivers. Open that run’s `cdc.json` to see where each crossing starts and ends. A [block diagram](gui-features.md#draw-the-hierarchy) shows the paths between the two clock domains. [Clock-domain crossing lint](concepts/cdc.md)

## Prove properties

Use formal verification to check rules such as whether a counter clears on reset. Install [the formal tools](concepts/fpv.md#install-the-formal-toolchain) and the template’s [Yosys slang plugin](https://github.com/rtl-buddy/rtl-buddy-project-template/tree/main/tools/yosys-slang) for these assertions. Set `RTL_BUDDY_SLANG_PLUGIN` to the built `slang.so`; without it `rb fpv` stops with a `frontend=slang requires` error.

```bash
(cd fpv/demo_abv/demo_abv_features && uv run rb fpv)
```

Both example runs report `PASS` in bounded model checking, which checks behavior up to the configured depth. One property is marked *vacuous* because the run never reached the condition that would trigger it. Review the assumptions and check whether you can reach that condition before relying on the result. When a run produces a counterexample, `rb wave-fpv` opens the trace. [Formal property verification](concepts/fpv.md#check-proof-quality)

## See what your checks catch

Mutation testing makes small changes to the design and checks whether your verification catches them. The template installs the mutation engine when you sync the environment. Reuse the formal tools from the previous example to see whether the counter’s properties catch each change.

```bash
(cd fpv/demo_abv/demo_abv_basic && uv run rb mut run)
```

The run caught 4 of the 9 scored changes, a mutation score of 44.4%. Three more changes break the counter's asynchronous reset, so the formal tools reject them before proving anything. The report marks them `ERRORED` and leaves them out of the score. Look at the surviving changes in `mut_report.json` to see what your checks missed. For example, `m0007_assign_drop` changed a signal the properties can observe and still went undetected. [Mutation testing](concepts/mut.md)

## Synthesize

Synthesis turns the RTL into a netlist made of logic cells. With [Yosys installed](concepts/synthesis.md#install-the-tools), download the Nangate45 library for the example, then build the netlist that the layout step will use.

```bash
./synth/demo_tiny_alu_subsys/download_pdk.sh
uv run rb synth demo_tiny_alu_subsys_synth_nangate45 -c synth/demo_tiny_alu_subsys/synth.yaml
```

The example run passed and reported 3,879 cells and 8,345.48 µm² of cell area. You can find the netlist and reports in `synth/demo_tiny_alu_subsys/artefacts/demo_tiny_alu_subsys_synth_nangate45/`. [Synthesis](concepts/synthesis.md)

## Place and route

Use the netlist you just built to make a layout. [OpenROAD](install.md#external-tools-by-feature) arranges the cells, builds the clock network, and routes the wires.

```bash
uv run rb pnr demo_tiny_alu_subsys_pnr_nangate45 -c pnr/demo_tiny_alu_subsys/pnr.yaml -l 1000
```

The example passed with zero routing design-rule violations and positive setup and hold slack, so the reported timing met its constraints. The same row still reported one slew violation. Read the description as well as the verdict to see which checks still need attention. You can also [look at the routed layout](gui-features.md#look-at-the-routed-layout).

## Analyze power

To estimate power for the routed layout, record which signals switch during a simulation and feed that activity to OpenROAD. Run this after synthesis and layout. You’ll also need Verilator for the simulation.

```bash
uv run rb test csr_smoke -c verif/demo_tiny_alu_subsys/tests.yaml
uv run rb saif verif/demo_tiny_alu_subsys/artefacts/csr_smoke/dump.fst \
               verif/demo_tiny_alu_subsys/artefacts/csr_smoke/dump.saif
uv run rb power -c power/demo_tiny_alu_subsys/power.yaml -l 1000
```

Look for the row ending in `power_postpnr` to see the estimate using the routed layout and activity from the simulation. This run estimated 3.05 mW total. Other rows use the synthesized netlist and different activity inputs. [Power Analysis](concepts/power.md)

## Sign off a chip layout

Sign-off checks the layout against manufacturing rules and compares the circuit in the layout with the routed netlist. This example uses the template’s GF180MCU chip for wafer.space. First [build its GDS layout](wafer-space.md#build-the-layout) and [set up the precheck](wafer-space.md#check-the-gds-and-submit-it). Then run the checks from the template root.

```bash
uv run rb signoff demo_wafer_space_chip_0p5x0p5_5v -c signoff/demo_wafer_space_chip/signoff.yaml -l 1000
```

The example reports seven passing checks, including DRC, LVS, and the wafer.space precheck. Open `signoff/demo_wafer_space_chip/artefacts/demo_wafer_space_chip_0p5x0p5_5v/result.json` for the individual verdicts and report paths. For GDS submission and the shuttle’s acceptance check, see [Tape Out on wafer.space](wafer-space.md).

## Where to next?

- [Quick Start](quickstart.md) walks you through running the first test and finding its results.
- Explore the waveform viewer, schematics, hub, and editor links in [GUI Features](gui-features.md).
- Give an agent a design brief and use the same commands to build and check the design. [Agent workflows](agents.md#start-from-a-design-brief)
