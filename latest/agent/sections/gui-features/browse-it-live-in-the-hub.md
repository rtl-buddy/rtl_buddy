## Browse it live in the hub

[Open the template schematic in the hub](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/hub/#quick-start), then run `uv run rb graph build` from the template root to fill the graph. The other views use saved coverage, synthesis and power results. Run those steps and reload the hub landing page to enable their cards. [Measure coverage](https://rtl-buddy.github.io/rtl_buddy/latest/tour/#measure-coverage) · [Synthesize](https://rtl-buddy.github.io/rtl_buddy/latest/tour/#synthesize) · [Analyze power](https://rtl-buddy.github.io/rtl_buddy/latest/tour/#analyze-power)

![Hub start page with cards for the schematic, graph, coverage, and area and power](../static/img/tour/hub-index.png)

### Follow a block in the schematic

Expand `u_compute` in the instance tree to find the ALU. Turn on the coverage overlay to see which blocks have measured results. The ALU is green in the example because the coverage run exercised all its measured lines.

![Schematic of the ALU subsystem with a green coverage overlay on the ALU](../static/img/tour/hub-sch.png)

### Find the tests connected to a design

The graph connects requirements, design files, and tests. Select a module to see those connections. With the schematic and editor connected to the hub, the selection highlights the block and opens its source.

![Graph showing the requirements, design files, and tests for the example project](../static/img/tour/hub-gph.png)

### Find a line your tests missed

In the coverage view, choose a file and look at its source lines. You can see which lines ran for each test and select one to focus it in the other connected views.

![Coverage view showing the ALU tests, source files, and coverage points](../static/img/tour/hub-cov.png)

### See which blocks use the most area and power

Choose a run, then look at the modules ranked by cell count or the instances ranked by power. Use the run selector to see how estimates change with different activity inputs.

![Area and power view showing cell counts, area, and power for the ALU subsystem](../static/img/tour/hub-phy.png)

If you’re debugging an AXI bus, you can also profile its traffic and open an interactive notebook to inspect individual transactions. [Open the transaction notebook](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/axi-profile/#open-the-transaction-notebook)
