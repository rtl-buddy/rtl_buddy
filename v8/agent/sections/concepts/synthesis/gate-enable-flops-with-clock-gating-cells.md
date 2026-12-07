## Gate enable flops with clock-gating cells

By default every flop with a load enable maps to an enable flop that recirculates its output through a mux and is clocked every cycle. Production flows replace those with clock-gating cells, so an open-PDK run overstates their area and clock power. `clock-gating-min-flops` inserts integrated clock-gating cells (ICGs) with Yosys `clockgate`:

```yaml
cfg-synth-efforts:
  - name: gated
    yosys:
      clock-gating-min-flops: 8
```

Set the minimum in an effort, in `cfg-synth-tools.opts`, or under `tool_overrides.<tool>.clock_gating_min_flops`. The run override wins, followed by effort and tool config. Use `0` to turn it off. Gating applies to rising-edge flops. When a synchronous reset takes priority over enable, the clock still ticks on reset, so flops with different resets get separate gates. To choose the gate instead of using the Liberty selection, set `clock-gating-cell` on the synthesis platform. For example, use `clock-gating-cell: 'sky130_fd_sc_hd__dlclkp_1 GATE:CLK:GCLK'`. An unmapped run warns `synth.clock_gating_ignored`.

Set `clock-gating-max-flops` to split groups larger than the limit across copies of the gate. The default `0` means no limit. Keep the maximum at or above the minimum. Look for `icg_split:` in `synth.log`. Multiple-output gates are left whole with `synth.icg_not_split`, and gates instantiated in RTL are left alone. Setting a maximum without enabling gating warns `synth.clock_gating_max_ignored`.
