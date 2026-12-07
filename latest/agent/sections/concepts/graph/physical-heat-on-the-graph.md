## Physical Heat on the Graph

Open `/gph` and turn on `heat` to color modules by cells, area, leakage, dynamic power, or total power. If no physical results are available, run `rb synth` or `rb power` and reload. Choose the run from the menu or pass `/gph?dir=<phys dir>`. A refused selection keeps the current run and displays its reason. Enabling `heat` turns off coverage coloring.

Read the chosen metric on the node or hover for all metrics. Cells and area count each module definition once. Power sums all its instances, so an incomplete hierarchy can skew the attribution. [Graph heat limitations](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#graph-pane-heat-attributes-a-leaf-to-the-nearest-instance-the-graph-knows)

A `phys-focus` from a script turns heat on, loads the model if needed, and highlights the node:

```bash
rb hub send phys-focus module:dma_engine --metric area
```
