## Simulate a gate-level netlist

A model's `netlist:` block makes it a gate-level model: instead of RTL, it compiles the netlist of a synthesis or P&R run with the PDK's cell models. Tests use it like any other model, so the same testbench can run on the RTL and on the netlist.

```yaml
models:
  - name: counter
    filelist: [counter.sv]
  - name: counter_gl
    top: counter
    filelist: []
    netlist:
      pnr: counter_pnr
      config: ../pnr/pnr.yaml
      power-pins: true
```

- `pnr` names a `pnr.yaml` run and takes its `<top>.routed.v`; with `power-pins: true` it takes `<top>.routed.pwr.v`, which has supply pins. `synth` names a `synth.yaml` run and takes its `synth_netlist.v`. `config` is that YAML file, relative to `models.yaml`.
- The PDK is the one the run's platform names. Its `sim-models:` block lists the cell models and the defines they need; `power-defines` are added for a netlist with supply pins. See [PDK sign-off and simulation models](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#pdk-sign-off-and-simulation-models).
- The model's filelist holds, in order: the defines, the cell models, the netlist, then the model's own `filelist:` entries. `rb elab` reads the same entries, so an elaboration checks the netlist against the cell models.
- A netlist that is not on disk fails the filelist and names the command that writes it, such as `rb pnr counter_pnr -c ../pnr/pnr.yaml`.

Cell models often use user-defined primitives and timing constructs that Icarus handles and Verilator handles poorly; select the `icarus` builder for gate-level tests (see [Select a builder](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/simulators/#select-a-builder)). With `power-pins: true` the model's top has supply ports; whether the bench must drive them depends on the PDK's models.
