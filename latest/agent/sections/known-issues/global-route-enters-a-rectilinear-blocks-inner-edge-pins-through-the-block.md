## Global route enters a rectilinear block's inner-edge pins through the block

OpenROAD's global router can route through a block to reach an inner-edge pin because it chooses the entry side from the bounding box (OpenROAD#12544). The parent can overflow (`GRT-0116`) or short after detailed routing. Abut the pin to its partner so it needs no route, or use an outer edge. [Use a rectilinear block in a parent](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#build-a-rectilinear-block)
