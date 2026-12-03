## Global route enters a rectilinear block's inner-edge pins through the block

OpenROAD's global router decides which side of a block a pin is entered from by the block's bounding box (OpenROAD#12544). A pin on an inner edge of a [rectilinear block](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/pnr/#build-a-rectilinear-block) is then entered from the far side, through the block, and the parent overflows (`GRT-0116`) or shorts after detailed route. A pin that abuts its partner across the seam needs no route and is unaffected. Abut such pins, or keep the block's pins on its outer edges.
