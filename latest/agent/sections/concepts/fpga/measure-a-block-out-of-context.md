## Measure a block out of context

A block measured on its own, rather than inside a board design, often has more ports than the package has pins, and placement fails with `[Place 30-415] IO Placement failed due to overutilization`. Set `out-of-context: true` to synthesise it without I/O buffers and stop before placement:

```yaml
rtl-buddy-filetype: fpga_config

runs:
  - name: packet_filter_ooc
    desc: Packet filter, out of context
    model: packet_filter
    model_path: ../src/models.yaml
    part: xczu7ev-ffvc1156-2-e
    xdc: [constraints/filter_clocks.xdc]
    out-of-context: true
    defines: {FILTER_STAGES: 4}
```

Vivado runs `synth_design -mode out_of_context` and writes the usual report set from the synthesised design, so the result carries utilization and post-synthesis timing, and `design_state: synthesized` instead of `routed`. Timing uses estimated wiring and unplaced ports: compare it with other out-of-context results, not with a routed run. Constrain the clocks in the XDC as for a routed run. `require-timing-met` gates this post-synthesis timing.

Only Vivado has the mode. `out-of-context` with `tool: openxc7`, or a `--bitstream` request for an out-of-context run, is an exit-2 configuration error.
