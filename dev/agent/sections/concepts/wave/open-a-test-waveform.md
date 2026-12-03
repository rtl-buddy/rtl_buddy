## Open a test waveform

Run from the suite directory containing `tests.yaml`. Use a test name from that file. The first command opens the latest waveform, and the second runs a fresh debug simulation before opening it.

```bash
uv run rb wave basic
uv run rb wave basic --resim
```

Look for the waveform from `artefacts/basic/` in Surfer. If `basic.surfer` exists beside `tests.yaml`, Surfer loads its saved signal layout. RTL Buddy runs the test in debug mode when the test has no trace yet. To open a test from another suite, pass `-c` with the path to its `tests.yaml`.

If the debug run fails, start with `rtl_buddy.log` beside `tests.yaml`. If simulation started, also read `test.log` and `test.err` under `artefacts/basic/`. If it passes with no trace, check that the testbench dumps a waveform in debug mode. When the newest trace is a VCS VPD, rerun with a Verilator or Icarus builder that produces FST or VCD for Surfer.
