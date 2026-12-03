## Inspect coverage in the hub

After a run saves a coverage model, start the hub and open the coverage pane at `/cov`.

```bash
rb hub start --serve-viewer
```

The pane shows totals, ranked files, source annotations, points, and per-test attribution from the same model as `rb cov`. The default figures are per elaboration. Use the `figures` picker or `/cov?by=source` for source-point figures. Select a line to focus the source and schematic views, or a module to focus the graph. See [Coverage pane](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/hub/#coverage-pane).

After `rb graph results`, the design graph also joins declared `covers:` relationships to observed coverage; see [Coverage on the graph](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/graph/#coverage-on-the-graph).
