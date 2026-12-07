## Meet the example chip

The rtl_buddy project template includes wafer.space’s example RTL, pad-level counter test, and configurations for layout and sign-off. [rtl_buddy project template](https://github.com/rtl-buddy/rtl-buddy-project-template) · [wafer.space reference design](https://github.com/wafer-space/gf180mcu-project-template)

We’ll use the smallest slot (`0p5x0p5`) and the foundry’s 5 V libraries (`5v`). In `design/demo_wafer_space_chip/`, `chip_top.sv` connects the pads around the die to `chip_core.sv`. The core contains a 38-bit counter and two SRAMs. On a rising clock edge, reset clears the counter. With reset released, the counter advances when all four digital inputs are high. The test observes the result through the bidirectional pads, which the example configures as outputs.
