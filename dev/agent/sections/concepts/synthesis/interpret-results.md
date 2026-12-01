## Interpret results

Mapped runs report gates and area. A constrained Yosys run reports WNS as clock period minus critical-path delay. OpenROAD reports actual WNS and TNS: negative values are violations, and TNS 0 means no endpoint has negative slack.

Without the effort's `openroad.repair`, OpenROAD times Yosys' netlist as mapped, with no buffering or resizing. One unbuffered high-fanout net, such as a pipeline enable, can then dominate WNS. A constrained OpenROAD run records `timing_repaired` in `--machine` output and labels its description `(pre-repair timing)` or `(repaired timing)`. Turn on `repair` before reading WNS as a measure of logic depth.

A Yosys run passes when the process exits 0, the log has no `ERROR:` line, and no correctness gate fires. An OpenROAD run also needs the OpenROAD stage to exit 0 with no `[ERROR ...]` line. Any failed stage reports `FAIL`; read that stage's log first.

The description says why: the tool's exit code (`Yosys exited with code 17`), the signal that killed it (`Yosys was killed by SIGKILL`), the count of `ERROR` lines, or the gate's finding. The `--machine` event `synth.failed` carries the stage's `log`, the tool's `returncode`, and `signal` when one killed it:

| `returncode` | Meaning |
| --- | --- |
| positive | The tool exited with that code. |
| negative | A signal killed the tool; `signal` names it, such as `SIGKILL` for `-9`. |
| `0` | OpenROAD backend, Yosys stage only: Yosys exited cleanly, then an `ERROR:` line, an unreadable log or a correctness gate failed the run. |
| absent | OpenROAD backend, Yosys stage only: a check failed the run before Yosys started. |
