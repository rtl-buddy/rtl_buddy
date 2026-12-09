## Waive a reviewed finding

When you have reviewed a finding and decided to accept it, add a line to the waiver file named by `waivers`. Each line gives a rule identifier or `*`, a regular expression that matches the instance path, and the reason.

```text
waive CDC-003 .*u_sync_empty\..*  FIFO empty comparator feeds the status synchronizer; see design note
```

A waived finding moves from `violations` to `suppressed` in `cdc.json` and still appears in the results row, so a reviewer can see what was accepted and why. Keep the waiver file under version control beside the SDC.
