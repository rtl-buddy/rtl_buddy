## Design knowledge graph pane

To follow a requirement through its design and tests, build the graph from the project root and open `/gph` at the URL printed by the hub.

```bash
rb graph build
rb graph results
rb hub start --serve-viewer
```

Select a node to highlight the instance in the schematic, open its source if that node has a file location, and focus coverage on that selection. A module node selects the instance closest to the top of the hierarchy. A model with `graph: false` has no position in the design hierarchy, so its send buttons are disabled and explain why.

Reload after rebuilding the graph or refreshing results. To color modules by area or power, turn on `heat`. [Physical heat on the graph](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/graph/#physical-heat-on-the-graph)
