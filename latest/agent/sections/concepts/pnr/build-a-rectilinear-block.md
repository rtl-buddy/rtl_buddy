## Build a rectilinear block

A block whose outline is not a rectangle, such as an L that leaves room for a neighbour, gets a polygon die and core. Give `die-area` and `core-area` as outlines, lists of `[x, y]` vertices in die µm:

```yaml
    floorplan:
      die-area:  [[0, 0], [25.92, 0], [25.92, 10.8], [12.96, 10.8], [12.96, 21.6], [0, 21.6]]
      core-area: [[1.08, 1.08], [24.84, 1.08], [24.84, 9.72], [11.88, 9.72], [11.88, 20.52], [1.08, 20.52]]
      pins:
        - {names: "dout[0]", location: [12.96, 15.0]}   # on the inner vertical edge
```

- Each edge is horizontal or vertical, the outline does not cross itself, and the vertices go round it in either direction from any corner. A four-vertex outline is a rectangle and loads as one; a rectangle beside an outline counts as its four corners.
- `core-area` sets the core's inset on every edge, the inner edges included; rb derives nothing. An inner edge may sit on the die's, which keeps rows up to the notch, or be inset like the outer ones. The core must lie inside the die. OpenROAD fits the rows to the site and row grid within it, and the core outline rb checks against is the outline of those rows; put `core-area` on that grid to make the two the same.
- Rows, tap and endcap cells, tracks and the power grid follow the core outline, and nothing lands in the notch. A `pdn.ring` must fit in the narrowest core-to-die gap; rb checks the requested outlines at load and the built core outline after `initialize_floorplan`.
- A `location` pin without a `layer` takes the pin layer of the nearest outline edge, inner edges included. With `pin-snap` (the default) rb moves the pin onto that edge, its outer side on the edge, and onto a track and the manufacturing grid, as `-force_to_die_boundary` does on a rectangle, keeping the pin within the edge; it does not move the pin off power-grid shapes. A pin longer than its edge fails the run. A `layer` whose preferred direction runs along that edge fails the run. `pin-snap: false` keeps the centre where it is.
- On an outline die, `side` rules fail at load, since OpenROAD cannot constrain pins to a region of a polygon die and its sides name only the bounding box; use `location` pins and `group: true` without a side. A `pin-constraints` file must not use `set_io_pin_constraint -region` either. A rectangular die around an outline core keeps `side` rules and OpenROAD's own pin snapping.
- A located macro must lie inside the core outline, and after macro placement every macro must, or the run fails naming it.
- OpenROAD's `report_design_area` divides by the core's bounding box. The final and stage reports follow it with an `rb: core outline area ... utilization ...` line on the area of the built core outline.

A block hardened on an outline die gets an abstract LEF that keeps `SIZE` at the bounding box and writes the outline as polygon obstructions. When the technology LEF declares an `OVERLAP` layer, it also writes the outline there, and a parent then sees the notch:

- rb's macro checks count such a `blocks:` entry by its `OVERLAP` outline, so a parent may locate another macro in the notch, and a blockage there passes the keep-out check. Every other macro counts as its bounding box.
- OpenROAD's `cut_rows` keeps the parent's rows in the notch.

Without an `OVERLAP` layer, `rb pnr` warns `pnr.abstract_no_overlap_layer` and the parent treats the block as its bounding box. Add the layer to the technology LEF, as in ASAP7's commented-out entry:

```
LAYER OVERLAP
  TYPE OVERLAP ;
END OVERLAP
```

At the parent, OpenROAD still treats a rectilinear block as its bounding box in global placement and in rb's macro cell halo, so standard cells stay out of the notch. Global route enters a pin on an inner edge of a rectilinear block from its bounding box side, through the block, unless the pin abuts its partner ([Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#global-route-enters-a-rectilinear-blocks-inner-edge-pins-through-the-block)).
