---
description: Explore simulation waveforms, design diagrams, routed layouts, and the hub’s connected browser and editor views on the RTL Buddy example project.
---

# GUI Features

Open a saved test waveform, see how the blocks in a design connect, or explore coverage and power in your browser. The pictures use the same example project as the [Features Tour](tour.md). You can browse them here or [set up the project](tour.md#follow-along) to try the steps yourself.

## Look at the waveform

In Surfer, follow the ALU’s `op`, `a`, and `b` inputs, then look at the result `y` and the mismatch counter. To load the groups shown here, save a copy of `verif/demo_tiny_alu/tb_top.surfer` as `verif/demo_tiny_alu/basic.surfer` before opening the waveform.

Install the RTL Buddy build of Surfer. From the template root, open the trace from the `basic` test. If you have not run the test yet, `rb wave` runs it in debug mode to create a trace. [Install Surfer](concepts/wave.md#install-surfer)

```bash
(cd verif/demo_tiny_alu && uv run rb wave basic)
```

![The basic test in Surfer, with groups for ALU inputs, result and flags, and scoreboard counters](../static/img/tour/wave-tiny-alu-basic.png)

## Draw the hierarchy

A block diagram shows where the test data goes in the larger ALU example. Follow the path from the processor interface through the handshake and FIFO to the ALU, then back through the return handshake.

The template includes the hierarchy renderer. Install [Graphviz](concepts/hier.md#install-the-renderer) to turn its output into a PNG. Run the commands below from the template root to write `design/demo_tiny_alu_subsys/subsys.png`.

```bash
(
  cd design/demo_tiny_alu_subsys &&
    uv run rb hier demo_tiny_alu_subsys_top --format dot --block-diagram > subsys.dot &&
    dot -Tpng subsys.dot -o subsys.png
)
```

![Block diagram of the ALU subsystem showing the processor interface, clock crossings, and compute block](../static/img/tour/subsys-block-diagram.png)

## Look at the routed layout

Install KLayout and [place and route the example](tour.md#place-and-route). Run the command below from the template root to export the layout and a picture of it.

```bash
uv run rb pnr-export demo_tiny_alu_subsys_pnr_nangate45 -c pnr/demo_tiny_alu_subsys/pnr.yaml -l 1000 --png
```

Open the PNG in `pnr/demo_tiny_alu_subsys/artefacts/demo_tiny_alu_subsys_pnr_nangate45/`. [GDS and PNG output](concepts/pnr.md#stream-out-gds-and-png)

![KLayout view of the routed ALU subsystem on Nangate45](../static/img/tour/subsys-nangate45-routed.png)

## Browse it live in the hub

Open the hub to explore the design in a browser. Select a block in the schematic and the connected views can follow that selection. Put Verible's `verible-verilog-syntax` on `PATH` before starting. From the template root, build the design graph and start the hub. [Check the renderer setup](concepts/hier.md#install-the-renderer)

```bash
uv run rb graph build
uv run rb hub start --serve-viewer --model demo_tiny_alu_subsys_top \
    --models-file design/demo_tiny_alu_subsys/models.yaml
```

Open the local URL printed by `rb hub start`. The schematic and graph can use the design files you already have. To fill the coverage and area and power views, measure coverage and run synthesis and power analysis. Reload the landing page after the runs finish if a card is still disabled. [Measure coverage](tour.md#measure-coverage) · [Synthesize](tour.md#synthesize) · [Analyze power](tour.md#analyze-power)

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

If you’re debugging an AXI bus, you can also profile its traffic and open an interactive notebook to inspect individual transactions. [Open the transaction notebook](concepts/axi-profile.md#open-the-transaction-notebook)

## Annotate your editor

Install the [Neovim integration](concepts/wave.md#install-the-nvim-integration) to see signal values alongside your source. In Surfer, choose **Go to declaration** on a signal. Neovim opens its declaration and shows its value at the waveform cursor.

![Neovim showing the waveform value 8’h46 beside the declaration of y](../static/img/tour/nvim-wave-annotation.png)

With the hub connected, you can also select a schematic block to open its source. After synthesis, the editor can show a module’s cell count and area alongside its declaration. [Navigate and annotate signals](concepts/wave.md#navigate-and-annotate-signals)

![Neovim showing the synthesized cell count and area of the compute module](../static/img/tour/nvim-phys-annotation.png)

## Where to next?

- [Features Tour](tour.md) shows how to generate the results you see here.
- [Hub](concepts/hub.md) shows how to connect the views in your own project.
