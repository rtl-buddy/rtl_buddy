## An antenna violation left after repair does not fail `rb pnr`

`rb pnr` repairs antennas after routing but passes when violations remain. They are in the run's `drt_antennas.rpt` as `VIOLATED` lines; a sign-off antenna deck or a shuttle's precheck fails on them. Reduce the routing layers' capacity with `routing-layer-adjustment` to spread the wires, or check the report before sign-off. rtl_buddy#1133 tracks this.
