## Open a test waveform

Run from the suite directory containing `tests.yaml`. Use a test name from that file.

```bash
uv run rb wave basic
```

Surfer opens the waveform from `artefacts/basic/` and loads `basic.surfer` if it exists beside `tests.yaml`. RTL Buddy runs a debug simulation if there is no saved trace or you pass `--resim`. To open a test from another suite, pass `-c` with its `tests.yaml`.

If the debug run fails, start with `rtl_buddy.log` beside `tests.yaml`. If simulation started, also read `test.log` and `test.err` under `artefacts/basic/`. If it passes with no trace, check that the testbench dumps a waveform in debug mode. When the newest trace is a VCS VPD, rerun with a Verilator or Icarus builder that produces FST or VCD for Surfer.
