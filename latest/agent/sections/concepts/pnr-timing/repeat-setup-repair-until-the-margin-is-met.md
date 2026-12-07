## Repeat setup repair until the margin is met

Each setup repair after CTS, after global route and in each post-route round calls `repair_timing -setup` up to `setup-repair-calls` times (default 3), because one call can stop with endpoints still under its margin ([Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#one-setup-repair-call-can-stop-with-endpoints-under-the-margin)). rb calls again while endpoints remain under the setup margin, or under 0 without one, and the call before left fewer of them or raised the worst setup slack by more than 1 ps. Hold repair runs once, after the last setup call. The floorplan's setup repair makes one call.

`pnr.log` shows the count before and after each call and why a repair stopped with endpoints left. [`progress.jsonl`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-runs/#keep-stage-checkpoints) records each count as a `setup_repair` event, and the last one of a repair carries `stop`:

| `stop` | The repair stopped because |
|---|---|
| `margin_met` | no endpoint is under the margin |
| `no_progress` | the last call lowered neither the count nor the worst setup slack |
| `max_calls` | it made `setup-repair-calls` calls; raise the value if the count still fell |
| `not_counted` | the count after the last call failed |

`setup-repair-calls: 1` makes one call per repair, as ORFS does. Above 1 the repair scripts differ and the [config digest](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-hierarchy/#harden-a-block) of a hardened block names the value, so a run or abstract made with one call reads as changed: resume the run with [`--accept-change script`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-runs/#accept-a-change-on-resume), and harden the block again or pass `--accept-stale`.
