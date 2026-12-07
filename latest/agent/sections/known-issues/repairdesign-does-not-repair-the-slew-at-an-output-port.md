## `repair_design` does not repair the slew at an output port

A long net to an output can remain slow even with `set_max_transition` on the port. Without an SDC limit the port does not appear in the counts. Set the limit and use `buffer-ports: {outputs: true, hold-outputs-at-pins: true}`. [Output slew](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#check-and-repair-slew-at-output-ports)
