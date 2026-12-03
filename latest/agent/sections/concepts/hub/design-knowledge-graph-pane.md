## Design knowledge graph pane

To follow a requirement through its design and tests, build the graph from the project root and open `/gph` at the URL printed by the hub.

```bash
rb graph build
rb graph results
rb hub start --serve-viewer
```

Select a node to highlight the instance in the schematic, open its source if that node has a file location, and focus coverage on that selection. A module node selects the instance closest to the top of the hierarchy. A model with `graph: false` has no position in the design hierarchy, so its send buttons are disabled and explain why.

Turn on `heat` to color modules by a synthesis or power metric from `/phy`. To open a particular run, use `/gph?dir=<phys dir>`. If `heat` is disabled because there is no `phys-manifest.json`, run `rb synth` or `rb power` and reload. Enabling heat turns off coverage coloring, and enabling coverage turns off heat. [Area and power pane](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/hub/#synthpower-pane)

Reload after rebuilding the graph or refreshing results. `GET /graph.json` combines the graph, results overlay, and coverage in memory. It returns 404 with a command hint when no graph exists. [Design Knowledge Graph](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/graph/)
