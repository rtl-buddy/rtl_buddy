## FPGA timing is optional unless gated

A completed route can report `PASS` with negative slack. Set `require-timing-met: true` to fail it on a timing miss. A missing result (`timing_met: null`) cannot trigger the gate. [Read timing results](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/fpga/#read-timing-and-quality-results)
