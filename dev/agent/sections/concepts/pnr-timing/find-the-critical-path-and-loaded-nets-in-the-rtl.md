## Find the critical path and loaded nets in the RTL

The final reports write `worst_paths.rpt` and `fanout.rpt`, which name RTL signals so you can find the slow path and the heavily loaded nets in your source.

`worst_paths.rpt` gives each path group's worst setup path: its slack, logic levels, startpoint and endpoint. `timing.rpt` holds the full path.

- Path groups are one per capture clock, `asynchronous` for recovery and removal checks, and any `group_path` groups.
- Logic levels count the cells between the startpoint's and endpoint's cells, neither counted, buffers and inverters included; the file says how many are buffers or inverters.
- On a multi-corner platform every group is timed at the setup-critical corner (worst setup slack), which the file names. With an SDC mode per corner, the groups are that corner's mode's.

`fanout.rpt` lists the `report-fanout-nets` (default 10) highest-fanout signal nets, highest first, with their drivers.

- Fanout is the net's sink pins: instance inputs and output ports. A pin count compares across PDKs, where delays do not.
- It excludes supply nets, clock nets (the STA clock network and nets CTS built) and reset-tree nets, which reach a register's asynchronous set or clear pin through any buffers and inverters.

Look for a top-level port, named instance pin, or net from the design. A path endpoint may name the register's output when it has one non-clock Liberty clock-to-output arc. When none of these names resolves, the report uses Yosys `src` to show the source location or marks the raw OpenROAD name `(unresolved)`. For inserted drivers it traces through buffers and inverters, recording the distance and any inversion.

`worst_path_resolved` is `false` unless both ends resolve. A value that could not be computed is `unavailable` in the report and absent in the result. If the report itself fails, `pnr.path_report_failed` warns and the result omits its fields without changing the verdict.
