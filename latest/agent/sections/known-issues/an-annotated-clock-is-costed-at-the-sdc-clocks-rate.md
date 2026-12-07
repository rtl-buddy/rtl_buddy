## An annotated clock is costed at the SDC clock's rate

OpenROAD can account for a slow or stopped simulated clock at its SDC rate. Check `activity_clock_rate` after a SAIF run. Align the testbench clock with the SDC and recapture, or choose the [clock-rate policy](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#check-the-traces-clock-rates) appropriate to the measurement. Convert VCD to SAIF to run the check. Keep the clock in the SDC so timing still uses the required constraints.
