## Where the wafer.space facts live

rtl_buddy holds no wafer.space settings. It provides the mechanisms a shuttle needs: a pad ring, seal ring and fill scripts in [P&R](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/), [sign-off](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/signoff/) checks with external acceptance commands, and [gate-level tests](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/tests/#simulate-a-gate-level-netlist). The project holds the facts:

| Fact | Where in the template |
| --- | --- |
| PDK libraries, pad sites, seal ring and fill scripts, layer map, DRC and LVS decks, cell simulation models | The `gf180mcu_5v` and `gf180mcu_3v3` entries in `root_config.yaml` |
| Power grid, wire RC, tracks and taps | `pnr/gf180mcu/` |
| Slot die and core areas, pad order per edge, ID cell and SRAM locations | `pnr/demo_wafer_space_chip/pnr.yaml`, one run per slot and set |
| The precheck call | `signoff/gf180mcu/precheck.sh`, named as an external check in `signoff/demo_wafer_space_chip/signoff.yaml` |

The same mechanisms serve any PDK and shuttle; another target needs its own entries in those files.
