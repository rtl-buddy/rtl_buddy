## Run synthesis

To try generic synthesis, start from the root of a [configured template project](https://rtl-buddy.github.io/rtl_buddy/latest/quickstart/) with [Yosys installed](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/synthesis/#install-the-tools). The template's small ALU run uses generic cells, so it needs no process design kit (PDK).

```bash
uv run rb synth demo_tiny_alu_synth_generic -c synth/demo_tiny_alu/synth.yaml
```

Look for `PASS` and `synth/demo_tiny_alu/artefacts/demo_tiny_alu_synth_generic/synth.rtlil`, the generic netlist. If the run fails, read `synth.log` beside it. For a netlist that layout can use, follow the [Features Tour's mapped synthesis example](https://rtl-buddy.github.io/rtl_buddy/latest/tour/#synthesize).

Use `--list` to see a suite's named runs. From the template root, you can also use its regression manifest to run the default synthesis suites.

```bash
uv run rb synth --list -c synth/demo_tiny_alu/synth.yaml
uv run rb synth-regression -c synth_regression.yaml
```

Add `--reg-level 1000` after setting up the tools and PDKs for the template's mapped runs. For your own suites, list the configs in a [synthesis regression manifest](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#synth_regressionyaml).
