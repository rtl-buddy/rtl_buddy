## Annotated activity on a macro's outputs is not used

OpenROAD can give a macro's annotated outputs and their loads zero activity if its Liberty has clock-to-output arcs and lacks an `ff` or `latch` group. Disabling timing on the arcs does not fix it. Check `power.trace_activity_unused` or `activity_unused` before relying on the total. The same issue applies to a hardened block's timing abstract. [Trace results](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#check-how-the-trace-was-used)
