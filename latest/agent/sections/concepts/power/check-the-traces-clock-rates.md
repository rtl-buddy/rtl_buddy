## Check the trace's clock rates

OpenSTA does not take an SDC clock network's activity from the trace. When it builds the activities `report_power` uses, it seeds none at a clock's source (`Power::seedActivities` in OpenSTA's `power/Power.cc`), and a clock-network pin that propagation never sets gets the clock's own rate, two transitions per period (`Power::findActivity`). A clock that the trace has stopped, or running at another frequency than the SDC's, is therefore costed as running at the SDC period, while `report_activity_annotation` counts its pins as annotated. A clock network that a data input reaches, such as the output of a clock-gating cell, takes propagated activity and is not affected.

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

Each direction with disagreeing pins logs one `power.trace_clock_rate_mismatch` event, at ERROR when it fails the run and at WARNING otherwise, with its `direction`, the `action` taken (`fail` or `warn`) and the `check` in force. A run can fail on its faster pins and warn about its slower ones. A passing run with disagreeing pins says so in its description:

```text
power run "demo_power_saif": on 4 of the 4 SAIF-annotated clock pins the SAIF switches slower than the SDC clock rate report_power used, by more than 10%: clk, out at 2e+08/s where the SAIF has 0/s (clk, clkout, uclk/A, uclk/Y) — the watts overstate the workload, and the run passes with this warning (activity.clock-rate-check: fail-above). ...
```

A failing run names the clocks and both rates in its description, such as `the SAIF's clock rate exceeds the SDC rate report_power used by more than 10% on 4 SAIF-annotated clock pin(s), so the watts understate the workload (clk, out: SAIF 4e+08/s, used 2e+08/s); activity.clock-rate-check: fail-above`. The watts and the physical model are not published; `activity_annotation.rpt` and `activity_census.rpt` stay. `xfail` applies as to any other design failure.

The default fails only where the reported watts are too low for the simulated workload, which a sign-off reading of the totals would miss. A slower or stopped clock overstates them, the safe side, and a testbench run at a slower clock than the SDC is common, so it warns. Set `fail` where the watts must describe the workload in both directions, or `warn` to measure with the SDC's clock rates on purpose.

Upgrading: a SAIF run whose testbench clock is faster than its SDC clock passed before the check existed and now fails. Align the testbench clock with the SDC and capture the trace again, or set `activity.clock-rate-check: warn` on the run.

A VCD run, or a run with `activity.origin-census: false`, cannot be checked. Unset, the check skips it and the run behaves as before; a written `fail-above` or `fail` fails setup instead, so a gate that cannot run never reads as one that passed. Neither option is in the options digest, since neither changes the watts.

When a clock disagrees:

- If it should run at the SDC period, align the testbench clock with the SDC and capture the trace again.
- If the stopped or slower clock is the workload being measured, the totals overstate what that clock's network and the registers it clocks burn, which `power.rpt` books under `Clock` and `Sequential`. rb has no workaround: deleting or redefining the clock in the SDC would change the timing constraints the analysis also uses.

rb reads the SAIF as `read_saif` does: `NET` records, not `PORT`, of the instances below `activity.scope`, with escapes removed from names on both sides. A pin it cannot find one record for, or that two records with different values name, counts in `unmatched`, as does every pin when the SAIF changed after OpenROAD read it. The run warns (`power.trace_clock_rate_unchecked`) but does not fail, in any mode: an unmatched pin is a check rb could not make, not a disagreement. The pass over the SAIF costs about 3 µs per record, 1.5 s for a 490,000-pin trace.

A VCD run records no `activity_clock_rate`: OpenROAD reads the VCD itself, and rb does not read it again for the per-pin rates. Convert the waveform with [`rb saif`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#capture-saif-activity) to have the clock rates checked.
