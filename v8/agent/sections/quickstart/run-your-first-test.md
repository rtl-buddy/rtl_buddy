## Run your first test

The template includes a small arithmetic and logic unit. Its `basic` test checks operations such as addition and shifts. Run the command below from your repository root.

```bash
(cd verif/demo_tiny_alu && uv run rb test basic)
```

Look for `PASS` beside `basic` in the results table. Open `verif/demo_tiny_alu/artefacts/basic/test.log` to see the simulation output.

If the test cannot start, open `verif/demo_tiny_alu/rtl_buddy.log` for the setup or build error. If RTL Buddy cannot find the simulator, try `uv run rb tool-check --explain verilator`. If the build log says `lz4.h` or `zlib.h` is missing, install the corresponding development package so Verilator can build the code that writes waveforms.
