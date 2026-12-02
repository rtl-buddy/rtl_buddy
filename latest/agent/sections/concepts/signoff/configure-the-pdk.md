## Configure the PDK

The `signoff-tools:` block of a `cfg-pdks` entry names the decks and setup files. Each block is optional, and each one present makes checks available:

| Block | Check names | What runs |
|---|---|---|
| `klayout.<deck>` | `klayout-<deck>` | `klayout -b -zz -r <runset>` with `input`, `topcell`, `report` and the deck's `defines` as `-rd name=value` |
| `magic` | `magic-drc` | Magic reads the GDS, flattens the `flatglob` cells and runs `drc check` in `drc-style` |
| `lvs` (needs `magic`) | `lvs` | Magic extracts a SPICE netlist from the GDS; Netgen compares it with the powered netlist using the PDK's setup |

```yaml
cfg-pdks:
  - name: mypdk
    # ...
    signoff-tools:
      env: {PDK_ROOT: /opt/pdks}
      klayout:
        drc:
          runset: /opt/pdks/mypdk/libs.tech/klayout/drc/mypdk.drc
          defines: {feol: true, beol: true}
          cpus-define: threads
        antenna:
          runset: /opt/pdks/mypdk/libs.tech/klayout/drc/mypdk_antenna.drc
      magic:
        rcfile: /opt/pdks/mypdk/libs.tech/magic/mypdk.magicrc
        flatglob: ["*_CDNS_*"]
      lvs:
        setup: /opt/pdks/mypdk/libs.tech/netgen/mypdk_setup.tcl
        spice: /opt/pdks/mypdk/libs.ref/cells/spice/cells.spice
```

`env` is set for every sign-off tool and external check, for example the variables a Magic rc file reads. `cpus-define` names the deck define that receives the CPU count the check runs with. `spice` names the cell SPICE netlists: Magic reads them for port order and Netgen for the cells' contents. Every key is in the [YAML reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#signoffyaml).
