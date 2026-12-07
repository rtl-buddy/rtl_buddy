## AXI-perf overlay and notebook spawning

Start with a per-test `axi-perf.json` to add AXI performance data to generated schematics:

```bash
rb hub start --serve-viewer \
  --axi-perf-from <suite>/artefacts/axi/<test>/axi-perf.json
```

Keep `axi-perf.json` at the per-test path shown above. The hub uses that path to identify the suite and test.

After setting up the notebook and saving the per-test Parquet file, open it from the schematic. Select a bundle to see it in both views. [Notebook setup](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/axi-profile/#open-the-transaction-notebook)
