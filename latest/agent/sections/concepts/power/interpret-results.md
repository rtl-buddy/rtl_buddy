## Interpret results

The summary names the design source and activity source, then reports total, internal, switching, and leakage power in SI units.

On a multi-corner platform the reported watts are those of the worst corner, the one with the highest design total. `worst_corner` names it, `corners` holds every corner's four figures, and `power.rpt`, `power_instances.rpt` and the physical model describe that corner.

A run passes when OpenROAD exits 0, emits no `[ERROR ...]` line, and produces a readable `Total` row for every corner. For a SAIF run, the [clock-rate check](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#check-the-traces-clock-rates) can also fail the run. A run skips when filtered by `reglvl` or when its tool has no backend.
