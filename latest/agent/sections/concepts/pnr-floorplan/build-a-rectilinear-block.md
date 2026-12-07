## Build a rectilinear block

Use a rectilinear outline, such as an L, to leave room for a neighbouring block. In the run's `pnr.yaml`, list the die and core vertices in µm. This example places `dout[0]` on the notch's vertical edge.

```yaml
    floorplan:
      die-area:  [[0, 0], [25.92, 0], [25.92, 10.8], [12.96, 10.8], [12.96, 21.6], [0, 21.6]]
      core-area: [[1.08, 1.08], [24.84, 1.08], [24.84, 9.72], [11.88, 9.72], [11.88, 20.52], [1.08, 20.52]]
      pins:
        - {names: "dout[0]", location: [12.96, 15.0]}
```

- List vertices in clockwise or counterclockwise order from any corner. Edges must be horizontal or vertical and cannot cross. A four-vertex outline loads as a rectangle. You can mix an outline with a rectangle.
- Set `core-area` within the die. The core can share an inner edge with the die or be inset from it. OpenROAD builds rows on the site and row grid, and RTL Buddy checks the core those rows form. Put `core-area` on that grid to match the requested outline to the rows.
- Rows, taps, endcaps, tracks, and the power grid follow the core outline. A `pdn.ring` must fit the narrowest core-to-die gap. RTL Buddy checks the requested outlines at load and the built core after floorplan initialisation.
- In final and stage reports, use the `rb: core outline area ... utilization ...` line to read utilization for the built core. OpenROAD's `report_design_area` uses the bounding box.

See [Place IO pins](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-floorplan/#place-io-pins) for outline edges and [Use a rectilinear block in a parent](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-hierarchy/#use-a-rectilinear-block-in-a-parent) if you plan to harden the block.
