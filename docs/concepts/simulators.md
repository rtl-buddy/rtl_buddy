---
description: Choose between Verilator, Icarus Verilog and xezim simulation backends and understand their coverage and waveform differences.
---

# Simulation Backends

Choose the simulator that supports what your testbench uses. Start with Verilator for a typical simulation or coverage run. Icarus Verilog is useful for small smoke tests. Choose xezim when you need four-state simulation (including `X` and `Z`) and concurrent SystemVerilog assertions (SVA) without a C++ build step.

## Choose a backend

| Capability | Verilator | Icarus 12 | xezim |
| --- | --- | --- | --- |
| SystemVerilog procedural code | Yes | Yes | Yes |
| Concurrent SVA and `cover property` | Yes | No | Yes |
| `interface class` frameworks | Yes | No | Yes |
| RTL Buddy line/toggle coverage | Yes | No | Yes (statement-level) |
| cocotb through VPI | Yes | Yes | Yes (VCS-flavour VPI library) |
| Default waveform | FST | VCD | FST, with `--fst` |

Verilator compiles a cycle-based `simv` binary. Icarus compiles a `.vvp` snapshot and runs it with `vvp`; RTL Buddy generates a `simv` wrapper so the rest of the flow is the same.

xezim checks syntax and elaboration during the compile stage with `xezim --compile`. The generated `simv` wrapper drops that flag for simulation and reuses the elaborated design through `--cache-dir`. The wrapper adds `--error-exit` so that `$error` and assertion failures give a nonzero exit status, even if the test printed a verdict marker.

xezim reports a failed assertion or `$error` as `** Error: <message>` followed by a `Time: … Scope: …` line. For an assertion without an action block, the message is `Assertion error.`. For `else $error(...)` or a standalone `$error`, it uses the message you supply. Set `assertions: true` to count these reports in the test result. See [Interpret assertion results](abv-simulation.md#interpret-assertion-results).

- `$dumpfile`/`$dumpvars` do nothing without `--wave`. Put `--wave`, or `--fst dump.fst`, in the builder's `compile-time` options for the modes that need waves.
- xezim stops at `--max-time`, 100 ms of simulated time by default. Raise it in `compile-time` for longer tests.
- xezim is built from source: `cargo build --release` in a [xezim](https://github.com/aionhw/xezim) checkout (Rust 1.92+). `rb tool-check` lists it as optional.

If a suite must run on Icarus, gate unsupported constructs. Use [expected failures](expected-failures.md) only when the failure mode is understood.

## Select a builder

A builder names a simulator and its options in `root_config.yaml`. Use `--builder <name>` to select it for one command. Without the flag, RTL Buddy looks for `builder:` on the test, then on the suite, then uses the platform default.

Set `simulator-family` on the `cfg-rtl-builder` entry, or use an executable name RTL Buddy can infer it from. See [Selecting the simulator builder](../reference/yaml.md#selecting-the-simulator-builder).

## Open waveforms

Verilator writes `dump.fst`, Icarus writes `dump.vcd`, and xezim writes the file `--fst` names. `rb wave` opens the newest supported dump under `artefacts/<test>/`.

To convert an Icarus dump to FST after simulation, set `wave-format: fst-postproc` on the builder. If `vcd2fst` is missing, the VCD is kept.

## Collect coverage

RTL Buddy coverage supports Verilator and xezim and follows the platform-selected builder. Pass `--builder <name>` or make that builder the platform default; a suite- or test-level override alone is not enough. See [Coverage uses the platform builder](../known-issues.md#coverage-uses-the-platform-builder). xezim coverage is statement-level and has no expression metric; see [Collect coverage with xezim](coverage.md#collect-coverage-with-xezim).
