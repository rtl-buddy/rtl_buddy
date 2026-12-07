## Sign off a chip layout

Sign-off checks the layout against manufacturing rules and compares the circuit in the layout with the routed netlist. This example uses the template’s GF180MCU chip for wafer.space. First [build its GDS layout](https://rtl-buddy.github.io/rtl_buddy/latest/wafer-space/#build-the-layout) and [set up the precheck](https://rtl-buddy.github.io/rtl_buddy/latest/wafer-space/#check-the-gds-and-submit-it). Then run the checks from the template root.

```bash
uv run rb signoff demo_wafer_space_chip_0p5x0p5_5v -c signoff/demo_wafer_space_chip/signoff.yaml -l 1000
```

The example reports seven passing checks, including DRC, LVS, and the wafer.space precheck. Open `signoff/demo_wafer_space_chip/artefacts/demo_wafer_space_chip_0p5x0p5_5v/result.json` for the individual verdicts and report paths. For GDS submission and the shuttle’s acceptance check, see [Tape Out on wafer.space](https://rtl-buddy.github.io/rtl_buddy/latest/wafer-space/).
