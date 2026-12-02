## Troubleshooting

Read `power.log` for tool and input errors, then `power.rpt` for missing or malformed totals. A failed run deletes `power.rpt` and the netlist copy, so it never leaves an earlier run's numbers.

- **`N instance(s) have no Liberty power data and report 0 W`:** see [Read the unpowered-cell warning](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#read-the-unpowered-cell-warning).
- **`N configured macro input(s) not on disk`:** the run stops. Fix the listed `lib-paths` or `lef-paths` on this entry or the upstream run.
- **`Total line of report_power output is NaN/inf`:** OpenSTA converted an activity against a zero clock period. Check that every clock the SDC's I/O delays reference has a finite period; `create_generated_clock` clocks are derived before the activity is read.
- **`N of the M pins the SAIF annotated do not take that activity`:** see [Check how the trace was used](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#check-how-the-trace-was-used).
- **`the SAIF's clock rate exceeds the SDC rate report_power used`** or **`the SAIF switches slower than the SDC clock rate`:** see [Check the trace's clock rates](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#check-the-traces-clock-rates).
- **`power.spef_rejected`:** the SPEF is unreadable or stale and the estimate was used. Rerun `rb pnr`, then the power run.
- **`phys-model.json has no per-instance breakdown`:** the per-instance report was missing or unreadable. Totals are still recorded and the run passes, but `rb phys instance` has nothing for it.
- **`phys-model.json was not written`:** publishing failed. Any model in the directory belongs to an earlier run.
- **Previous run's per-instance rows could not be withdrawn:** the run stops rather than leave stale rows over cleared reports. Fix the error the message names and rerun.
