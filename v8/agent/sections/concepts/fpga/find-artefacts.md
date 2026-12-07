## Find artefacts

Each run writes `<fpga.yaml directory>/artefacts/<run>/`.

- **Vivado**: `fpga.f`, `flow.tcl`, `vivado.log`, utilization, timing, power, DRC and methodology reports, and optionally `<top>.bit`.
- **openXC7**: `fpga.f`, `synth.ys`, `yosys.log`, `<top>.json`, `nextpnr.log`, `<top>.fasm`, and optionally prjxray stage logs and `<top>.bit`.

Both backends clear previous outputs, even `<top>.bit` on a run without `--bitstream`. Copy out anything you want to keep. A skip because the tool is missing leaves outputs intact. A configuration error clears them, including when the tool is missing. Each stage truncates its own log when it starts.

Do not give an FPGA run and a power run the same name within one suite. Both own `artefacts/<name>/power.rpt`, and the second to run overwrites the first. Names shared with a CDC analysis or a simulation test do not clear each other's outputs, but a directory is easier to read when one run owns it.
