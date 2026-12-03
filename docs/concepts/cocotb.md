---
description: Configure cocotb testbenches for Verilator, Icarus Verilog, xezim, or VCS and interpret their results.
---

# cocotb Testbenches

Use cocotb to drive and check your design from Python. RTL Buddy runs the Python testbench and reports its verdict in the test summary. Choose a builder in the `verilator`, `icarus`, `xezim`, or `vcs` simulator family.

## Install cocotb

From the project directory, install cocotb in the same Python environment as RTL Buddy.

```bash
uv add cocotb
```

If compilation reports a missing `cocotb-config`, check that cocotb is installed in that environment.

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

See [Tests YAML](../reference/yaml.md#testsyaml) for the schema and [Simulation Backends](simulators.md) for backend differences.

## Interpret results

Check the verdict in the test summary and open `cocotb_results.xml` in the test's artefact directory for details. RTL Buddy reads the verdict from that file. The summary shows up to the first three failure messages and counts the rest. Leave transcript `PASS` and `FAIL` markers to testbenches that use log-based verdicts.
