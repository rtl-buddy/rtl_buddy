## Fix an antenna violation

`rb pnr` repairs antennas after routing but passes with a violation left over; the precheck then fails on it. Look for `VIOLATED` in the run's `drt_antennas.rpt`. Reducing the routing capacity of the layers usually spreads the wires enough, for example with the run key `routing-layer-adjustment: 0.1`; see [Tune global routing](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#tune-global-routing) and [Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#an-antenna-violation-left-after-repair-does-not-fail-rb-pnr).
