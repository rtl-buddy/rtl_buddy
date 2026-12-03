## Run the profiling pipeline

Try the 2×2 AXI crossbar in the [project template](https://rtl-buddy.github.io/rtl_buddy/latest/tour/#follow-along). It already has a manifest that describes its AXI signals. With Verilator and the profiler installed, start at the template root. Initialize the vendor submodules, then run the test in debug mode to save its waveform.

```bash
git submodule update --init --recursive
cd verif/demo_axi_2x2
uv run rb -M debug test basic_traffic
uv run rb axi-profile run basic_traffic
```

Open `artefacts/axi/basic_traffic/axi-perf.json` to compare traffic and latency across the four bundles. If the profiler cannot find a trace, check that the test passed and that `artefacts/basic_traffic/dump.fst` exists.

For your own design, set the model's paths, discover its AXI bundles, and generate the monitor. Add the monitor to the testbench filelist, then run the test with waveform tracing enabled. Discovery and monitor generation take a model name. Profiling and the notebook take a test name.
