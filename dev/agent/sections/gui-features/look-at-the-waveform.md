## Look at the waveform

In Surfer, follow the ALU’s `op`, `a`, and `b` inputs, then look at the result `y` and the mismatch counter. A saved waveform layout in the template groups these signals so you can find them again on the next run.

Install [the RTL Buddy build of Surfer](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/wave/#install-surfer) and [run the `basic` test](https://rtl-buddy.github.io/rtl_buddy/dev/tour/#run-one-test) to create a trace. Run the command below from the template root to open it.

```bash
(cd verif/demo_tiny_alu && uv run rb wave basic)
```

![The basic test in Surfer, with groups for ALU inputs, result and flags, and scoreboard counters](../static/img/tour/wave-tiny-alu-basic.png)
