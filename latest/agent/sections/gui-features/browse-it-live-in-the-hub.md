## Browse it live in the hub

Open the hub to explore the design in a browser. Select a block in the schematic and the connected views can follow that selection. From the template root, build the design graph and start the hub.

```bash
uv run rb graph build
uv run rb hub start --serve-viewer --model demo_tiny_alu_subsys_top \
    --models-file design/demo_tiny_alu_subsys/models.yaml
```

Open the local URL printed by `rb hub start`. The schematic and graph can use the design files you already have. To fill the coverage and area and power views, measure coverage and run synthesis and power analysis. Reload the landing page after the runs finish if a card is still disabled. [Measure coverage](https://rtl-buddy.github.io/rtl_buddy/latest/tour/#measure-coverage) · [Synthesize](https://rtl-buddy.github.io/rtl_buddy/latest/tour/#synthesize) · [Analyze power](https://rtl-buddy.github.io/rtl_buddy/latest/tour/#analyze-power)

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
