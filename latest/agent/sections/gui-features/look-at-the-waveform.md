## Look at the waveform

In Surfer, follow the ALU’s `op`, `a`, and `b` inputs, then look at the result `y` and the mismatch counter. To load the groups shown here, save a copy of `verif/demo_tiny_alu/tb_top.surfer` as `verif/demo_tiny_alu/basic.surfer` before opening the waveform.

Install the RTL Buddy build of Surfer. From the template root, open the trace from the `basic` test. If you have not run the test yet, `rb wave` runs it in debug mode to create a trace. [Install Surfer](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/wave/#install-surfer)

```bash
(cd verif/demo_tiny_alu && uv run rb wave basic)
```

![The basic test in Surfer, with groups for ALU inputs, result and flags, and scoreboard counters](../static/img/tour/wave-tiny-alu-basic.png)
