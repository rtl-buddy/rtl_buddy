---
description: Configure and run clock-domain crossing (CDC) lint with rtl-buddy-cdc, read the crossing report, waive a reviewed finding, and run every analysis as a regression.
---

# Clock-domain crossing lint

Use `rb cdc` to find where signals cross between clocks in your design and which crossings break the rules, such as a crossing with no synchronizer or with logic in front of one. You supply the design and an SDC file that names its clocks. [rtl-buddy-cdc](https://github.com/rtl-buddy/rtl-buddy-cdc) traces the crossings and RTL Buddy reports one verdict per analysis.

## Install the analyzer

Add `rtl-buddy-cdc` to your project. The project template installs it when you sync the environment.

```bash
uv add "rtl-buddy-cdc[slang]"
uv run rb tool-check --explain rtl-buddy-cdc
```

The default frontend reads the design with Yosys, so put the [rtl-buddy Yosys](synthesis.md#install-the-tools) on `PATH`. The `slang` extra adds the frontend used by `frontend: slang`. An analysis with a `blackbox` list also needs the `yosys-slang` plugin: set `RTL_BUDDY_SLANG_PLUGIN` to the built `slang.so`.

## Configure `cdc.yaml`

Put one entry in `cdc.yaml` for each design you want to analyze. This entry from the template checks a subsystem whose processor interface and ALU run on separate clocks.

```yaml
rtl-buddy-filetype: cdc_config

analyses:
  - name: demo_tiny_alu_subsys_lint
    desc: CDC lint of the multi-clock ALU accelerator
    model: demo_tiny_alu_subsys_top
    model_path: ../../design/demo_tiny_alu_subsys/models.yaml
    tool: rtl-buddy-cdc
    constraints: demo_tiny_alu_subsys.sdc
    waivers: demo_tiny_alu_subsys.waivers
    frontend: slang
```

Paths resolve from `cdc.yaml`. `tool` names an entry under `cfg-cdc-tools` in `root_config.yaml`, where you set project-wide options such as the synchronizer depth. Use `frontend: slang` when the top module has a SystemVerilog interface port or when you need the synchronizer instance hierarchy kept. See [CDC fields and defaults](../reference/yaml.md#cdcyaml) for every field.

## Name the clocks in the SDC

The analyzer learns the clock domains from the SDC file in `constraints`. Create each clock and say which clocks are asynchronous to each other.

```tcl
create_clock -name apb_clk -period 10.0 [get_ports apb_clk]
create_clock -name cclk    -period 6.0  [get_ports cclk]
set_clock_groups -asynchronous -group {apb_clk} -group {cclk}
```

Give a synchronously sampled reset an input delay on its clock, as you would a data input. Without it the analyzer cannot place the reset in a domain and reports the omission.

## Run an analysis

From the template root, run one analysis by name. Omit the name to run every analysis in the file, or pass `--list` to see their names.

```bash
uv run rb cdc demo_tiny_alu_subsys_lint -c lint/cdc/cdc.yaml
```

Look for `PASS` beside the analysis. The row also counts violations, suppressed findings, and crossings. The template’s example reports eleven crossings, zero violations, and two suppressed findings. `FAIL` means at least one rule violation, or that the analyzer could not run. In the second case the description names the analyzer’s exit code and the log to open.

## Read the crossing report

Each analysis writes its outputs to `artefacts/<name>/` beside `cdc.yaml`.

| File | Contents |
| --- | --- |
| `cdc.txt` | The report to read first: a design summary, each violation with its rule and message, and the findings suppressed by waivers |
| `cdc.json` | The same results for scripts and agents: `summary`, `crossings`, `violations`, and `suppressed` |
| `cdc.log` | The analyzer command lines and their output. Open this when the analysis fails to run |
| `cdc.f` | The filelist the analyzer read |

Each entry in `crossings` names the source and destination clock, the source and destination flop, and the width. Each violation carries a rule identifier such as `CDC-003`. The [rtl-buddy-cdc rule set](https://github.com/rtl-buddy/rtl-buddy-cdc) explains each rule and how to fix what it finds.

## Waive a reviewed finding

When you have reviewed a finding and decided to accept it, add a line to the waiver file named by `waivers`. Each line gives a rule identifier or `*`, a regular expression that matches the instance path, and the reason.

```text
waive CDC-003 .*u_sync_empty\..*  FIFO empty comparator feeds the status synchronizer; see design note
```

A waived finding moves from `violations` to `suppressed` in `cdc.json` and still appears in the results row, so a reviewer can see what was accepted and why. Keep the waiver file under version control beside the SDC.

## Abstract a macro or name a custom synchronizer

Two fields handle cells the analyzer should not look inside.

- `blackbox` lists modules to treat as opaque, such as a memory macro. The crossings into and out of the module are still checked.
- `recognized-syncs` lists instance-path regular expressions for synchronizers the analyzer does not recognize on its own.

```yaml
    blackbox: [sram_sp]
```

Use these only for cells you have checked separately, because the analyzer trusts what you tell it.

## Run every analysis as a regression

A CDC regression runs the analyses from several `cdc.yaml` files and puts their results in one table. List the files in `cdc_regression.yaml`.

```yaml
rtl-buddy-filetype: cdc_reg_config
cdc-configs: [cdc.yaml]
```

```bash
uv run rb cdc-regression -c lint/cdc/cdc_regression.yaml
```

The command exits nonzero when any analysis fails, so you can run it in CI. Give an analysis a `reglvl` to keep a slow one out of the default run and include it with `--reg-level`. To keep running an analysis whose failure you understand, mark it as an [expected failure](expected-failures.md).

## Use the results elsewhere

- Generate timing exceptions for the analyzed crossings, or audit an existing XDC against them. [Generate or audit CDC constraints](fpga.md#generate-or-audit-cdc-constraints)
- Colour the schematic by clock domain in the hub. Point the model’s `cdc` field in [`models.yaml`](../reference/yaml.md#modelsyaml) at the analysis.
- Check version requirements for XPM macros and filelist include directories. [Known issues](../known-issues.md#xpm-cdc-macros-require-rtl-buddy-cdc-04-or-later)

For every option, see `cdc` and `cdc-regression` in the [CLI reference](../reference/cli.md#cdc).
