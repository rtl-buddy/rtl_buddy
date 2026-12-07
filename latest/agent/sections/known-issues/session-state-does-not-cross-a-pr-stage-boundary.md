## Session state does not cross a P&R stage boundary

Staged runs and post-route rounds start new OpenROAD sessions. Tcl procedures, in-memory timing and wire settings, and the resizer's state do not carry over. Put required settings in a `session` hook, and account for their effect on earlier steps. For example, moving `set_wire_rc` from `after-cts` to `session` also changes placement. [Run Tcl hooks](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#run-tcl-hooks)
