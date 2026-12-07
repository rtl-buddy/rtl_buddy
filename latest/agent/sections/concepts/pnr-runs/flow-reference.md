## Flow reference

Open the generated `pnr.tcl` to see the commands for a particular run. Use the [hook table](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-runs/#run-tcl-hooks) to choose where your Tcl runs. The last global connection precedes `stage-end` hooks, and the checkpoint follows them. If a place hook leaves illegal placement, the stage fails before writing the checkpoint or starting CTS.

Look in `pnr.log` for the session's end marker (`>>> DONE`, `>>> End of stage <NN>_<stage>`, `>>> STOPPED after <stage>`, or a post-route round marker). A missing marker gives `fail_stage: incomplete` before any verdict on the design.

Read `stage_end` events in `progress.jsonl`, or `resources` in the manifest, for wall time, CPU time, and peak memory. In a one-session run, a stage's peak includes memory earlier stages left resident. [Compare timing across stages](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-runs/#compare-timing-across-stages)
