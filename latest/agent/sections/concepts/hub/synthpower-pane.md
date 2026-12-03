## Synth+power pane

After `rb synth` or `rb power`, open `/phy` to see the cells, area, and power reported for your design. Select a module to focus the graph or an instance to select it in the schematic. A selection from another view highlights the matching instance row.

Choose `cells`, `area`, `leakage`, `dynamic`, or `total`. `dynamic` is internal plus switching power. The header shows the flow’s total beside the sum of the rows and flags a disagreement.

If you only have synthesis or power results, you can still browse those figures. The pane names the command that produces the missing results. To pair measurements from both runs, synthesize and run `rb power` on that netlist. Power from a routed database (`netlist-source: pnr`) stays separate.

`GET /phy.json` uses the same data as `rb phys summary` and returns all rows for sorting and filtering in the browser. It returns 404 with a command hint when the project has no `phys-manifest.json`. [Physical Metrics](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/phys/)

### Select a run

The run dropdown in the pane header lists the 50 newest runs. `/phy.json` follows the newest run; `/phy.json?dir=<project-relative phys_dir>` selects another.

- A `dir` outside the project root returns 403, and a directory with no `phys-manifest.json` returns 404 and names `rb phys runs`.
- A refused selection keeps the current run on screen and reports the refusal in the status line.
