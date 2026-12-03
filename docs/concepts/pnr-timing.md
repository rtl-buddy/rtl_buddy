---
description: Read place-and-route timing and electrical reports, set up timing corners, and tune placement, clock trees, and routing.
---

# Improve Placement, Timing, and Routing

Start with a [completed P&R run](pnr.md#interpret-results). Check setup and hold slack, routing violations, and electrical limits in its reports. Use the failing metric to choose where to work. Verify the timing inputs and wire estimates first. If the inputs are correct, tune the stage that produces the problem and compare the same report after rerunning.

## Set wire RC

Set the PDK's `layer-rc-tcl` so placement, CTS and repair see real wire delay. Without it they see the technology LEF's layer RC, which is zero on most open PDKs, and the routed design can fail hold that repair never saw.

Setup repair cannot run on zero wire RC: OpenROAD stops with `RSZ-0089`, and the description names the cause and both fixes. Three steps repair setup by default, as in ORFS, and without wire RC all three must be off:

- `floorplan-setup-repair: false`
- `post-cts-setup-repair: false`
- `global-route-repair` without `setup-margin`, such as `{hold-margin: 0}`, or `null`

rb warns `pnr.no_wire_rc` and qualifies the `PASS` when the PDK sets no `layer-rc-tcl`, or `pnr.log` has `EST-0018` (zero wire capacitance) or `CTS-0104` (zero clock wire RC). `session` hooks may set the wire RC instead. Each session then checks after the hooks that every corner has signal and clock wire capacitance, and the run is not qualified when every check passes.

For sky130hd, copy the `set_layer_rc` lines of OpenROAD's `test/sky130hd/sky130hd.rc` and pick the wire layers:

```tcl
set_layer_rc -layer met1 -capacitance 1.72375E-04 -resistance 8.929e-04
# ... one line per layer and via
set_wire_rc -signal -layer met2
set_wire_rc -clock -layer met5
```

The default [global-route repair](#repair-timing-after-routing) repairs again on the global-route estimate, which sees wire length that placement estimates miss.

## Sign off at several corners

Give a platform `corners: [tt, ss, ff]` instead of `corner:` to time and repair every corner in one OpenROAD session, so repair and the final reports see them all.

- CTS uses the first corner, the primary. With neither key, the PDK's first corner is used.
- `rb power` reads the list too, in one SDC mode ([Known Issues](../known-issues.md#rb-power-times-every-corner-in-one-sdc-mode)). `rb synth` stays single-corner.
- A multi-corner platform cannot harden a block or consume hardened blocks.

Each corner is timed in an OpenSTA SDC mode and scene of its own, named after it, so a generated clock's latency comes from the corner being timed.

- The SDC, `max-fanout` and the propagated clocks after CTS apply in every mode. The final reports read the routed SPEF once per corner.
- `constraints:` can map every corner to its own SDC: `{tt: top_tt.sdc, ss: top_ss.sdc, ff: top_ff.sdc}`. Define the same clocks in each, since CTS builds the trees from the primary's.
- CTS, hooks and an SDC command without a mode use the primary's mode. To constrain every corner from a hook, run the command after `set_mode <corner>` for each, then `set_mode <primary>`.
- `<top>.routed.sdc` holds the primary's constraints, `<top>.<corner>.routed.sdc` each corner's. A checkpoint's `.sdc` holds every mode, and `<NN>_<stage>.<corner>.sdc` one corner's as plain SDC.
- `max_fanout_violation_count` counts a pin once per corner it violates at; without modes, once.

Modes need OpenROAD 26Q4 or newer, which rb checks at setup ([Known Issues](../known-issues.md#corners-share-one-sdc-mode-on-an-openroad-without-modes)). An older one times every corner in one mode and warns `pnr.corner_modes_unsupported`, and a per-corner `constraints:` fails setup. An OpenROAD that gives no answer twice fails setup with `pnr.corner_modes_probe_failed`.

A `lib-paths` entry that is one path is timed at every corner, so a macro keeps that timing everywhere and can fail a slow corner (`RSZ-0090`). Map each corner to the macro's Liberty for it instead:

```yaml
    lib-paths:
      - {tt: macros/sram_tt.lib, ss: macros/sram_ss.lib, ff: macros/sram_ff.lib}
```

- Each file is timed at its corner only.
- A map names every platform corner and no other, or setup fails with `pnr.lib_paths_corners`. On a single-corner platform it names that one.
- A file both plain and in a map fails setup with `pnr.lib_paths_duplicate`, because OpenSTA times a cell with the last copy it read. Drop the plain entry.
- The Liberty time-unit check reads every file. `--resume` refuses a checkpoint made with another map.
- `rb power` reads a map from the P&R run or its own `lib-paths`, and accepts a platform with fewer corners than the map; see [Power](power.md).

## Read setup slack on a design with latches

A latch whose data arrives while it is open borrows time from the paths that start at it, and the timer reports its setup slack as exactly 0, however close the data is to the latch's closing edge. `wns_setup_ps` then reads 0 for the whole design. The final reports therefore give each latch data pin's margin: how much later its data could arrive before its setup check fails.

- The margin is `slack + max time borrow - actual time borrow`, from the "Time Borrowing Information" of the latch's check. For a borrowing latch that is the time it may still borrow; for one whose data arrives before it opens, its slack plus the whole window; for one whose data arrives after it closes, its negative slack. Rising and falling data are checked apart, since each has its own setup time, and a pin's margin is the smaller.
- `latch_borrow_margin_ps` is the smallest margin over every latch data pin and corner. `latch_borrow` has that `margin_ps`, its `endpoint` and `corner`, that corner's `pins` (latch data pins), `endpoints` (the pins whose setup checks were read; fewer when a pin is unconstrained) and `borrowing` (those with a check that borrows), `complete`, false when a corner's report failed, and `corners` with each corner's.
- `latch_borrow.rpt` holds each latch data pin's full checks, rising and falling, per corner.
- When the worst setup slack is exactly 0 and a latch borrows, the summary's WNS Setup reads `+0.000 ns (latch borrow, +0.299 ns left)`, the margin, instead of a bare `+0.000 ns`.
- A design without latches has neither field nor file. If the report cannot be read, `pnr.latch_borrow_unavailable` warns and the fields are left out; the verdict does not change.

A setup margin repair counts every borrowing latch as violating and logs `RSZ-0062`; see [Known issues](../known-issues.md#a-setup-margin-repair-reports-rsz-0062-on-a-design-with-borrowing-latches).

## Find the critical path and loaded nets in the RTL

The final reports write `worst_paths.rpt` and `fanout.rpt`, which name RTL signals so you can find the slow path and the heavily loaded nets in your source.

`worst_paths.rpt` gives each path group's worst setup path: its slack, logic levels, startpoint and endpoint. `timing.rpt` holds the full path.

- Path groups are one per capture clock, `asynchronous` for recovery and removal checks, and any `group_path` groups.
- Logic levels count the cells between the startpoint's and endpoint's cells, neither counted, buffers and inverters included; the file says how many are buffers or inverters.
- On a multi-corner platform every group is timed at the setup-critical corner (worst setup slack), which the file names. With an SDC mode per corner, the groups are that corner's mode's.

`fanout.rpt` lists the `report-fanout-nets` (default 10) highest-fanout signal nets, highest first, with their drivers.

- Fanout is the net's sink pins: instance inputs and output ports. A pin count compares across PDKs, where delays do not.
- It excludes supply nets, clock nets (the STA clock network and nets CTS built) and reset-tree nets, which reach a register's asynchronous set or clear pin through any buffers and inverters.

Each point and driver gets its RTL name from the first of these the netlist keeps:

1. A top-level port, by its name.
2. A pin of an instance the netlist names itself, such as a macro or hardened block: `u_core.u_sram.din0[3]`.
3. The net that names the pin, when the netlist declares it under a name of its own:
   - for a startpoint or driver, the net its pin drives;
   - for an endpoint, the register's output when the cell has exactly one non-clock Liberty clock-to-output arc, so it reads as the register (`u_core.state_q[3]`); otherwise the net on the endpoint pin.
4. An instance with a Yosys `src` attribute, by scope and source lines: `u_core (alu.sv:42)`.

- Yosys-made names (`_123_`, any name with `$`) are not the netlist's own.
- A driver P&R inserted is traced back through buffers and inverters to the first driver that resolves. The file says how many cells back, and `inverted` when an odd number are inverters.
- An unresolved name stays as OpenROAD prints it, marked `(unresolved)`. The file gives the raw name and `src` beside every resolved one.
- `worst_path_resolved` is `false` unless both ends resolve.
- If the reports cannot be written, `pnr.path_report_failed` warns and their fields are left out; the verdict does not change.
- A value that cannot be computed is left out of the result and is `unavailable` in its file with the reason, never 0. A report whose commands failed part way lists nothing.

The reports add about 0.4 s to the final reports on a routed design of 373,000 instances and 60,000 nets. The fanout scan grows with the net count, the path search with the number of path groups.

## Tune placement, clock tree and repair

Process-dependent settings live on the PDK and can be overridden on the platform, most also on a run, so variants of one block need no platform each. The [YAML reference](../reference/yaml.md#synthesis-and-physical-design-tools) gives each key's levels and default. A default is OpenROAD's or ORFS's, except for rb steps without a counterpart (such as `placement.macro-pin-limits`) and [known issue](../known-issues.md) workarounds.

| Problem | Setting |
| --- | --- |
| Global route overflows | Lower `placement.density` (default 0.7) or `floorplan.utilization`. Try `placement.routability-driven: true`, plus `routability-use-grt: true` for a slower, closer estimate. A fixed `placement.reference-hpwl`, such as `446000000`, spreads a large design further. |
| DRCs left in congested areas | `routing-layer-adjustment` (0 to 1) withholds that fraction of each signal layer from the global router; [`global-route.layer-adjustment`](#tune-global-routing) sets it per layer. |
| Setup misses on long nets | `placement.timing-driven: true`, which needs wire RC. On OpenROAD 26Q4 it also buffers and resizes during placement, growing area. |
| Timing misses after routing | [`global-route-repair` or `post-route-repair`](#repair-timing-after-routing). |
| Long nets that routing pushes over their slew limit | `placement.repair-design: {max-wire-length: <µm>}`, below. |
| Many fanout buffers on a library without a fanout limit (sky130hd) | `max-fanout: 100000` stops buffering for fanout alone; `repair_design` otherwise uses 50. |
| Cells too tight | `placement.padding` (sites). |
| Clock tree | `cts-buffer`, `cts-sink-clustering`, `cts-obstruction-aware`, `cts-apply-ndr`. `cts-clock-nets` builds trees for the named clocks only. |
| A strong root buffer with small branch buffers | `cts-root-buffer` names the root, and `cts-buffer` lists the branch buffers only. Otherwise CTS picks the root from `cts-buffer`. |
| Slew violations on clock pins far from the nearest leaf buffer, as when many clock gates sit in a small area | `cts-sink-clustering` with `size` and `max-diameter` (µm). |
| The clock must reach chosen registers, such as a block's boundary registers, at a set insertion delay | `clock-latency` reports their routed arrival against a target, [below](#report-clock-arrival-at-chosen-sinks). |
| A buffer that forwards the clock to an output port must stay on the port's net, not become a leaf of the register tree | `cts-root-taps`, [below](#forward-a-clock-with-a-root-tap). |
| Setup misses on flops of a clock branch CTS padded to match the deepest (`CTS-0033`, `CTS-0036`), as when a clock drives a buffer as well as flops | `cts-latency-balancing: false`. |
| Long clock wires after CTS | `cts-repair-clock-nets: true`, or `{max-wire-length: <µm>}`. |
| A block must leave the top layers to its parent | `routing-layers` on the run. |
| A block needs other tap spacing or endcaps | `tapcell-tcl` on the platform or run. |
| Cells crowd macro edges, or Metal Spacing DRCs at a block edge | `placement.macro-cell-halo` (µm), or a `tapcell-tcl` that cuts rows around macros. |
| A cell that every repair must leave as it is, such as a clock-forwarding buffer | `dont-touch`, [below](#keep-instances-unchanged). |
| Tie cells too close to their loads | `placement.tie-separation` (µm). |
| Macro pins over a tight Liberty limit, such as OpenRAM SKY130 SRAM inputs (0.04 ns) | `placement.macro-pin-limits`, below. |
| Legalization after routing repair is slow, or fails with `DPL-0701` then `DPL-0033` | `placement.legalizer`, below. |

A platform that ends up with `routability-use-grt` but not `routability-driven` fails to load.

Each CTS setting sits on the platform and the run, and a run's value replaces the platform's whole:

```yaml
    cts-buffer: [sky130_fd_sc_hd__clkbuf_4]
    cts-root-buffer: sky130_fd_sc_hd__clkbuf_16
    cts-sink-clustering: {size: 20, max-diameter: 25}
    cts-obstruction-aware: false
    cts-repair-clock-nets: {max-wire-length: 1000}
```

This calls `clock_tree_synthesis -root_buf sky130_fd_sc_hd__clkbuf_16 -buf_list sky130_fd_sc_hd__clkbuf_4 -sink_clustering_enable -sink_clustering_size 20 -sink_clustering_max_diameter 25 -no_obstruction_aware`, then `repair_clock_nets -max_wire_length 1000`.

### Forward a clock with a root tap

TritonCTS puts a buffer it inserts in front of every input pin on a clock net. A block that forwards its clock to an output port through its own buffer wants that buffer's input on the port's net, so the forwarded clock's delay is the one buffer and its wire. `cts-root-taps` names such input pins, each `<instance>/<pin>`, brackets literal in both parts (`u_ram/CLK[0]`):

```yaml
    dont-touch: [u_fwd.u_clk_buf]
    cts-root-taps: [u_fwd.u_clk_buf/A]
```

- Just before `clock_tree_synthesis`, after the `before-cts` hooks and `repair_clock_inverters`, each pin is taken off its net, and the log names it. After CTS and `repair_clock_nets`, and before the `after-cts` hooks, it goes back on the net of the same name: the root net, beside the tree's root buffer. The result's `cts_root_taps` lists each pin with that net. The `before-repair-clock-nets` hooks run while the pins are off.
- A dont-touch instance, from [`dont-touch`](#keep-instances-unchanged) or a hook's `set_dont_touch`, cannot have a pin taken off (`ODB-0370`), so the mark is cleared for the two steps and set again.
- In a flat run the forwarded clock can clock registers further on, directly or through gates. While the pin is off, that clock would stop at the buffer, so the flow defines a temporary clock on each of the buffer's outputs that carries it to a register or macro clock pin, as the timer's clock network runs, with the tap's clock's period and waveform, and CTS builds that tree too. An output that an SDC clock already starts on, such as a `create_generated_clock` on the buffer's output, keeps that clock instead. A temporary clock is named `rb_cts_root_tap_<n>`, skipping names the SDC uses.
- The flow fixes, during CTS, each tapped instance that drives clock pins, which CTS would otherwise clone as a clock gate with a copy of the input that is off, and each gate on a temporary clock's net, which CTS would clone where it would not on the original net. All is read from the timer before any pin is taken off, and undone after CTS.
- With `cts-clock-nets`, CTS builds trees for the named nets only: name the net the buffer drives too, or its registers get no tree.
- A pattern that matches no pin, a pin that is not an input on a clock net, or a net gone after CTS fails the CTS stage, naming the entry. On a top without rows, where CTS does not run, the pins stay where they are.

### Report clock arrival at chosen sinks

Abutted blocks that forward a clock to each other agree on the clock's arrival at their boundary registers. CTS balances a tree but takes no target, so `clock-latency` reports the arrival at named groups of sinks, to check against one:

```yaml
    clock-latency:
      - {name: boundary, sinks: [input-capture, output-launch], target-ps: 90, tolerance-ps: 5}
      - {name: fwd_regs, sinks: "u_core.r_*/CLK"}
```

- `sinks` takes `input-capture` (the registers whose data pin captures an input port through combinational logic; an asynchronous set or reset, or a clock gate's enable, does not count), `output-launch` (those that launch an output port), and `<instance>/<pin>` names or globs, as `cts-root-taps` takes them. A pin off the clock network, such as a data pin, counts in `sinks` but not `timed_sinks`.
- The final reports print each group's min, max and mean late arrival of the clock's rising edge at each corner, on the final parasitics (`RB-CLOCK-LATENCY:` lines). For a clock whose rising edge is at 0, that is its source latency plus the insertion delay. With [a mode per corner](#sign-off-at-several-corners), each corner is measured in its own SDC mode, so a sink that only one corner's case analysis clocks is timed at that corner.
- The result's `clock_latency.<group>` has `min_ps`, `max_ps` and `mean_ps` at the platform's primary corner, `corners` with each corner's, `sinks`, `timed_sinks`, `target_ps` and `tolerance_ps`. With a tolerance, `within_tolerance` says whether every sink is within it of the target at the primary corner, and a group outside it warns `pnr.clock_latency_off_target`. A group with no sink, or a sink no clock reaches, warns `pnr.clock_latency_unclocked`.
- Only a run that reaches its final reports measures the groups; a probe or `--stop-after` run does not. Nothing fails on a group off target.

### Threshold-voltage flavours and footprints

On a library with several threshold-voltage flavours, such as ASAP7 RVT and LVT with both flavours' Liberty per corner and both LEFs in `macro-lef`, resizing moves cells between flavours freely.

- `keep-sizing-vt: true` keeps a cell's flavour when `repair_design` or `repair_timing` resizes it; only timing repair's threshold-voltage swap changes it.
- `dont-use-cells` keeps a flavour out of every step.
- `cts-dont-use-cells` keeps cells out of the clock tree only: CTS and `repair_clock_nets` skip them, and post-CTS repair may still use them on data paths.
- It governs only cells CTS picks itself, dummy-load inverters and inferred delay buffers. Neither CTS nor `repair_clock_nets` checks `cts-buffer` or `cts-root-buffer` against either list, so name the flavour there.

`match-cell-footprint: true` on the PDK or platform makes resizing keep each cell's footprint, as ORFS does for platforms that set `MATCH_CELL_FOOTPRINT` (sky130hd and ihp-sg13g2 among them). It adds `-match_cell_footprint` to every `repair_design` and `repair_timing` the flow emits, the post-route and electrical rounds included, but not those a hook runs; pass the flag there yourself. rb runs no `repair_timing -recover_power`, which ORFS also gives the flag.

### Bound wire length during placement

`placement.repair-design` passes `slew-margin`, `cap-margin` and `max-wire-length` to the place stage's `repair_design`, as `global-route-repair.repair-design` does after global route. Unset, it uses OpenROAD's defaults, as ORFS does.

```yaml
    placement:
      repair-design: {max-wire-length: 600, slew-margin: 10}
```

`repair_design` judges wires on the placement estimate, which a long routed net can exceed. `max-wire-length` splits any longer wire with a buffer, so one driver does not carry a long chain to routing, where post-route repair may not see it ([Known Issues](../known-issues.md#post-route-repair_design-sizes-its-buffering-on-the-placement-estimate)).

### Buffer macro pins with tight limits

`repair_design` sizes repeaters for the library's target slew, so a macro pin with a much lower limit stays in `electrical.rpt`. `placement.macro-pin-limits` buffers such pins at the end of the place stage, after `repair_design`, the `after-repair-design` hook and legalization:

```yaml
    placement:
      macro-pin-limits:
        buffers: [sky130_fd_sc_hd__buf_1, sky130_fd_sc_hd__buf_2, sky130_fd_sc_hd__buf_4,
                  sky130_fd_sc_hd__buf_8, sky130_fd_sc_hd__buf_12, sky130_fd_sc_hd__buf_16]
        margin: 0.05              # of each max-slew limit, kept in hand
        capacitance-margin: 0.5   # of each max-capacitance limit; default: margin
```

- Each macro data pin over its limit less the margin gets a buffer fixed on the nearest free row site; an input also gets a pre-driver. Buffers are sized from `buffers` weakest first and marked `dont_touch`, so later repair leaves them alone.
- When no pair meets the limit less the margin, the closest pair stays (for an input, the lowest slew), which is not always the strongest, and the pin counts in `macro_pin_unmet_count`.
- A pin of a [`dont-touch`](#keep-instances-unchanged) macro is left unbuffered, since OpenROAD cannot move it to a new net, and counts in `macro_pin_unmet_count`.
- `pnr.log` has one `>>>` line per pin.

The step judges on placement parasitics, so check `electrical.rpt`:

- A long macro-output net can route to twice its estimated capacitance, hence `capacitance-margin: 0.5` on sky130hd.
- A large `macro-cell-halo` keeps the buffer too far from the pin: on sky130hd, 3 µm works with `buf_8` and 20 µm does not.
- A pin route that global routing detours around the macro is out of reach.

### Choose the legalizer per stage

OpenROAD 26Q4 legalizes with one of two engines:

- Negotiation, the default. Cells compete for sites over many iterations. It adds less wire length where a step crowds many cells in, such as hold repair after CTS.
- Diamond search, `-use_diamond_legalizer`. Each cell takes a nearby free site. It is much faster, and as good where a step adds few cells, such as the repairs after global and detailed route. On a crowded design negotiation can stop at its iteration cap (`DPL-0701`) with cells still overlapping, which fails `check_placement` (`DPL-0033`).

`placement.legalizer` picks the engine per stage. This keeps negotiation through CTS and uses diamond search from global route on:

```yaml
    placement:
      legalizer: {global_route: diamond, post_route_repair: diamond}
```

- `legalizer: diamond` sets every stage. A stage the mapping leaves out passes no option, so OpenROAD's default applies.
- It applies to every `detailed_placement` rb runs in the stage, `placement.macro-pin-limits` included. A hook passes its own options.
- With `rotated-macro-footprint: diamond-legalizer`, a turned macro makes every stage use diamond search, including one set to `negotiation`.
- Diamond search stays on for the rest of an OpenROAD session ([Known Issues](../known-issues.md#diamond-search-stays-on-for-the-rest-of-an-openroad-session)). A one-session run that sets a stage to `negotiation` after one set to `diamond` fails at setup; run it with [`stages: true`](pnr-runs.md#run-stages-as-separate-sessions). Each post-route round is a session of its own.
- Each stage's engine is in that stage's script only. A [resume](pnr-runs.md#run-stages-as-separate-sessions) that changes it for stages from `--from` on needs no `--accept-change`.
- An OpenROAD whose `detailed_placement` has no `-use_diamond_legalizer` fails the run at setup.

The log shows each call's engine on its `legalizer` line, under `Detailed Placement Analysis`.

### Keep instances unchanged

`dont-touch` marks instances dont-touch in OpenROAD's sense, so repair neither resizes nor removes them, such as a buffer that forwards a clock to an output port:

```yaml
    dont-touch: [u_blk.u_clk_buf, "g_lane[*].u_fwd_buf"]
```

- Name each instance as the netlist spells it, as for `floorplan.macros`: brackets are literal, and `*` and `?` the only wildcards. An entry that matches nothing fails the floorplan, naming it.
- The flow marks them at the start of the floorplan, so the floorplan's setup repair and every later step see the mark. It is stored in the database, so checkpoints, later sessions and `--resume` keep it.
- OpenROAD's global connections skip a dont-touch instance (`ODB-0383`), and nothing connects its supplies later. The flow clears the mark just before the tap cells and the power grid, connects the supplies after them and marks the instances again, before the `after-pdn` hooks. When the block has global connection rules, such as the `add_global_connection` calls of a `pdn-config`, an instance left with a supply pin on no net then fails the floorplan, naming the pin. Without rules nothing is connected, so nothing is checked.
- A hook that marks cells itself with `set_dont_touch` should do it in `after-pdn` or later, for the same reason.
- OpenROAD does not reconnect a dont-touch instance's pins. `buffer_ports` leaves unbuffered an input port that drives one (`RSZ-0085`), `placement.macro-pin-limits` leaves a dont-touch macro's pins unbuffered and counts them unmet, and CTS stops with `ODB-0370` on one whose input is on a clock net it buffers ([Known Issues](../known-issues.md#cts-stops-on-a-dont-touch-instance-whose-input-is-on-a-clock-net)).

### Optimisation steps

The flow runs ORFS's default optimisation steps. Each key below turns one off, on the platform or the run, at the cost in the last column:

| Step | Where | Key | Gives up |
| --- | --- | --- | --- |
| `repair_timing -setup`, buffer removal and sizing only | End of floorplan | `floorplan-setup-repair` | Setup slack |
| `improve_placement`, then `optimize_mirroring` | After place legalization | `placement.improve-placement`, `placement.optimize-mirroring` | Shorter wires |
| `repair_clock_inverters` | Before CTS | `cts-repair-clock-inverters` | Keeping CTS from buffering inverted clocks |
| `repair_design`, setup and hold `repair_timing` | After global route | `global-route-repair: null` ([details](#repair-timing-after-routing)) | Setup slack |
| `repair_antennas` (5 iterations), `check_antennas` into `grt_antennas.rpt` | After global-route repair and its hooks | `global-route-antenna-repair` | Antenna repair, which no other step does |
| `repair_antennas` and detailed route while violations remain (at most 5), `check_antennas` into `drt_antennas.rpt` | After detailed route and each post-route round's | `detailed-route-antenna-repair` | Antenna repair |

Antenna repair inserts the PDK's antenna diodes, LEF class `CORE ANTENNACELL`. A [probe](pnr-floorplan.md#probe-a-floorplan) skips the floorplan setup repair, the global-route repair and the antenna repair after global route.

## Check and repair slew at output ports

By default slow output pins pass every check. A port has no max-slew or max-capacitance limit unless the SDC sets one, so the electrical counts and gate pass a long net to an output pin however slow it is. `repair_design` does not repair a port's slew even with an SDC limit, since it checks the net at its driver only.

To check and fix outputs, do both:

1. In the SDC, set `set_max_transition` on the outputs at the library's limit (for example `set_max_transition 320 [all_outputs]`) and `set_load` for what they drive. The violator counts and `electrical.rpt` then include output pins.
2. Buffer the outputs and hold the buffers at their pins:

```yaml
    buffer-ports:
      inputs: false                # default true
      skip-clock-outputs: true     # default false
      hold-outputs-at-pins: true   # default false
```

Each output net then ends at a buffer input with a Liberty limit, which placement's `repair_design` meets by resizing the driver or adding repeaters.

- Without `hold-outputs-at-pins`, global placement may put the buffer anywhere between driver and pin, and the buffer-to-pin net again ends at a port.
- With it, after pin placement each buffer goes on the row site nearest its pin that no other held buffer uses, fixed (`FIRM`) through global placement.
- It is freed right after, before `repair_tie_fanout` and the `after-global-placement` hooks, so `repair_design` repairs the driver net and legalization places the buffer.
- That repair uses placement parasitics, so a long driver net can still route over its limit. `electrical.rpt` lists it as a max-slew violator on the buffer's input.

`buffer_ports` also buffers outputs that carry a clock: a forwarded clock on the clock network, or an output with a generated clock. `skip-clock-outputs: true` leaves them unbuffered and names each in `pnr.log`.

`buffer-ports: true`, the default of a `harden: true` run, buffers every input and output as OpenROAD and ORFS do, without the two options. `inputs` and `outputs` map to `buffer_ports -inputs` and `-outputs` ([YAML Formats](../reference/yaml.md#pnryaml)).

## Repair timing after CTS

After CTS the flow repairs setup (unless `post-cts-setup-repair: false`), then hold, on placement parasitics. `post-cts-repair` sets their margins in ns; the [YAML reference](../reference/yaml.md#synthesis-and-physical-design-tools) says how each is passed.

```yaml
    post-cts-repair:
      setup-margin: 0.05
      hold-margin: 0.01
```

- The setup margin also goes to the hold repair, which then keeps that much setup slack, on placement parasitics, on the paths it delays.
- Set it when post-CTS hold buffers leave setup-critical paths failing after routing, since later repairs do not remove them.

`max-buffer-percent`, in `post-cts-repair`, `global-route-repair` or `post-route-repair`, goes to that block's `repair_timing -hold` as `-max_buffer_percent`. It caps the buffers hold repair inserts, as a percentage of the design's instances. Unset keeps OpenROAD's default of 20%, as ORFS does. Raise it when hold repair stops with `RSZ-0060` (max buffer count reached), such as on a block whose input registers need padding on most bits.

## Tune global routing

The `global-route` block on the platform or run sets `global_route` options; a run's block overrides the platform's field by field. The [YAML reference](../reference/yaml.md#synthesis-and-physical-design-tools) gives each key and the calls it reaches.

```yaml
global-route:
  congestion-iterations: 100
  congestion-report-iter-step: 25
  grid-origin: [3, 3]                       # DBU
  layer-adjustment: {met1: 0.9, met2: 0.8}
```

| Problem | Key |
| --- | --- |
| Overflow that more rip-up and reroute would clear | `congestion-iterations` (default 30), with `congestion-report-iter-step` to watch it fall. |
| Long wires low on the stack, or one congested layer | `layer-adjustment` per layer, applied after `routing-layer-adjustment`. |
| Boundary pins centred on a GCell edge fail detailed route (ASAP7 pins on a fine lattice) | `grid-origin`. |
| Critical nets on resistive layers | `critical-nets-percentage`, `resistance-aware`. |
| Seeing where a design overflows without failing at global route | `allow-congestion: true`. |

OpenROAD drops `grid-origin` on every call, so rb passes it to each, including the incremental routes of both repairs. OpenROAD 26Q4 offsets only the guides, not the GCell grid, so rb rebuilds the grid from the guides before each detailed route. It does so after the `global_route` checkpoint, so a staged or resumed detailed route starts from the router's own route, as a one-session run does.

`allow-congestion` is for diagnosis: global route keeps its overflow and the flow continues to detailed route. The result is a `PASS` qualified `global-route.allow-congestion (diagnosis only)` with `allow_congestion: true` and `global_route_overflow`, never a clean pass. Such a run cannot be `harden: true`.

## Repair timing after routing

Post-CTS repair times the design on placement estimates. Two blocks, on the platform or run, repair again on routed parasitics. Both cost run time and change QoR.

| Block | Runs | Default |
| --- | --- | --- |
| `global-route-repair` | After global route, on its estimate. Then legalizes and reroutes the changed nets (`reroute: incremental`, default) or the whole design (`full`). | On, as ORFS: `{repair-design: {}, setup-margin: 0, hold-margin: 0}` when neither platform nor run writes it or `global-route-hold-repair`. |
| `post-route-repair` | The stage `post_route_repair`, after detailed route, on extracted parasitics. Needs `rcx-rules`. | Off. |

```yaml
cfg-pnr-platforms:
  - name: sky130hd_tt
    # ...
    global-route-repair:
      repair-design: {slew-margin: 20, cap-margin: 20}
      setup-margin: 0.05      # ns
      hold-margin: 0.02       # ns
    post-route-repair:
      setup-margin: 0.05
      rounds: 3
      margin-step: 0.02
```

A block runs `repair_design` when `repair-design` is set (`{}` for OpenROAD's defaults), and setup or hold `repair_timing` when that margin is set. A written block runs only what it sets; the [YAML reference](../reference/yaml.md#synthesis-and-physical-design-tools) gives the rest of the merge rules.

### Post-route repair rounds

`post-route-repair` extracts and times the detailed route as round 0, then runs up to `rounds` (default 1) repair rounds, each in fresh sessions. Each round:

1. Repairs on the extracted parasitics, with the margins plus (k - 1) × `margin-step` in round k. `rounds` above 1 needs a margin.
2. Routes again. `reroute: eco` (default) keeps the detailed route and reroutes the changed nets; `full` reroutes everything, costing about a global and a detailed route.
3. Repairs antennas as after detailed route, with `detailed-route-antenna-repair`.
4. Extracts and times.

An `eco` round repairs hold in two calls:

1. Without a hold margin, estimating the nets it changes with no signal wire RC. Each endpoint that fails on the extracted parasitics gets delay on its path.
2. With `hold-margin`, at the round's signal wire RC. A block with `hold-margin: 0` runs the first call alone.

- `repair_timing -hold` tries a buffer at each driver along a failing path and rolls it back when it costs too much slew or setup slack. The net it tried then carries an estimate in place of its extracted parasitics.
- Where that estimate is slower than the route, the endpoint reads as met with no buffer on its path, and fails again after extraction, by the same amount in every round. With no wire RC the estimate is never slower than the route.
- A net the first call buffers loses its wire delay in the estimate, so the call can add more buffers than the path needs. It is limited to the endpoints that fail outright for that reason.
- The second call can still read a rolled-back net as slower than it routes, so the round can end with hold met by less than `hold-margin`.
- Each call takes `max-buffer-percent`.
- A `full` round estimates changed nets from their global routes and repairs hold in one call.

Each round, the electrical round included, starts with `remove_fillers`, which removes every `CORE_SPACER` instance that is not `LOCKED`. A spacer a hook placed `FIRM` or `FIXED` to reserve sites is gone after the first round; place it `LOCKED`.

Three keys apply to `post-route-repair` only, all off by default:

```yaml
post-route-repair:
  repair-design:
    slew-margin: 20
    wire-rc: {resistance: 0.06, capacitance: 0.17}   # kohm/um, fF/um; or {layer: M5}
    after-timing: true
  timing-wire-rc: {resistance: 0.03, capacitance: 0.16}
  setup-margin: 0.05
```

- `wire-rc` sets the signal wire RC at which each round's repairs (`repair_design`, `repair_timing`, `after-timing-repair` hooks) estimate the nets they change, except an `eco` round's first hold call. The session's RC is set for placement, but routed nets are often longer and higher in the stack: at that RC `repair_design` can leave them over their slew limit, and `repair_timing` can judge that removing a repeater from a long wire saves time.
- `{layer: M5}` takes that layer's RC per corner from `set_layer_rc`, else the LEF. Clock wire RC is unchanged, and each repair line in `pnr.log` names the signal wire RC it used.
- The session's signal wire RC, including one a `session` hook set, returns after the round's last repair. Changed nets keep the `wire-rc` estimate until OpenROAD estimates them again, such as after legalization moves their cells.
- `timing-wire-rc` gives `repair_timing` and the `after-timing-repair` hooks an RC of their own, in either form `wire-rc` takes; `repair_design` keeps `wire-rc`, or the session's RC without one. Set it when `wire-rc` is above the routed mean so that `repair_design` buffers the nets that route worst: at that RC the timing repair over-estimates the nets it changes. It needs a margin.
- `wire-rc` and `timing-wire-rc` fail setup with `pnr.wire_rc_unsupported` on an OpenROAD older than the one the [YAML reference](../reference/yaml.md#synthesis-and-physical-design-tools) names for them.
- `after-timing: true` runs `repair_design` again after setup and hold repair, before legalizing, since `repair_timing` checks slew at the session's RC and can leave nets a few picoseconds over. It needs a margin.

### Which round is kept

The stage keeps the best round, never worse than the detailed route. A repaired side is setup when `setup-margin` is set and hold when `hold-margin` is set; a met side's worst slack counts as 0. The first rule that applies decides:

1. A clean route beats one with DRCs.
2. With no more DRCs, a round wins when no repaired side's worst slack is lower and one is higher.
3. A round that ties on timing wins with fewer DRCs.
4. A round better on one side and worse on the other, with no more DRCs, wins when its total negative slack summed over the repaired sides is smaller. So a round that closes hold and cuts setup TNS wins even with one setup path a few picoseconds worse, and the next round starts from it.
5. When that TNS ties or is not reported, the smaller worst violation (lowest worst slack over the repaired sides) wins. On equal worst violations the best stays.
6. When the rounds count electrical violators, a round tying on every side's worst slack and on DRCs wins with fewer max-slew plus max-capacitance violators. The stop reason names this tie-break.

The rounds count electrical violators when `electrical-repair` is set or the run gates on them (`fail-on-electrical: true`, or `electrical` in `signoff.fail-on`). A gating run's stop reason also names the kept round's violators.

With [`signoff:`](#gate-signoff) on a multi-corner platform, each side's worst and total negative slack, here and in the stop rules, come from its signoff corners only; a side's TNS is its worst signoff corner's. Each `pnr.post_route_round` event adds them as `signoff_timing`, and `pnr.post_route_repair_done` lists `judged_corners`.

### When the rounds stop

| `post_route_repair.stop` | When |
| --- | --- |
| `timing_met` | The best round is clean and meets timing. |
| `no_improvement` | A clean round does not improve on the best. |
| `timing_not_reported` | Timing is not reported. |
| `session_failed` | A session fails. |
| `last_round` | `rounds` ran out. |

- `timing_met` and `no_improvement` need a clean route, so rounds with DRCs continue.
- The first clean round that does not become the best ends the stage, so raising `rounds` does not change that.
- Rounds that count electrical violators also continue while the best round meets timing but has max-slew or max-capacitance violators and the block sets `repair-design`, and after a clean round that is not the best but has fewer such violators.
- A failure extracting round 0 fails the run. A later round's failed session warns `pnr.post_route_round_failed`, keeps the best round and qualifies the `PASS`.
- `finish` continues from the kept round, whose DRC report becomes `route.drc.rpt`.
- `pnr.post_route_round` logs each round's slack and DRCs, and in `decided_by` the comparison that decided it: `drc_violations`, `timing`, `total_negative_slack`, `worst_violation`, `electrical_violators`, or `tie` when the best stays.
- When a trade of sides made the kept round the best, or a clean trading round stopped the rounds, the stop reason gives both rounds' TNS and worst violations.

### Repair electrical violators after routing

A round's reroute can leave nets over their max-slew or max-capacitance limit. `electrical-repair` adds one round after the others to repair them:

```yaml
post-route-repair:
  repair-design: {slew-margin: 20, cap-margin: 20}
  setup-margin: 0.05
  electrical-repair: {slew-margin: 10, cap-margin: 10}   # percent; {} for OpenROAD's defaults
```

When the best round has such violators, the electrical round:

1. Runs `repair_design` at these margins on that round's database and SPEF, at `repair-design.wire-rc` when set.
2. When the block sets a margin, runs setup and hold repair at the block's margins (no `margin-step`) with the `after-timing-repair` hooks, then `repair_design` again, so the new buffers do not hand back a hold failure.
3. Legalizes, reroutes per `reroute`, extracts and times like any round.
4. Is kept only if it [beats the best](#which-round-is-kept).

Otherwise it is skipped, and `pnr.log` says so. Its number is `rounds` + 1. `post_route_repair.electrical_round` gives `source_round`, `status` (`kept`, `not_kept`, `skipped`, `failed`) and `reason`, and a failed session is set aside like any round's.

`repair_design` finds violators on the SPEF but sizes their buffers on the placement estimate at the round's wire RC, so it leaves a net whose estimate is within the limit less the margin, however far over the extraction is ([Known Issues](../known-issues.md#post-route-repair_design-sizes-its-buffering-on-the-placement-estimate)).

- When the round is kept, rb lists each violator still on its SPEF that the estimate judges within the limit less the margin, at the scene where its extracted violation is worst. It warns `pnr.electrical_round_unseen` naming them.
- `electrical_round.unseen` gives each one's `check` (`slew` or `capacitance`), `pin`, `limit`, `extracted` and `estimated` value.
- The list leaves out ports, and pins on constant-driven, clock, `dont_touch`, special or abutment nets, which `repair_design` never repairs.
- To fix them, raise `repair-design.wire-rc` toward the extracted RC, or bound placement's wire length with `placement.repair-design.max-wire-length`.

With `electrical-repair` or an electrical gate, each `pnr.post_route_round` event carries `max_slew_violation_count` and `max_capacitance_violation_count` over every corner, and each corner's in `corners` on a multi-corner platform. Without either, rounds count no violators and their scripts are unchanged.

## Gate signoff

A `signoff:` block on the platform or run makes the verdict fail a routed run on timing, DRCs or electrical violators, at the corners you name:

```yaml
    signoff:
      setup-corners: [ss]                  # default: every corner
      hold-corners: [ff]                   # default: every corner
      fail-on: [timing, drc, electrical]   # default: none
```

| Gate | Fails when |
| --- | --- |
| `timing` | Setup WNS over `setup-corners` or hold WNS over `hold-corners` is negative or not reported. Reports print two digits: `-0.00` fails, `0.00` passes. Setup with no constrained path at every one of its corners fails, since nothing was checked; hold then passes. |
| `drc` | `drc_count` is above 0, or detailed route wrote no DRC report (`drc.count` null). A clean route writes an empty report. |
| `electrical` | Any max-slew, max-capacitance or max-fanout violator, or one of the three counts is not reported. `fail-on-electrical: true` adds this gate, with or without the block. |

- A run's block overrides the platform's field by field; `null` sets a key to its default or turns the block off.
- A corner the platform does not analyse fails the platform's load, or the run's setup.
- A `--stop-after` or probe run reports its stage's values and gates nothing.
- The `signoff` field gives each gate a `verdict` (`pass`, `fail`, `not_gated`) and its values: `timing.setup` and `timing.hold` with `corners`, `wns_ps`, `worst_corner` and `unconstrained`; `drc.count`; the three violator counts. `wns_setup_ps` and `wns_hold_ps` stay the worst over every corner.
- A failed gate fails the run without `fail_stage`, so `xfail:` can excuse it, and the routed outputs stay. The description names each gate, such as `signoff failed: timing (setup WNS -0.1200 ns at ss); drc (3 violation(s))`.
- With `fail-on-electrical: true`, the electrical part keeps its own description, `electrical violators in the routed design: ... (fail-on-electrical; see electrical.rpt)`, after the `signoff failed:` prefix.

On a multi-corner platform, [post-route repair rounds](#repair-timing-after-routing) judge setup only at `setup-corners` and hold only at `hold-corners`. Without the block they judge every corner, and the result has no `signoff` field.
