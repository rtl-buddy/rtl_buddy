## AXI-perf overlay and notebook spawning

Start with a per-test `axi-perf.json` to add AXI performance data to generated schematics:

```bash
rb hub start --serve-viewer \
  --axi-perf-from <suite>/artefacts/axi/<test>/axi-perf.json
```

Keep `axi-perf.json` at the per-test path shown above. The hub uses that path to identify the suite and test.

To open the marimo notebook too, install the profiler with the `parquet` and `notebook` extras. From the suite directory, run `rb axi-profile run <test> --emit-txns-parquet` to save `axi-txns.parquet` beside `axi-perf.json`. Open the notebook from the schematic and select a bundle to see it in both views. [Open the transaction notebook](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/axi-profile/#open-the-transaction-notebook)
