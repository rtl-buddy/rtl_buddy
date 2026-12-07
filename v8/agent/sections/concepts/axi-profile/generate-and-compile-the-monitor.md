## Generate and compile the monitor

Once you have a manifest, run from the directory containing `models.yaml` or select it with `-c`.

```bash
rb axi-profile gen-monitor soc_top --time-precision 1ps
```

Add the generated file to the testbench filelist, then run the test with tracing enabled. The monitor uses SystemVerilog `bind` to attach to the design.

- `--time-precision` must equal the wrapping testbench's IEEE 1800 `timeprecision`; a mismatch scales timestamps wrongly.
- `--buffer-cap` bounds each bundle's in-memory FIFO.
- The monitor drains its buffers only at `$finish`, so the simulation must exit normally.
