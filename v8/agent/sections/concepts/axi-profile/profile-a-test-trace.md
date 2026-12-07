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
