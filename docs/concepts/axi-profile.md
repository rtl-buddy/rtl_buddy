---
description: Measure AXI throughput and latency from a simulation trace. Configure a design for profiling and inspect individual transactions in a notebook.
---

# AXI Interconnect Profiling

Use `rb axi-profile` to measure traffic, latency, and back-pressure from a simulation trace. It summarizes each AXI bundle, the signals that make up one interface. It supports AXI4, AXI4-Lite, and AXI4-Stream.

## Install the profiler

Install the `axi-profiler` executable.

```bash
uv tool install rtl-buddy-axi-profiler
```

To check which executable RTL Buddy found, run `rb tool-check --explain rtl-buddy-axi-profiler`. Pass `--tool /path/to/axi-profiler` to use a specific one. [Notebook extras](#open-the-transaction-notebook)

## Run the profiling pipeline

Try the 2×2 AXI crossbar in the [project template](../tour.md#follow-along). It already has a manifest that describes its AXI signals. With Verilator and the profiler installed, start at the template root. Initialize the vendor submodules, then run the test in debug mode to save its waveform.

```bash
git submodule update --init --recursive
cd verif/demo_axi_2x2
uv run rb -M debug test basic_traffic
uv run rb axi-profile run basic_traffic
```

Open `artefacts/axi/basic_traffic/axi-perf.json` to compare traffic and latency across the four bundles. If the profiler cannot find a trace, check that the test passed and that `artefacts/basic_traffic/dump.fst` exists.

For your own design, start by [configuring the model](#configure-model-outputs).

## Configure model outputs

In `models.yaml`, set where to keep the bundle manifest and where to write the generated monitor.

```yaml
models:
  - name: soc_top
    filelist: [-F soc_top.f]
    axi_bundles: axi-bundles.yaml
    axi_monitor_out: ../verif/soc_top/gen/axi_perf_mon.sv
```

Paths are relative to `models.yaml`. `discover` writes the manifest for `gen-monitor` and `run`. `gen-monitor` writes the monitor at `axi_monitor_out`. If a command needs a missing field, its error names the step that supplies it.

## Discover AXI bundles

Run from the directory containing `models.yaml` or select it with `-c`.

```bash
rb axi-profile discover soc_top
```

Use `-o` to choose where to save the manifest. The default is the model's `axi_bundles` path when set, or `artefacts/axi/<model>/axi-bundles.yaml`.

Commit the manifest so you can review changes to the RTL interfaces. Review the diff after rediscovery. The command rewrites the whole file, including with `--amend`.

## Generate and compile the monitor

Once you have a manifest, run from the directory containing `models.yaml` or select it with `-c`.

```bash
rb axi-profile gen-monitor soc_top --time-precision 1ps
```

Add the generated file to the testbench filelist, then run the test with tracing enabled. The monitor uses SystemVerilog `bind` to attach to the design.

- `--time-precision` must equal the wrapping testbench's IEEE 1800 `timeprecision`; a mismatch scales timestamps wrongly.
- `--buffer-cap` bounds each bundle's in-memory FIFO.
- The monitor drains its buffers only at `$finish`, so the simulation must exit normally.

## Profile a test trace

After simulating with tracing enabled, run from the test suite directory or pass `-c` with the path to `tests.yaml`.

```bash
rb axi-profile run my_test
```

Look for `artefacts/axi/<test>/axi-perf.json` beside `tests.yaml`. Use `--tb-prefix` if the simulator wrapper renames the testbench scope. Pass an empty value to disable prefix matching.

The newest supported trace in `<suite>/artefacts/<test>/` is used:

| Trace | Handling |
| --- | --- |
| `dump.fst` | Read directly. |
| `dump.vcd` | Read directly. |
| `vcdplus.vpd` | Convert with `vpd2vcd`, then `vcd2fst` when available. |

For conversion errors, open `vpd-convert.log`. RTL Buddy reuses a `vcdplus.fst` newer than the VPD. Without `vcd2fst` it keeps and reads the larger VCD. VCS provides `vpd2vcd` and GTKWave provides `vcd2fst`.

## Open the transaction notebook

Install the `parquet` extra to save transactions and the `notebook` extra to open them in marimo. If the profiler is already installed, add `--force` to replace its tool environment.

```bash
uv tool install 'rtl-buddy-axi-profiler[parquet,notebook]'
```

From the suite directory, save `artefacts/axi/<test>/axi-txns.parquet` and open the notebook for that test.

```bash
rb axi-profile run my_test --emit-txns-parquet
rb axi-profile notebook my_test
```

`--emit-txns-parquet-path` writes to an explicit path and also enables export. Keep the default path to open it with `rb axi-profile notebook`. The command runs in the foreground even with `--daemon`. Use a hub-launched notebook when the caller needs to return immediately. `--headless` disables the marimo token for the loopback-only hub.

## Find artefacts and logs

Read `axi-profile-<subcommand>.log` and the generated `axi.f` under `artefacts/axi/<model>/` for discovery or monitor generation, or `artefacts/axi/<test>/` for profiling or notebook launch. The command reports missing prerequisites before the tool starts and returns the profiler's exit code after it runs.

## Hub integration

Use `axi-perf.json` to show performance badges on the schematic and link its AXI selections to the notebook. [Set up the hub overlay](hub.md#axi-perf-overlay-and-notebook-spawning)

[Profiler options](../reference/cli.md#axi-profile)
