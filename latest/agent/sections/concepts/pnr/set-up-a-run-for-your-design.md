## Set up a run for your design

Start with a mapped netlist from `rb synth`. Add a P&R platform to `root_config.yaml`. It selects a process design kit (PDK), a timing corner, and layout settings such as the clock-tree buffer. The PDK gives OpenROAD the cell libraries, layer rules and layouts. The corner describes the process, voltage and temperature used for timing. The example assumes the `nangate45` PDK is already configured in `cfg-pdks`. [Configure the PDK](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/synthesis/#configure-tools-and-the-pdk)

```yaml
cfg-pnr-platforms:
  - name: nangate45_typ
    pdk: nangate45
    corner: typ
    cts-buffer: BUF_X4
    routing-layers: {signal: metal2-metal8, clock: metal4-metal8}
```

Save the run in `pnr/alu/pnr.yaml`. This example expects `alu_synth` in `synth/alu/synth.yaml` and the block’s timing constraints in `synth/alu/alu.sdc`. Paths in the YAML are relative to `pnr.yaml`. The synthesis entry supplies the top module.

```yaml
rtl-buddy-filetype: pnr_config
runs:
  - name: alu_pnr
    desc: ALU at the typical corner
    synth: alu_synth
    synth-path: ../../synth/alu/synth.yaml
    constraints: ../../synth/alu/alu.sdc
    platform: nangate45_typ
    floorplan: {utilization: 0.55, aspect: 1.0, core-margin: 2.0}
```

From the project root, run:

```bash
rb pnr alu_pnr -c pnr/alu/pnr.yaml
```

Look for the verdict in the summary. Open `pnr/alu/artefacts/alu_pnr/timing.rpt` to see how the routed design meets its timing constraints. If the run fails, read `pnr.log` in the same directory. Copy out any outputs you want to retain before rerunning. A refused `--resume` stops before clearing them. [Fix a failed run](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#fix-a-failed-run)

Use `--list` to see the runs in the suite. With no run name, `rb pnr` runs every entry whose `reglvl` is within `-l`, building hardened blocks before the runs that use them. Install KLayout before requesting GDS or PNG output. [Stream out GDS and PNG](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#stream-out-gds-and-png)

An older OpenROAD runs with a warning. A build whose version has no leading release number, such as `HEAD-HASH-NOTFOUND`, skips the version check and cannot resume a run. [Run stages as separate sessions](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-runs/#run-stages-as-separate-sessions)
