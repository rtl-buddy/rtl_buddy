## Configure the testbench

In the suite's `tests.yaml`, set `toplevel:` to the design module that Python will drive. Set `cocotb.module` to the Python test module name or a list of names.

```yaml
testbenches:
  - name: tb_my_design
    filelist:
      - my_design.sv
    toplevel: my_design
    cocotb:
      module:
        - test_smoke
        - test_corner_cases

tests:
  - name: cocotb_smoke
    model: my_design
    model_path: ../../design/block/models.yaml
    testbench: tb_my_design
    reglvl: 0
```

Run from the directory containing `tests.yaml`. The example selects an Icarus builder named `icarus`.

```bash
rb --builder icarus test cocotb_smoke
```

- An unsupported simulator family or a missing `toplevel:` is a fatal configuration error.
- `toplevel:` sets `COCOTB_TOPLEVEL` and the compile top. A top set in the builder's `compile-time` options takes precedence for compilation.
- The xezim builder uses cocotb's `libcocotbvpi_vcs` library.

See [Tests YAML](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#testsyaml) for the schema and [Simulation Backends](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/simulators/) for backend differences.
