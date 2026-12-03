---
description: Inspect a saved simulation or formal waveform in Surfer. Jump to RTL declarations and see values from the waveform cursor in your editor.
---

# Waveform Viewer

Use `rb wave` to open a test waveform in Surfer. You can check the ALU’s inputs and result at a clock edge, then use the Neovim integration to see those values alongside the RTL. [See the example waveform](../gui-features.md#look-at-the-waveform)

## Install Surfer

Use mainline Surfer to open FST and VCD waveform files directly. For the live editor features in this guide, build the `rtl-buddy` branch of the Surfer fork.

```bash
git clone https://github.com/rtl-buddy/surfer.git ../surfer
cd ../surfer
git checkout rtl-buddy
cargo build --release
```

Put the binary on `PATH` or set its path in `cfg-surfer` in `root_config.yaml`. Check that RTL Buddy can find it with `uv run rb tool-check --explain surfer`. [RTL Buddy Surfer fork](https://github.com/rtl-buddy/surfer/tree/rtl-buddy)

## Open a test waveform

Run from the suite directory containing `tests.yaml`. Use a test name from that file.

```bash
uv run rb wave basic
```

Surfer opens the waveform from `artefacts/basic/` and loads `basic.surfer` if it exists beside `tests.yaml`. RTL Buddy runs a debug simulation if there is no saved trace or you pass `--resim`. To open a test from another suite, pass `-c` with its `tests.yaml`.

If the debug run fails, start with `rtl_buddy.log` beside `tests.yaml`. If simulation started, also read `test.log` and `test.err` under `artefacts/basic/`. If it passes with no trace, check that the testbench dumps a waveform in debug mode. When the newest trace is a VCS VPD, rerun with a Verilator or Icarus builder that produces FST or VCD for Surfer.

## Configure Surfer and the editor

Add a named entry under `cfg-surfer` in the project’s `root_config.yaml`. Set `surfer:` on the active platform to choose that entry.

```yaml
cfg-platforms:
  - os: osx
    unames: [Darwin]
    builder: verilator
    surfer: surfer-default

cfg-surfer:
  - name: surfer-default
    path: ../surfer/target/release/surfer
    wcp-port: 0
    editor-cmd: nvim +%l %f
    editor-terminal: tmux
    editor-sock: ~/.local/share/rtl-buddy/wave-nvim.sock
    ctrl-sock: ~/.local/share/rtl-buddy/wave-ctrl.sock
```

- `%f` and `%l` in `editor-cmd` expand to the source file and line.
- `wcp-port: 0` lets the OS pick a free port.
- `editor-sock` lets RTL Buddy reuse Neovim and update signal annotations.
- `ctrl-sock` lets Neovim send commands to Surfer.

With another editor, omit both sockets to get one-way source navigation. See [YAML Formats](../reference/yaml.md#root_configyaml) for all fields.

## Install the nvim integration

Install the Neovim plugin for jumping to declarations and seeing waveform values in the editor.

```bash
rb nvim-install
```

Online installation needs Git and network access. Neovim loads the generated setup automatically. For an offline checkout, pass its path and branch.

```bash
rb nvim-install --source /path/to/rtl-buddy-nvim --ref <branch>
```

Use `--update` to refresh an installation or `--force` to replace a broken one. In Neovim, `:checkhealth rtlbuddy` verifies the hub, language-server and wave integration.

## Navigate and annotate signals

In Surfer, select a signal and choose **Go to declaration**. Neovim opens the declaration and shows values for signals in that instance at the waveform cursor. Move the waveform cursor to see the values at a different time.

To annotate only the selected signal:

```bash
rb wave basic --focused-signal
```

With `ctrl-sock` set, put the nvim cursor on a signal and press `<leader>wa` to add it to Surfer. Select a Surfer signal first so the scope is unambiguous.

If the nvim socket is stale, the next navigation request starts a new editor. If the plugin is missing, `rb wave` warns and continues without annotations.

## Open a formal counterexample

If a formal check finds a sequence that violates a property, open that counterexample as a waveform. Run from the directory containing `fpv.yaml`.

```bash
uv run rb wave-fpv demo_fpv_counter_safety
```

`rb wave-fpv` opens the first counterexample trace under the verification’s artefacts in the configured Surfer entry. Use `-c` for another config and `--surfer <name>` to choose a different entry. Mainline Surfer works for viewing these traces. Editor annotation is available on simulation waveforms opened with `rb wave`.

If the trace is missing, check the formal run’s result. The command reports when the verification has not run, passed without a counterexample, or produced no trace.

## Use correct time units

Convert the time value to the unit used by the command or API you’re calling.

- Hub and WCP navigation, including `rb hub send wave-cursor` and `wave-zoom`, use femtoseconds.
- Surfer command files use waveform ticks.

With a 10 ps waveform tick, 95 ns is 9,500 ticks and 95,000,000 fs.

## Use the coordination hub

`rb wave` connects automatically to a running hub so connected views can follow the waveform cursor and selection. Viewing and editor annotation work without the hub. [Browser views and adapters](hub.md)
