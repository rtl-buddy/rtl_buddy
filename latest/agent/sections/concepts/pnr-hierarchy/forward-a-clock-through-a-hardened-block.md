## Forward a clock through a hardened block

A block that passes its clock on to an output port, for blocks abutted in a chain, declares it in its SDC as a generated clock of ratio 1:

```tcl
create_generated_clock -name clk_fwd -source [get_ports clk_i] -divide_by 1 [get_ports clk_o]
```

The default timing model can stop the clock at the first block's `clk_i`, leaving downstream blocks unclocked. [Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#a-hardened-blocks-timing-model-stops-a-forwarded-clock)

`abstract: {forwarded-clocks: arc}` makes `clk_o` a clock path:

```yaml
    harden: true
    abstract: {forwarded-clocks: arc}
```

- For a generated clock between two ports, use `-divide_by 1`, `-multiply_by 1`, or `-combinational` without a ratio. The abstract replaces that output's timing groups with a combinational arc that carries the block's forwarding delay by output load. Use `-invert` when the output has opposite polarity. An arc with the wrong polarity fails the abstract. Other timing groups are preserved.
- Check `forwarded_clocks` in `abstract.manifest.json` for each arc's `from`, `to`, and `sense`. If a clock on an output is unsupported, `pnr.abstract_forwarded_clock_skipped` warns and the model keeps that output's existing arcs. This also leaves a supported clock on the same output unforwarded. A block without qualifying forwarded clocks warns `pnr.abstract_no_forwarded_clocks`.
- Inside the block, `dont-touch` and `cts-root-taps` keep the forwarding buffer as placed and on the clock's root net, so the arc is that buffer and its wire ([Forward a clock with a root tap](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-timing/#forward-a-clock-with-a-root-tap)).
- The parent needs no SDC for the forwarded clock; a `create_generated_clock` on `u_blk/clk_o` still names it. Sign off with flat timing of the stitched netlist and parasitics: the abstract times the boundary on scalar setup and hold values.

Without the key, restate the forwarded clock on each instance's `clk_o` in the parent's SDC, with the block's forwarding delay as source latency.
