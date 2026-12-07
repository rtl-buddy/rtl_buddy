## Check how the trace was used

OpenROAD can read a pin's value from the trace and still not use it in `report_power`. Its `Annotated N pin activities.` line and `report_activity_annotation` count the pins the trace named, not the activities the analysis used. So after the analysis, a SAIF or VCD run records both:

- `activity_annotation`: the `report_activity_annotation` counts, such as `{"saif": 16, "unannotated": 0}`.
- `activity_origins`: how many pins took their activity from each origin as `report_power` used it. The pins are the top-level ports and every leaf-instance pin except power and internal pins, the set `report_activity_annotation` counts. `saif` or `vcd` is the trace, `propagated` is derived from other pins, `clock` is the SDC clock's rate, `input` is the default input rate, and `unknown` is no activity at all, which counts as zero.
- `activity_unused`: the pins the trace annotated whose activity came from elsewhere, other than the clock pins. It gives the count, the number annotated, the count per origin and the first five pin names.
- `activity_annotated_clock`: the annotated pins that take the SDC clock's rate in place of the trace's. A SAIF run compares them with the SAIF; see [Check the trace's clock rates](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#check-the-traces-clock-rates).

When `activity_unused` is not zero, the run warns (`power.trace_activity_unused`):

```text
power run "demo_power_saif": 4 of the 16 pins the SAIF annotated do not take that activity in report_power (unknown: 4) — m, um/Q, uo/A, uo/Y. ...
```

This warning leaves the verdict unchanged. Check whether the named pins belong to a RAM or another macro whose outputs OpenROAD leaves at zero activity. [Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#annotated-activity-on-a-macros-outputs-is-not-used)

Look for the fields in `--machine` output. `activity_annotation.rpt` lists the smaller of the annotated and unannotated pin sets. If another input also annotated pins, it lists the annotated pins with their sources. `activity_census.rpt` lists per-origin counts, plus the origin, density and duty for pins that got their activity from somewhere other than the trace or propagation. On a multi-corner platform the census reads the corner with the highest total. Set `activity.origin-census: false` to skip the per-pin census and the clock-rate check while keeping the counts.
