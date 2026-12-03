## OpenROAD drops constant assigns inside submodules

A constant `assign` inside a submodule can disappear when OpenROAD links a hierarchical netlist. A pad enable or other input then floats in the routed netlist. Check with gate-level simulation or whole-chip LVS. Flatten in synthesis with `tool_overrides: {yosys: {synth_args: "-flatten"}}` so P&R can tie the constant off. rtl_buddy#1132 tracks this.
