## OpenROAD's legalizer blocks a rotated macro's unrotated footprint

The default legalizer can reject cells in the unrotated footprint of a macro turned by 90 degrees (OpenROAD#11735). RTL Buddy keeps that footprint empty during global placement by default. For macros turned by a floorplan entry or early hook, use `placement.rotated-macro-footprint: diamond-legalizer` to legalize using the actual footprint. It overrides the stage's `placement.legalizer`. Set `none` to disable both workarounds.
