## What wafer.space accepts

wafer.space takes a GDS that passes its [precheck](https://github.com/wafer-space/gf180mcu-precheck) unchanged. The precheck checks the top cell, the die size of the chosen slot, metal density, antenna rules, and KLayout and Magic DRC. With `--cob` (Chip-On-Board packaging) it also checks the ID cells and the pad openings.

The chip must fit one of wafer.space's slots: `1x1` (3932 × 5122 µm, seal ring included), `0p5x1`, `1x0p5` or `0p5x0p5`. Each slot fixes the die area, the core area and the number of pads on each edge.

The example chip builds with either of two library sets of the gf180mcuD PDK:

| Set | Standard cells | Pads | SRAM | Pad supplies |
| --- | --- | --- | --- | --- |
| `5v` | `gf180mcu_fd_sc_mcu7t5v0` | `gf180mcu_fd_io` | `gf180mcu_fd_ip_sram` | Shared with the core |
| `3v3` | `gf180mcu_as_sc_mcu7t3v3` | `gf180mcu_ocd_io` | `gf180mcu_ocd_ip_sram` | DVDD and DVSS, apart from the core's VDD and VSS |

`5v` is the foundry's own libraries. `3v3` is the community libraries, with an IO supply kept apart from the core supply.
