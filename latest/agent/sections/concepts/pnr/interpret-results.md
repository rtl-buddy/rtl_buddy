## Interpret results

Start with `routed` to confirm the flow produced a completed route. Then check timing slack, which measures how much margin a path has against its timing constraint, and `drc_count`, the number of routing design-rule violations. The worst slack (WNS) describes the tightest path. When slack is negative the path missed timing. Total negative slack (TNS) sums the misses at failing endpoints.

| Verdict | When |
| --- | --- |
| `PASS` | OpenROAD ran the flow to its end and wrote its outputs. A `mode: probe` or `--stop-after` run passes at the stage it stops after, with `routed: false` and no routed outputs. |
| `FAIL` | OpenROAD exits non-zero, logs an `[ERROR ...]` line (except in a post-route repair session rb sets aside or a [hook](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-runs/#run-tcl-hooks) that returns) or stops before the end of its flow, or a check fails. |
| `SKIP` | `-l` filters the run out, or `tool:` is not `openroad`. |

Use [signoff gates](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-timing/#gate-signoff) to make the verdict enforce timing, routing, or electrical limits. To inspect the result, read these fields:

| Field | Meaning |
| --- | --- |
| `wns_setup_ps`, `wns_hold_ps`, `tns_ps`, `tns_hold_ps` | Worst and total negative setup and hold slack. |
| `drc_count` | Violations left in `route.drc.rpt`; 0 is a clean route. |
| `max_slew_violation_count`, `max_capacitance_violation_count`, `max_fanout_violation_count` | Pins over a Liberty or SDC limit at any corner, listed in `electrical.rpt`. |
| `worst_path_startpoint`, `worst_path_endpoint`, `worst_path_levels`, `worst_path_resolved` | The worst setup path over all path groups at the setup-critical corner: its ends as RTL names, its combinational cells, and whether both ends resolved. See [below](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-timing/#find-the-critical-path-and-loaded-nets-in-the-rtl). |
| `max_net_fanout` | Sink pins of the highest-fanout signal net, excluding clock, reset-tree and supply nets. |
| `latch_borrow_margin_ps`, `latch_borrow` | On a design with latches: the smallest margin of a latch data pin to its setup check, over every corner, which its setup slack of 0 does not show. See [below](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-timing/#read-setup-slack-on-a-design-with-latches). |
| `clock_latency` | With [`clock-latency`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-timing/#report-clock-arrival-at-chosen-sinks): each group's late clock arrival at its sinks, per corner, against its target. |
| `cts_root_taps` | With [`cts-root-taps`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-timing/#forward-a-clock-with-a-root-tap): each pin CTS left on the root net, with that net. |
| `macro_pin_buffered_count`, `macro_pin_unmet_count` | With `placement.macro-pin-limits`: pins it buffered, and pins still over their limit less the margin on placement parasitics. |
| `area_um2` | Design area. |
| `routed_cell_count` | Instances of the finished design, with added tie, buffer and clock cells and without physical-only cells. Compare experiments on this. |
| `cell_count` | Instances of the input netlist (the summary's Cells column). |
| `physical_cell_count` | Tap, endcap, spacer and fill cells. |
| `worst_setup_corner`, `worst_hold_corner`, `corners` | Multi-corner: the corner behind each WNS, and each corner's four timing values. |
| `routed`, `mode`, `stopped_after`, `global_route_overflow` | `routed: false` is a run that stopped early; its numbers are that stage's estimate, with the overflow from `global_route` on. |
| `signoff` | Each [signoff gate's](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-timing/#gate-signoff) values and verdict. |
| `post_route_repair` | [Post-route repair](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-timing/#repair-timing-after-routing): `kept_round`, `rounds`, `repaired_rounds`, `stop`, `reason`, `passed_over_round`, and `electrical_round`, whose `unseen` lists the violators the kept electrical round's `repair_design` judged within limits on the placement estimate. |
| `openroad_threads` | Requested and effective [thread counts](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-runs/#openroad-threads). |
| `gds_status`, `gds_missing_cells`, `gds_seal_ring`, `gds_metal_fill` | [Stream-out](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#stream-out-gds-and-png) outcome; the last two are `added` or `failed` when the run asks for the step. |
| `checkpoint_dir`, `checkpoint_stages`, `last_step` | [Checkpoint](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-runs/#keep-stage-checkpoints) location, the stages checkpointed (never a failed global route) and the last step reached. |
| `failed_global_route` | `<run-id>/global_route`, the checkpoint holding a failed global route, for `rb pnr-export --checkpoint`. |
| `allow_congestion` | `true` on a [diagnosis run](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-timing/#tune-global-routing); `global_route_overflow` is then the final overflow. |

Times are picoseconds, converted from the Liberty `time_unit`. Final timing uses extracted parasitics when the PDK sets `rcx-rules`, else the global-route estimate. A field rb could not read is left out.

A passing run's description can carry these qualifiers:

| Qualifier | Meaning |
| --- | --- |
| `pnr.no_wire_rc` | Placement and CTS ran without [wire RC](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-timing/#set-wire-rc). |
| `pnr.no_rows_skip_placement` | The top had no rows and nothing to place, so placement, CTS, the post-CTS and global-route repairs, antenna diode insertion and fill did not run. See [Assemble hardened blocks](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-hierarchy/#assemble-hardened-blocks). |
| `electrical N max-slew, ... violator(s)` | Electrical violators remain. `fail-on-electrical: true` or `electrical` in `signoff.fail-on` fails such runs. |
| `post-route repair ...` | A repair round was passed over, or its failed session was set aside. |
| `post-route electrical round N kept`, `not kept`, `failed` | The [electrical round](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-timing/#repair-electrical-violators-after-routing) ran. |
| `GDS incomplete: ...` | Cells without layout, in `preview` mode. |
| `stale block abstract(s) accepted: ...` | `--accept-stale` was used. |
| `global-route.allow-congestion (diagnosis only): global route overflow N` | Global route kept its [overflow](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-timing/#tune-global-routing). |
