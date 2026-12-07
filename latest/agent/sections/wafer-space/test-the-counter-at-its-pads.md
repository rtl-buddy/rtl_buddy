## Test the counter at its pads

```bash
uv run rb test counter_0p5x0p5_5v_rtl -c "verif/$chip/tests.yaml"
```

Icarus simulates the RTL with the pad and SRAM models from the PDK. The test in `verif/demo_wafer_space_chip/test_chip_top.py` drives reset, starts counting, and samples the output pads on the 100th enabled clock edge. A passing test reads **99** at that sampling point. You’ll run the same test against the physical implementation below.

If the simulation cannot start, run `uv run rb tool-check --explain icarus` and open `verif/demo_wafer_space_chip/rtl_buddy.log` for the first error.
