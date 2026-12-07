## Use a rectilinear block in a parent

When you harden a block with an outline die, the abstract LEF keeps the bounding-box `SIZE` and uses polygons for the outline obstructions. Add an `OVERLAP` layer to the technology LEF so the parent's row cutting, macro placement checks, and blockage checks see the notch. This lets you locate another macro in the notch. RTL Buddy checks other macros by their bounding boxes. [Build a rectilinear block](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-floorplan/#build-a-rectilinear-block)

```text
LAYER OVERLAP
  TYPE OVERLAP ;
END OVERLAP
```

If the layer is missing, the hardening run warns `pnr.abstract_no_overlap_layer` and the parent uses the block's bounding box. Global placement and `macro-cell-halo` use the bounding box even with the layer, so standard cells stay out of the notch. Abut inner-edge pins to their partners or place the pins on outer edges. [Global routing limitation](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#global-route-enters-a-rectilinear-blocks-inner-edge-pins-through-the-block)
