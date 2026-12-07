## An antenna violation left after repair does not fail `rb pnr`

Before sign-off, look for `VIOLATED` in the run’s `drt_antennas.rpt`. `rb pnr` can report `PASS` when antenna violations remain after repair. A sign-off antenna check or a shuttle’s precheck fails on them. To spread out the wires, reduce the routing layers’ capacity with `routing-layer-adjustment`. rtl_buddy#1133 tracks this issue.
