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
