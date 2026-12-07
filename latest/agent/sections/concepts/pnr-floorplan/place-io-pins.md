## Place IO pins

`floorplan.pins` places IO pins by port name or glob:

```yaml
    floorplan:
      pins:
        - {names: [req_*, clk], side: left}
        - {names: rsp_*, side: right, start: 10, end: 80}   # die µm along the edge
        - {names: pwdata, side: top, group: true, order: true}
        - {names: irq, location: [0, 42.5], layer: met3, size: [0.3, 0.6]}
```

- A `location` places one exact pin, moved onto the nearest die edge and routing track; `pin-snap: false` keeps its centre.
- Exact pins go first, and side and group rules skip them. When every signal port has an exact pin, `place_pins` is skipped.
- A name that matches no port fails the run.
- `pins-file` takes a planner's YAML or JSON list of exact pins and `floorplan.pins` entries.
- `pins-complete: true` fails the run (`fail_stage: pins_complete`) when a signal port has no entry, more than one exact pin, or no exact pin and several side or group rules.
- After routing, located macros, pads and exact pins are compared with the routed DEF; a moved one fails with `fail_stage: routed_check`.

For other pin Tcl, such as `-mirrored_pins` or `exclude_io_pin_region`, set `pin-constraints: pins.tcl` on the run; it is sourced just before pin placement. Do not constrain a port with an exact pin there (`PPL-0107`). Pin commands do not belong in the SDC, which is read before the die exists.

On an [outline die](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-floorplan/#build-a-rectilinear-block), give pins exact `location` entries, including for inner edges. With no `layer`, the pin uses the layer for the nearest outline edge. A supplied `layer` must run across that edge. If edges are equally near, a vertical edge wins, then the lower edge coordinate, then the lower span.

The default `pin-snap: true` puts the pin's outer side on the edge. It uses the nearest track where the pin fits, with both ends on the manufacturing grid. The manufacturing grid takes precedence if the two disagree. If the pin cannot fit, move it to a longer edge or reduce its `size`. Check clearance from power-grid shapes yourself. Set `pin-snap: false` to keep the requested centre.

Use `group: true` without `side` to group pins on an outline die. `side` rules fail to load, and OpenROAD's `set_io_pin_constraint -region` cannot constrain that die in `pin-constraints`. A rectangular die with an outline core supports side rules and OpenROAD's usual pin snapping.
