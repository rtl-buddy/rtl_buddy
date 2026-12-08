<p align="center">
  <img src="https://raw.githubusercontent.com/rtl-buddy/rtl_buddy/docs/readme-hero/src/rtl_buddy/hub/assets/rtl-buddy-mascot-240.png" width="180" alt="RTL Buddy mascot: a robot climbing a trail of passing checks">
</p>

<h1 align="center">RTL Buddy</h1>

<p align="center">
  <b>The paved road for agent-driven digital design.</b><br>
  From architecture to GDS.
</p>

<p align="center">
  <a href="https://pypi.org/project/rtl_buddy/"><img src="https://img.shields.io/pypi/v/rtl_buddy" alt="PyPI"></a>
  <a href="https://pypi.org/project/rtl_buddy/"><img src="https://img.shields.io/pypi/pyversions/rtl_buddy" alt="Python"></a>
  <a href="https://github.com/rtl-buddy/rtl_buddy/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-BSD--3--Clause-blue" alt="License"></a>
  <a href="https://rtl-buddy.github.io/rtl_buddy/"><img src="https://img.shields.io/badge/docs-rtl--buddy.github.io-blue" alt="Docs"></a>
</p>

<p align="center">
  <a href="https://rtl-buddy.github.io/rtl_buddy/"><b>Docs</b></a> ·
  <a href="https://rtl-buddy.github.io/rtl_buddy/latest/tour/"><b>Tour</b></a> ·
  <a href="https://rtl-buddy.github.io/rtl_buddy/latest/quickstart/"><b>Quick Start</b></a> ·
  <a href="https://github.com/rtl-buddy/rtl-buddy-project-template"><b>Project Template</b></a> ·
  <a href="https://rtl-buddy.github.io/rtl_buddy/latest/wafer-space/"><b>wafer.space example</b></a>
</p>

RTL Buddy is one command-line tool for the whole journey of a Verilog or SystemVerilog design. Describe your tests, tools and build settings in YAML and keep them in version control beside your RTL. Every run is repeatable, on your laptop or in CI. Your coding agent uses the same commands and reads the same results, so it can do the legwork while you review the changes. RTL Buddy works with open-source tools such as Verilator, Yosys and OpenROAD, and with VCS.

<p align="center">
  <img src="https://raw.githubusercontent.com/rtl-buddy/rtl_buddy/docs/readme-hero/static/img/readme/coverage.svg" width="100%" alt="RTL Buddy takes a design from architecture through verification and implementation to GDS, driven by you or your coding agent through YAML configs and the rb CLI.">
</p>

## What you can do

**Architect.** [Trace each item in your specification](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/spec-traceability/) to the design and to the tests and proofs that cover it. [Record design-space experiments](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/xplr/) so you can compare results and rerun the settings behind them.

**Verify.** Run [one test](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/tests/) or a [randomized regression](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/regressions/) on Verilator, Icarus Verilog or VCS, with [cocotb tests](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/cocotb/) in the same flow. [Merge coverage](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/coverage/), [prove properties](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/fpv/) with SymbiYosys, lint clock-domain crossings, and score your test suite with [mutation testing](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/mut/).

**Implement.** [Synthesize](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/synthesis/) with Yosys, [place and route](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/) with OpenROAD, [analyze power](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/), and run [DRC and LVS sign-off](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/signoff/) with KLayout, Magic and Netgen. Or [build for an FPGA](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/fpga/).

**See it.** Open [waveforms](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/wave/) in Surfer and see live signal values in your editor. Browse [hierarchy diagrams](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/hier/) and the [design graph](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/graph/), and [profile AXI traffic](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/axi-profile/). The [GUI features](https://rtl-buddy.github.io/rtl_buddy/latest/gui-features/) page shows them all.

**Tape out.** Follow an example chip from RTL through every check it needs before you [submit it to a wafer.space shuttle](https://rtl-buddy.github.io/rtl_buddy/latest/wafer-space/).

## Built for agents

Give your coding agent a [design brief](https://rtl-buddy.github.io/rtl_buddy/latest/agents/#start-from-a-design-brief) and let it work through RTL, tests, synthesis, place-and-route and sign-off. RTL Buddy gives it what it needs to stay on the road:

- [Bundled skills](https://rtl-buddy.github.io/rtl_buddy/latest/agents/#bundled-agent-skills) for Claude Code and Codex, matched to your installed version.
- [Machine-readable results](https://rtl-buddy.github.io/rtl_buddy/latest/agents/#machine-mode): JSON results and JSONL logs with `--machine`.
- [Docs for the installed version](https://rtl-buddy.github.io/rtl_buddy/latest/agents/#local-docs-access) through `rb docs`, plus an [`llms.txt`](https://rtl-buddy.github.io/rtl_buddy/llms.txt) index for each release.
- A [tool check](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/tool-check/) that reports which commands are ready and which tools are missing.

## Install

RTL Buddy needs Python 3.11 or newer and [uv](https://docs.astral.sh/uv/):

```bash
uv add rtl_buddy
```

Install the external tools for the workflows you use, when you need them. The [installation page](https://rtl-buddy.github.io/rtl_buddy/latest/install/) lists the tools each workflow needs.

## Example

**Declare a test.** Add an entry to a suite's `tests.yaml`. It names the design model, the testbench and the arguments to pass to the simulation:

```yaml
tests:
  - name: basic
    desc: exercise each opcode once
    model: demo_tiny_alu
    model_path: ../../design/demo_tiny_alu/models.yaml
    testbench: tb_top
    plusargs:
      TEST: basic
```

**Run it.** From the suite directory:

```bash
uv run rb test basic
```

**See the result.** RTL Buddy builds the simulation, runs it, and reports the verdict:

```text
Compiling basic
Running simulation basic
      Test Results Summary
┏━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━┓
┃ Test  ┃ Result ┃ Description ┃
┡━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━┩
│ basic │ PASS   │ (nwrn=  0)  │
└───────┴────────┴─────────────┘
       Builder: verilator
   Results: 1 PASS (1 total)
```

The log, the seed and the waveform are in `artefacts/basic/`. This test comes from the [Project Template](https://github.com/rtl-buddy/rtl-buddy-project-template); the [Quick Start](https://rtl-buddy.github.io/rtl_buddy/latest/quickstart/) runs it on your machine and sets up a project of your own.

## Documentation

The full documentation is at **[rtl-buddy.github.io/rtl_buddy](https://rtl-buddy.github.io/rtl_buddy/)**. Start with the [Tour](https://rtl-buddy.github.io/rtl_buddy/latest/tour/) to see real output from every workflow. Known limitations are on the [known issues page](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/).

## Contributing

See [Contributing](https://rtl-buddy.github.io/rtl_buddy/latest/CONTRIBUTING/) for setup, guidelines and the checks to run.

## License

RTL Buddy is released under the [BSD 3-Clause License](https://github.com/rtl-buddy/rtl_buddy/blob/main/LICENSE).
