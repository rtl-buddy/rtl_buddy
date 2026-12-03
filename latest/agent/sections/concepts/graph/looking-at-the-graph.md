## Looking at the Graph

To browse the graph instead of reading it in the terminal, start the hub from the project root and open `/gph` at the printed URL.

```bash
rb graph build
rb graph results
rb hub start --serve-viewer
```

Reload after rebuilding the graph or refreshing results. Use the coverage overlay to color design nodes by coverage or `heat` to color modules by a physical metric. Select a node to focus the connected schematic or open its source in a connected editor. To focus a node from a script, send its ID.

```bash
rb hub send graph-focus module:dma_engine
```

See [Hub](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/hub/#design-knowledge-graph-pane) for pane behavior.
