## Capture SAIF activity

Use a routed layout and a simulation trace to estimate the power of a workload. Start from the same template root after [mapped synthesis](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#run-power-analysis). You need OpenROAD to route the design and Verilator to run `csr_smoke`, a test that writes to the subsystem's registers and checks the results. The debug test writes an FST waveform. `rb saif` converts it to a record of how often signals transition and how long they spend at each logic value.

```bash
uv run rb pnr demo_tiny_alu_subsys_pnr_nangate45 -c pnr/demo_tiny_alu_subsys/pnr.yaml -l 1000
uv run rb -M debug test csr_smoke -c verif/demo_tiny_alu_subsys/tests.yaml
uv run rb saif verif/demo_tiny_alu_subsys/artefacts/csr_smoke/dump.fst \
  verif/demo_tiny_alu_subsys/artefacts/csr_smoke/dump.saif
uv run rb power demo_tiny_alu_subsys_power_postpnr -c power/demo_tiny_alu_subsys/power.yaml -l 1000
```

Look for `PASS` beside `demo_tiny_alu_subsys_power_postpnr`. In `power/demo_tiny_alu_subsys/artefacts/demo_tiny_alu_subsys_power_postpnr/`, open `power.rpt` for the `Total` row and `activity_census.rpt` for the activity sources OpenROAD used. Before relying on the total for your workload, look for warnings about unused trace activity or a clock-rate mismatch. [Check how the trace was used](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#check-how-the-trace-was-used), [Check the trace's clock rates](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#check-the-traces-clock-rates)

If the routed database is missing, check the P&R run's `pnr.log`. If `dump.fst` is missing, check that the debug test passed before converting its waveform.

### Convert other waveforms

The converter accepts FST or VCD. If the trace starts at the testbench, set `activity.scope` to the design top. Conversion time grows with the number of value changes, and memory with the number of time steps.

Names are written in the form OpenROAD's `read_saif` reads, so one name cannot fail the whole read. An escaped Verilog name loses its leading backslash: the trace's `\u_a.n1` is written `u_a.n1`, and a bracket in a name is written `\[`. A net or instance whose name has no readable form is left out, an instance with everything beneath it, and `rb saif` warns with the count (`saif.names_skipped`). See [Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#rb-saif-leaves-out-names-read_saif-cannot-read).
