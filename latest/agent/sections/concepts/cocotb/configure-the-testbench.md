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
- `toplevel:` becomes `COCOTB_TOPLEVEL` and also sets the compile top (Verilator `--top-module`, VCS `-top`, Icarus and xezim `-s`), unless the builder's `compile-time` options already set one.
- RTL Buddy connects cocotb to the simulator through VPI. With xezim it loads cocotb's `libcocotbvpi_vcs` through `--vpi-lib`.

See [Tests YAML](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#testsyaml) for the schema and [Simulation Backends](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/simulators/) for backend differences.
