## Hub integration

Show how busy an AXI bundle is alongside the schematic. From the project root, pass the path to the test's performance summary.

```bash
rb hub start --serve-viewer \
  --axi-perf-from <suite>/artefacts/axi/<test>/axi-perf.json
```

Keep the file at the per-test path shown above so the hub can find the test and suite. Look for performance badges on the schematic.

Once you have the notebook tools and the per-test Parquet file, open the notebook from the schematic. Select a bundle in the schematic to see it in both views. [Open the transaction notebook](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/axi-profile/#open-the-transaction-notebook)
