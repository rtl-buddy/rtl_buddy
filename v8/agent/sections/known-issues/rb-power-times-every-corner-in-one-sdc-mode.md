## rb power times every corner in one SDC mode

To get a power estimate with one corner’s own timing constraints, run `rb power` on a single-corner platform and set `constraints:` to `<top>.<corner>.routed.sdc`. On a multi-corner platform, `rb power` reads one SDC and the routed SPEF once for all corners. The default SDC is the P&R run’s `<top>.routed.sdc`, so every corner uses the primary corner’s generated-clock latencies. The corners after the first reuse the first corner’s reduced parasitics.
