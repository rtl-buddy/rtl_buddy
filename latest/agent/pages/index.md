---
description: Get started with RTL Buddy, a command-line tool for running tests and building Verilog and SystemVerilog designs.
---

# RTL Buddy

RTL Buddy runs the tools you use to test and build a Verilog or SystemVerilog design. Define your tests, tools, and build settings in YAML and keep those files under version control alongside your RTL. You can review and update the settings with the design and repeat the same runs on your machine or in continuous integration (CI).

## Start here

- Run your first test on an example design in the [Quick Start](quickstart.md).
- See what the commands produce in the [Features Tour](tour.md).
- Explore waveforms, schematics, and results in [GUI Features](gui-features.md).
- Add RTL Buddy to your own project with [Installation](install.md).

## Choose a workflow

- Run one simulation or gather results from several test suites. [Tests](concepts/tests.md) and [Regressions](concepts/regressions.md)
- Find out which parts of your design the tests exercise. [Coverage](concepts/coverage.md)
- Check rules about how your design behaves. [Formal Property Verification](concepts/fpv.md)
- Find signals that cross between clocks without a safe synchronizer. [Clock-domain crossing lint](concepts/cdc.md)
- Turn an RTL design into gates, lay them out, and check the resulting layout. [Synthesis](concepts/synthesis.md), [Place-and-Route](concepts/pnr.md), and [Sign-off](concepts/signoff.md)
- Follow an example chip from RTL through the checks it needs before you submit it to wafer.space. [Tape Out on wafer.space](wafer-space.md)

Each workflow uses its own tools. You can install them as you need them. [External tools by feature](install.md#external-tools-by-feature)

## Work with an agent

RTL Buddy is designed for coding agents as well as engineers. Start by describing the chip you want to build. An agent can write the RTL and use RTL Buddy to test it, run synthesis and place-and-route, and check the resulting GDS layout. It can look up commands in the CLI help, read results as JSON, and follow the bundled skills through the workflow. You can review the YAML changes alongside the design. [Agent workflows](agents.md#start-from-a-design-brief)

## Reference

- Look up a command or option. [CLI Reference](reference/cli.md)
- Set project-wide defaults and tool paths. [Root Config](concepts/root-config.md)
- Look up configuration fields. [YAML Formats](reference/yaml.md)
- Check what you need to change when upgrading. [Migrations](migrations.md)
