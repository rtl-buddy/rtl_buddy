## Check the trace's clock rates

If a clock stops in simulation or runs at a different rate, check which rate OpenROAD used for power. Pins on the SDC clock network that have no propagated activity use the SDC clock period, at two transitions per period. `report_activity_annotation` can still count them as trace-annotated. A clock network reached by a data input, such as the output of a clock-gating cell, can receive propagated activity.

A SAIF run compares each pin in `activity_annotated_clock` with the SAIF's own record for it. The SAIF's transition density is `TC` over `DURATION` times `TIMESCALE` and its duty `T1` over `DURATION`, as `read_saif` computes them. A pin disagrees when the two densities differ by more than `activity.clock-rate-tolerance` (default `0.1`, 10%) of the rate `report_power` used. The default allows for a trace that is not a whole number of periods long or whose clock starts after a short window; a stopped clock, or one at half or twice the SDC rate, is far outside it.

A disagreement has a direction:

- **above**: the SAIF's clock is faster than the SDC's. `report_power` costs the clock network at the slower SDC rate, so the watts understate the workload.
- **below**: the SAIF's clock is slower, stopped or gated at its source. The watts overstate the workload.

The result is `activity_clock_rate`:

| Field | Meaning |
| --- | --- |
| `tolerance` | The tolerance applied |
| `compared` | Annotated clock pins compared with their SAIF record |
| `mismatched`, `mismatched_above`, `mismatched_below` | Compared pins that disagree, in all and in each direction |
| `unmatched` | Annotated clock pins with no single SAIF record rb could find; not compared, and never counted as agreeing |
| `groups` | One entry per rate used: `clocks` (the SDC clocks of that period), `used_density` and `used_duty`, the same four counts, the SAIF's `trace_density_min` and `trace_density_max` over the compared pins, and up to five mismatched `examples` per direction with the SAIF's `density` and `duty` and the `direction` |

Densities are transitions per second. `activity.clock-rate-check` decides what a disagreement does:

| Value | Above (watts understate) | Below (watts overstate) |
| --- | --- | --- |
| `fail-above` (default) | The run fails | The run passes with a warning |
| `fail` | The run fails | The run fails |
| `warn` | The run passes with a warning | The run passes with a warning |
| `off` | No comparison and no `activity_clock_rate` | |

The description names the clocks and both rates. The `power.trace_clock_rate_mismatch` event records `direction`, `action` (`fail` or `warn`), and `check` for each direction. When the check fails, read `activity_annotation.rpt` and `activity_census.rpt` for evidence. The run withholds the watts and physical model. `xfail` applies as for any other design failure.

The clock-rate check requires SAIF and the activity origin census. With VCD or `activity.origin-census: false`, the default check skips. An explicit `activity.clock-rate-check: fail-above` or `fail` fails setup in either case. Neither option is in the options digest because neither changes the watts.

When a clock disagrees:

- If it should run at the SDC period, align the testbench clock with the SDC and capture the trace again.
- If the stopped or slower clock is the workload being measured, the totals overstate what that clock's network and the registers it clocks burn, which `power.rpt` books under `Clock` and `Sequential`. rb has no workaround: deleting or redefining the clock in the SDC would change the timing constraints the analysis also uses.

Look for `power.trace_clock_rate_unchecked` if some pins could not be compared. The check matches SAIF `NET` records below `activity.scope` after removing name escapes. Missing or conflicting records count in `unmatched`, as do all pins if the trace changed after OpenROAD read it. Unmatched pins warn without changing the verdict.

A VCD run records no `activity_clock_rate`: OpenROAD reads the VCD itself, and rb does not read it again for the per-pin rates. Convert the waveform with [`rb saif`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#capture-saif-activity) to have the clock rates checked.
