---
description: Measure AXI throughput and latency from a simulation trace. Configure a design for profiling and inspect individual transactions in a notebook.
---

# AXI Interconnect Profiling

Use `rb axi-profile` to see how much traffic an AXI interface carries, how long transactions take, and when a receiver holds them up. The profiler reads a simulation trace and summarizes each AXI bundle, a group of signals that make up one interface. It supports AXI4, AXI4-Lite, and AXI4-Stream through the `axi-profiler` executable. To inspect individual transactions, also write a Parquet data file and open it in the notebook.

## Install the profiler

Install the profiler to find AXI interfaces, generate a simulation monitor, and read a trace.

```bash
uv tool install rtl-buddy-axi-profiler
```

Choose `parquet` to save individual transactions, `notebook` to open an existing Parquet file, or both to do the whole workflow on this machine.

```bash
uv tool install 'rtl-buddy-axi-profiler[parquet]'
uv tool install 'rtl-buddy-axi-profiler[notebook]'
uv tool install 'rtl-buddy-axi-profiler[parquet,notebook]'
```

Add `--force` to replace an existing tool environment. To check which installation RTL Buddy can find, run `rb tool-check --explain rtl-buddy-axi-profiler`. Pass `--tool /path/to/axi-profiler` to use a specific executable. [Installation](../install.md#external-tools-by-feature)

## Run the profiling pipeline

Try the 2×2 AXI crossbar in the [project template](../tour.md#follow-along). It already has a manifest that describes its AXI signals. With Verilator and the profiler installed, start at the template root. Initialize the vendor submodules, then run the test in debug mode to save its waveform.

```bash
git submodule update --init --recursive
cd verif/demo_axi_2x2
uv run rb -M debug test basic_traffic
uv run rb axi-profile run basic_traffic
```

Open `artefacts/axi/basic_traffic/axi-perf.json` to compare traffic and latency across the four bundles. If the profiler cannot find a trace, check that the test passed and that `artefacts/basic_traffic/dump.fst` exists.

For your own design, set the model's paths, discover its AXI bundles, and generate the monitor. Add the monitor to the testbench filelist, then run the test with waveform tracing enabled. Discovery and monitor generation take a model name. Profiling and the notebook take a test name.

## Configure model outputs

In `models.yaml`, set where to keep the bundle manifest and where to write the generated monitor.

```yaml
models:
  - name: soc_top
    filelist: [-F soc_top.f]
    axi_bundles: axi-bundles.yaml
    axi_monitor_out: ../verif/soc_top/gen/axi_perf_mon.sv
```

Paths are relative to `models.yaml`. `discover` writes `axi_bundles`, which `gen-monitor` and `run` read. `gen-monitor` writes `axi_monitor_out`. Put that file in the verification tree and add it to the testbench filelist once.

Both fields are optional until a command needs them. A command with a missing required field fails before the external tool runs and names the step that produces it.

## Discover AXI bundles

Run from the directory containing `models.yaml` or select it with `-c`.

```bash
rb axi-profile discover soc_top
rb axi-profile discover soc_top -c design/soc_top/models.yaml
rb axi-profile discover soc_top -o /tmp/axi-bundles.yaml
```

The profiler scans the model's filelist after RTL Buddy strips tool options and removes duplicates. Use `-o` to choose where to save the manifest. The default is the model's `axi_bundles` path when set, or `artefacts/axi/<model>/axi-bundles.yaml`.

Commit the manifest so you can review changes to the RTL interfaces. Review the diff after rediscovery. The command rewrites the whole file, including with `--amend`.

## Generate and compile the monitor

Once you have a manifest, run from the directory containing `models.yaml` or select it with `-c`.

```bash
rb axi-profile gen-monitor soc_top
rb axi-profile gen-monitor soc_top -o /tmp/axi_perf_mon.sv
rb axi-profile gen-monitor soc_top --time-precision 1ps --buffer-cap 16384
```

The generated SystemVerilog uses `bind` to attach the monitor to the design. Add the generated file to the testbench filelist before simulating.

- `--time-precision` must equal the wrapping testbench's IEEE 1800 `timeprecision`; a mismatch scales timestamps wrongly.
- `--buffer-cap` bounds each bundle's in-memory FIFO.
- The monitor drains its buffers only at `$finish`, so the simulation must exit normally.

## Profile a test trace

After simulating with tracing enabled, run from the test suite directory or pass `-c` with the path to `tests.yaml`.

```bash
rb axi-profile run my_test
rb axi-profile run my_test --emit-txns-parquet
rb axi-profile run my_test --emit-txns-parquet-path /tmp/txns.parquet
rb axi-profile run my_test --tb-prefix my_custom_wrapper
```

RTL Buddy uses the test's model, manifest, testbench scope, and newest trace. Look for these files beside `tests.yaml`.

- `artefacts/axi/<test>/axi-perf.json`: aggregate throughput and latency per bundle.
- `artefacts/axi/<test>/axi-txns.parquet`: per-transaction data, only when enabled. An explicit `--emit-txns-parquet-path` enables it.

Use `--tb-prefix` when the simulator wrapper renames the testbench scope; an empty value disables prefix matching.

The newest supported trace in `<suite>/artefacts/<test>/` is used:

| Trace | Handling |
| --- | --- |
| `dump.fst` | Read directly. |
| `dump.vcd` | Read directly. |
| `vcdplus.vpd` | Convert with `vpd2vcd`, then `vcd2fst` when available. |

For a VPD conversion error, open `vpd-convert.log`. RTL Buddy caches `vcdplus.fst` beside the input and reuses it when it is newer than the VPD. If `vcd2fst` is unavailable, it keeps and reads the larger temporary VCD. `vpd2vcd` comes with the VCS installation that produced the VPD, and `vcd2fst` comes with GTKWave.

## Open the transaction notebook

To inspect individual transfers in marimo, first create the per-test Parquet file with `run --emit-txns-parquet` and install the notebook extra. From the suite directory, open the notebook for that test.

```bash
rb axi-profile notebook my_test
rb axi-profile notebook my_test --port 2718
rb axi-profile notebook my_test --headless
```

The command needs a `marimo` executable. If the input or executable is missing, it tells you which command or extra provides it.

The command runs the packaged notebook in the foreground, including when you pass `--daemon`. `--headless` disables the marimo token so the loopback-only hub can open the URL. Use a hub-launched notebook when the caller must return immediately.

## Find artefacts and logs

```text
artefacts/axi/
├── <model>/
│   ├── axi.f
│   ├── axi-bundles.yaml
│   ├── axi-profile-discover.log
│   └── axi-profile-gen-monitor.log
└── <test>/
    ├── axi.f
    ├── axi-perf.json
    ├── axi-txns.parquet
    ├── axi-profile-run.log
    └── axi-profile-notebook.log
```

Files exist only for stages that ran, and a custom `-o` path replaces the matching default.

Each subcommand returns the profiler's exit code. For elaboration, ingest or write failures, read the matching log. Configuration errors and missing manifest, trace or notebook prerequisites are reported before the tool is invoked.

## Hub integration

Show how busy an AXI bundle is alongside the schematic. From the project root, pass the path to the test's performance summary.

```bash
rb hub start --serve-viewer \
  --axi-perf-from <suite>/artefacts/axi/<test>/axi-perf.json
```

Keep the file at the per-test path shown above so the hub can find the test and suite. Look for performance badges on the schematic. Open the matching notebook from the hub and select a bundle in the schematic to see it in the notebook.

Use `--axi-perf-from` with `rb hub start` to build the view with the overlay. [Hub](hub.md#axi-perf-overlay-and-notebook-spawning)
