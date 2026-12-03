---
description: Configure project-wide platforms, simulation builders, tool paths, regression defaults, and machine-local environment values in root_config.yaml.
---

# Root Config

Choose the tools and defaults your team uses in `root_config.yaml`. For example, set the simulator to use on a Mac, where to find Verible, and which regression file to read by default. Keep this file alongside your design so those choices are easy to review and reuse.

## Place and discover the config

Put `root_config.yaml` at the project root. When you run a test, RTL Buddy looks in the directory containing `tests.yaml`, then in its parent directories, and uses the first root config it finds. Other flows start from their own primary config. Commands without one start from your shell directory.

The search checks its starting directory and up to eight parents. If the config you passed is outside the project tree, move it under the project or give that tree its own `root_config.yaml`. The error reports the first and last directories searched.

Paths inside `root_config.yaml` resolve from its directory. See [Execution Context](execution-context.md) for command-root behavior.

## Configure a simulation platform

A platform entry tells RTL Buddy which tools to use on a host. In this example, a Mac reports `Darwin` and selects the `osx` entry. That entry refers to the `verilator` builder, which describes how to compile and run simulations. It also selects a Verible installation and a Surfer executable for viewing waveforms.

```yaml
rtl-buddy-filetype: project_root_config

cfg-platforms:
  - os: osx
    unames: [Darwin]
    builder: verilator
    verible: verible-macos
    surfer: surfer-default

cfg-rtl-builder:
  - name: verilator
    builder: verilator
    builder-simv: obj_dir/simv
    sim-rand-seed: 31310
    sim-rand-seed-prefix: +verilator+seed+
    builder-opts:
      debug:
        compile-time: --binary -sv -o simv
        run-time: +verilator+rand+reset+2
      reg:
        compile-time: --binary -sv -o simv
        run-time: +verilator+rand+reset+2

cfg-verible:
  - name: verible-macos
    path: /opt/homebrew/bin

cfg-surfer:
  - name: surfer-default
    path: surfer

cfg-rtl-reg:
  reg-cfg-path: regression.yaml
```

- If several platform entries match `uname`, the last match wins. Routing names are validated on every platform entry at load time, including entries for other hosts.
- A platform routes simulation builders, Verible, and Surfer. It cannot route `cfg-synth-tools`, `cfg-pnr-tools`, `cfg-power-tools`, `cfg-cdc-tools`, `cfg-fpv-tools`, or `cfg-fpga-tools`; each flow's `tool:` field selects those entries directly.
- `--builder`, `--builder-mode`, or a flow-specific option overrides the platform default for one command. See the [CLI reference](../reference/cli.md).

## Configure portable tool paths

Use an ordered list of tool locations when teammates install a tool in different places. This example checks a path under `RB_TOOLS`, a shared installation, and then `PATH`. A single name or path also works.

```yaml
cfg-surfer:
  - name: surfer-default
    path:
      - ${RB_TOOLS}/bin/surfer
      - /opt/rb-tools/current/bin/surfer
      - surfer
```

RTL Buddy expands `~` and environment variables and picks the first candidate that exists and is executable. Relative paths resolve from `root_config.yaml`, and a bare name falls back to `PATH`. A candidate containing an unset variable is skipped. A candidate list lets you combine a machine override, a committed shared-tool path, and a `PATH` fallback without editing tracked YAML.

This applies to `cfg-rtl-builder[].builder`, `cfg-surfer[].path`, the tool fields in `cfg-*-tools`, and `cfg-verible[].path`.

`cfg-verible[].path` names a directory, not a binary. A bare value is a directory relative to the root config, not a `PATH` lookup. If that directory lacks a requested Verible executable, RTL Buddy warns and may use the one on `PATH`.

## Configure the builder

Use `cfg-rtl-builder` to define how RTL Buddy builds and runs simulations. Each entry sets these choices.

- the simulator executable and the compiled `simv` path;
- the simulator family and seed syntax;
- named compile-time and run-time option sets;
- optionally, timeout allowances and the waveform format.

A test's builder comes from the CLI, then the test or suite config, then the platform default. See [Simulation Backends](simulators.md#select-a-builder) and the [root config schema](../reference/yaml.md#root_configyaml). Surfer editor and socket settings live under `cfg-surfer`; see [Waveform Viewer](wave.md#configure-surfer-and-the-editor).

## Set regression defaults

`cfg-rtl-reg` gives fallback paths for simulation and flow regression manifests. An explicit `-c` option, then a matching manifest in the invocation directory, takes precedence. See [Regressions](regressions.md#resolve-the-manifest).

## Project-local env defaults: `.rtl-buddy/.env`

Keep paths that vary by machine in `.rtl-buddy/.env` beside `root_config.yaml`. This lets you set up your machine using the same project YAML as your teammates.

```sh
RTL_BUDDY_SLANG_PLUGIN=/opt/rtl-buddy-tools/yosys-slang/build/slang.so
SYSTEMC_HOME=/opt/homebrew/opt/systemc
RB_TOOLS=/Users/me/tools/rtl-buddy
```

Every command loads this file after finding the project root and passes the values to tool subprocesses.

- Variables already in the process environment win; the file only supplies fallbacks.
- Explicit YAML configuration wins over the environment fallback where a field supports both.
- Lines are `KEY=VALUE`, with `#` comments and an optional `export ` prefix. Values are literal: no interpolation or escapes, and matching surrounding quotes are removed.
- A malformed line fails with its file and line number.
- Add `.rtl-buddy/.env` to `.gitignore`. `rb skill print-gitignore` prints the recommended entry.

## Use the schema reference

[YAML Formats: root_config.yaml](../reference/yaml.md#root_configyaml) lists every supported block and field.
