---
description: Inspect a saved simulation or formal waveform in Surfer. Jump to RTL declarations and see values from the waveform cursor in your editor.
---

# Waveform Viewer

Use `rb wave` to see how a test’s signals change over time in Surfer. For example, check the ALU’s inputs and result at a clock edge. With the RTL Buddy build of Surfer and the Neovim plugin, you can jump from a signal to its RTL declaration, see its value at the waveform cursor, and add more signals from the editor. [See the example waveform](../gui-features.md#look-at-the-waveform)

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

Run from the suite directory containing `tests.yaml`. Use a test name from that file. The first command opens the latest waveform, and the second runs a fresh debug simulation before opening it.

```bash
uv run rb wave basic
uv run rb wave basic --resim
```

Look for the waveform from `artefacts/basic/` in Surfer. If `basic.surfer` exists beside `tests.yaml`, Surfer loads its saved signal layout. RTL Buddy runs the test in debug mode when the test has no trace yet. To open a test from another suite, pass `-c` with the path to its `tests.yaml`.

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

Install the Neovim plugin for jumping to declarations and seeing waveform values in the editor. `--update` refreshes an existing installation.

```bash
rb nvim-install
rb nvim-install --update
```

Online installation needs Git and network access. The installer selects a compatible `rtl-buddy-nvim` revision and writes a setup file Neovim loads automatically. For an offline checkout, pass its path and branch.

```bash
rb nvim-install --source /path/to/rtl-buddy-nvim --ref <branch>
```

`--force` replaces a broken install. In nvim, `:checkhealth rtlbuddy` verifies the hub, language-server and wave integration.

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

- pywellen signal reads use waveform timescale ticks. Convert with `Waveform.timescale`.
- Hub and WCP navigation, including `rb hub send wave-cursor` and `wave-zoom`, use femtoseconds.
- Surfer command files use waveform ticks.

With a 10 ps waveform tick, 95 ns is 9,500 ticks and 95,000,000 fs.

## Use the coordination hub

When the hub is running, `rb wave` connects automatically. The connected views share the waveform cursor position, instance scope, signal selection, and values. The hub can also move the cursor or change which signals Surfer displays. You can view waveforms and annotate your editor on their own when the hub is unavailable. [Hub](hub.md)
