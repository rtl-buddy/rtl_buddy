## Analyze power

To estimate power for the routed layout, record which signals switch during a simulation and feed that activity to OpenROAD. Run this after synthesis and layout. You’ll also need Verilator for the simulation.

```bash
uv run rb test csr_smoke -c verif/demo_tiny_alu_subsys/tests.yaml
uv run rb saif verif/demo_tiny_alu_subsys/artefacts/csr_smoke/dump.fst \
               verif/demo_tiny_alu_subsys/artefacts/csr_smoke/dump.saif
uv run rb power -c power/demo_tiny_alu_subsys/power.yaml -l 1000
```

Look for the row ending in `power_postpnr` to see the estimate using the routed layout and activity from the simulation. This run estimated 2.81 mW total. Other rows use the synthesized netlist and different activity inputs. [Power Analysis](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/)
