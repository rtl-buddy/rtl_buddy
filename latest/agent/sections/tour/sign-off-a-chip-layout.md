## Sign off a chip layout

Sign-off checks the layout against manufacturing rules and compares the circuit in the layout with the routed netlist. This example uses the template’s GF180MCU chip for wafer.space. First [build its GDS layout](https://rtl-buddy.github.io/rtl_buddy/latest/wafer-space/#build-the-layout) and [set up the precheck](https://rtl-buddy.github.io/rtl_buddy/latest/wafer-space/#check-the-gds-and-submit-it). Then run the checks from the template root.

```bash
uv run rb signoff demo_wafer_space_chip_0p5x0p5_5v -c signoff/demo_wafer_space_chip/signoff.yaml -l 1000
```

The example run reported `PASS` with seven checks passed. Open `signoff/demo_wafer_space_chip/artefacts/demo_wafer_space_chip_0p5x0p5_5v/result.json` to see each verdict and the paths to its reports.

| What to look for | Example result |
| --- | --- |
| KLayout design-rule, antenna, and density checks | Zero violations |
| Magic design-rule check | Zero violations in this advisory check |
| Layout versus schematic (`lvs`) | No differences between the layout and routed netlist |
| wafer.space `precheck` and `precheck-cob` | Both pass, including the chip-on-board checks |

wafer.space runs its acceptance check when you submit the GDS. [Tape Out on wafer.space](https://rtl-buddy.github.io/rtl_buddy/latest/wafer-space/) · [Sign-off reports](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/signoff/#read-the-results)
