## Follow a running flow

- `tail -f artefacts/<run>/pnr.log`. Each step starts with a `>>> ` line.
- Global route prints a per-layer usage table (`GRT-0096 Final congestion report`).
- Detailed route logs each iteration (`DRT-0195`) and its violation count (`DRT-0199`), so you can tell converging from stalled. `detailed-route-verbose: 0` silences this; higher levels add detail.
- With [checkpoints](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-runs/#keep-stage-checkpoints), `checkpoints/latest/progress.jsonl` records each step, hook and stage. After a kill, the last `step_begin` without a `step_end` is where the run was. Its [`stage_timing` events](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-runs/#compare-timing-across-stages) give each corner's slack at every stage end.
