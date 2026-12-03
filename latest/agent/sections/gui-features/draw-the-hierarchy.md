## Draw the hierarchy

A block diagram shows where the test data goes in the larger ALU example. Follow the path from the processor interface through the handshake and FIFO to the ALU, then back through the return handshake.

The template includes the hierarchy renderer. Install [Graphviz](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/hier/#install-the-renderer) to turn its output into a PNG. Run the commands below from the template root to write `design/demo_tiny_alu_subsys/subsys.png`.

```bash
(
  cd design/demo_tiny_alu_subsys &&
    uv run rb hier demo_tiny_alu_subsys_top --format dot --block-diagram > subsys.dot &&
    dot -Tpng subsys.dot -o subsys.png
)
```

![Block diagram of the ALU subsystem showing the processor interface, clock crossings, and compute block](../static/img/tour/subsys-block-diagram.png)
