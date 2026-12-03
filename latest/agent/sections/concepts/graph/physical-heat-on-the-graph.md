## Physical Heat on the Graph

Color the modules in `/gph` by area or power to see which parts of the design contribute most. The graph uses the saved synthesis and power results shown in the [`/phy` pane](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/phys/#browse-the-model-in-the-hub).

- Turn on `heat` in the header to load the model.
- Choose `cells`, `area`, `leakage`, `dynamic`, or `total` from `metric`. Choose an artefact directory from `run` or open `/gph?dir=<phys dir>` for that run. If the run has no manifest or lies outside the project, the current model stays open and the status line shows why the selection failed.
- Read the selected metric on each node. Hover for all metrics or open the inspector for the full row. Coverage and heat share the node color, so enabling one turns off the other.

Cells and area are counted once per module definition; power is summed over every instantiation. Do not add cells or area to power, and do not divide power by area. Power is attributed by instance path, so an incomplete design tier degrades it; see [Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#graph-pane-heat-attributes-a-leaf-to-the-nearest-instance-the-graph-knows).

A `phys-focus` from a script turns heat on, loads the model if needed, and highlights the node:

```bash
rb hub send phys-focus module:dma_engine --metric area
```
