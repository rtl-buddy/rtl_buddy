## Run one test

The `basic` test checks that the ALU gives the expected result for each operation. RTL Buddy reads the test from `tests.yaml`, builds the simulation, and reports the result.

```bash
uv run rb test basic -c verif/demo_tiny_alu/tests.yaml
```

Look for `basic` marked `PASS` in the results table.

| Test | Result |
| --- | --- |
| `basic` | `PASS` |

If it fails, start with the compile or simulation log in `verif/demo_tiny_alu/artefacts/basic/`. The same directory holds the trace you can open in the [waveform viewer](https://rtl-buddy.github.io/rtl_buddy/latest/gui-features/#look-at-the-waveform). [Tests](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/tests/)
