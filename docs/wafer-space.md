---
description: Take a chip from RTL to a GDS that wafer.space's GF180MCU shuttle accepts, using rtl_buddy alone and the project template's wafer.space example chip, through synthesis, pad ring P&R, seal ring and fill, sign-off with wafer.space's precheck, and gate-level simulation.
---

# Tape Out on wafer.space

This page walks through a chip for [wafer.space](https://wafer.space)'s GF180MCU shuttle, from RTL to a GDS ready to submit, with rtl_buddy alone. It follows the example chip in [`rtl-buddy-project-template`](https://github.com/rtl-buddy/rtl-buddy-project-template), `demo_wafer_space_chip`, which you can copy and change into your own design.

## What wafer.space accepts

wafer.space takes a GDS that passes its [precheck](https://github.com/wafer-space/gf180mcu-precheck) unchanged. The precheck checks the top cell, the die size of the chosen slot, metal density, antenna rules, and KLayout and Magic DRC. With `--cob` (Chip-On-Board packaging) it also checks the ID cells and the pad openings.

The chip must fit one of wafer.space's slots: `1x1` (3932 × 5122 µm, seal ring included), `0p5x1`, `1x0p5` or `0p5x0p5`. Each slot fixes the die area, the core area and the number of pads on each edge.

The example chip builds with either of two library sets of the gf180mcuD PDK:

| Set | Standard cells | Pads | SRAM | Pad supplies |
| --- | --- | --- | --- | --- |
| `5v` | `gf180mcu_fd_sc_mcu7t5v0` | `gf180mcu_fd_io` | `gf180mcu_fd_ip_sram` | Shared with the core |
| `3v3` | `gf180mcu_as_sc_mcu7t3v3` | `gf180mcu_ocd_io` | `gf180mcu_ocd_ip_sram` | DVDD and DVSS, apart from the core's VDD and VSS |

`5v` is the foundry's own libraries. `3v3` is the community libraries, with an IO supply kept apart from the core supply.

## Where the wafer.space facts live

rtl_buddy holds no wafer.space settings. It provides the mechanisms a shuttle needs: a pad ring, seal ring and fill scripts in [P&R](concepts/pnr.md), [sign-off](concepts/signoff.md) checks with external acceptance commands, and [gate-level tests](concepts/tests.md#simulate-a-gate-level-netlist). The project holds the facts:

| Fact | Where in the template |
| --- | --- |
| PDK libraries, pad sites, seal ring and fill scripts, layer map, DRC and LVS decks, cell simulation models | The `gf180mcu_5v` and `gf180mcu_3v3` entries in `root_config.yaml` |
| Power grid, wire RC, tracks and taps | `pnr/gf180mcu/` |
| Slot die and core areas, pad order per edge, ID cell and SRAM locations | `pnr/demo_wafer_space_chip/pnr.yaml`, one run per slot and set |
| The precheck call | `signoff/gf180mcu/precheck.sh`, named as an external check in `signoff/demo_wafer_space_chip/signoff.yaml` |

The same mechanisms serve any PDK and shuttle; another target needs its own entries in those files.

## Set up

You need Yosys, OpenROAD, KLayout, Magic, Netgen and Icarus Verilog on `PATH`. The gf180mcu DRC decks need a KLayout built with Ruby 3. Check them with `rb tool-check`; [Installation](install.md#external-tools-by-feature) maps each tool to the commands that need it.

```bash
git clone https://github.com/rtl-buddy/rtl-buddy-project-template
cd rtl-buddy-project-template
uv sync --locked
./synth/demo_wafer_space_chip/download_pdk.sh    # gf180mcuD into pdk/gf180mcu
uv run rb tool-check --required-for signoff
```

`download_pdk.sh` links `pdk/gf180mcu` to `$PDK_ROOT` when that already holds the pinned PDK version, and otherwise fetches it with `ciel`.

The precheck needs a checkout of [wafer-space/gf180mcu-precheck](https://github.com/wafer-space/gf180mcu-precheck) and a Python environment with its dependencies (LibreLane, `klayout`, `qrcode`, `pillow`). Set `WS_PRECHECK` to the checkout, and `WS_PRECHECK_VENV` to the environment when it is not `$WS_PRECHECK/.venv`.

## Run the flow

Each run is named `demo_wafer_space_chip_<slot>_<set>`, and synthesis, P&R and sign-off use the same name. For the `0p5x0p5` slot and the `5v` set:

```bash
run=demo_wafer_space_chip_0p5x0p5_5v
uv run rb synth $run -c synth/demo_wafer_space_chip/synth.yaml
uv run rb pnr $run -c pnr/demo_wafer_space_chip/pnr.yaml -l 1000 --gds
export WS_PRECHECK=/path/to/gf180mcu-precheck
(cd signoff/demo_wafer_space_chip && uv run rb signoff $run -l 1000 --dispatch slurm)
(cd verif/demo_wafer_space_chip && uv run rb test counter_0p5x0p5_5v_rtl counter_0p5x0p5_5v_gl)
```

| Step | What it does | Read more |
| --- | --- | --- |
| `rb synth` | Maps the chip, pads and SRAM included, to the set's standard cells. The run flattens the design, so the core's constant outputs reach the pads as constants that P&R ties off; see [Known Issues](known-issues.md#openroad-drops-constant-assigns-inside-submodules). | [Synthesis](concepts/synthesis.md) |
| `rb pnr --gds` | Places the pad ring, the ID cells and SRAMs at fixed locations, builds the power grid, places, routes and repairs the core, then streams out the GDS and adds the seal ring and metal fill. | [Place a pad ring](concepts/pnr.md#place-a-pad-ring), [Stream out GDS and PNG](concepts/pnr.md#stream-out-gds-and-png) |
| `rb signoff` | Runs the PDK's KLayout DRC, antenna and density decks, Magic DRC, LVS of the whole chip, and wafer.space's precheck with and without `--cob`. `--dispatch slurm` runs each check as its own job. | [Sign-off](concepts/signoff.md) |
| `rb test` | Runs wafer.space's counter test, ported to cocotb, on the RTL and on the routed netlist with the PDK's cell models. | [Simulate a gate-level netlist](concepts/tests.md#simulate-a-gate-level-netlist) |

For the example chip, P&R takes a few minutes. The precheck takes about 30 minutes on `0p5x0p5` and about two hours on `1x1`.

## What done looks like

- `rb pnr` passes with `gds_status: complete`, `gds_seal_ring: added` and `gds_metal_fill: added`, and its `drt_antennas.rpt` has no `VIOLATED` line. The runs set `gds-mode: strict`, so a cell without layout or a failed seal ring or fill fails the run.
- `rb signoff` passes: no KLayout DRC, antenna or density violations, LVS clean, and both precheck runs exit 0. Magic DRC is advisory, as in wafer.space's own flow.
- The counter test passes on the RTL and on the routed netlist.

The GDS to submit is `pnr/demo_wafer_space_chip/artefacts/<run>/chip_top.gds`.

## Fix an antenna violation

`rb pnr` repairs antennas after routing but passes with a violation left over; the precheck then fails on it. Look for `VIOLATED` in the run's `drt_antennas.rpt`. Reducing the routing capacity of the layers usually spreads the wires enough, for example with the run key `routing-layer-adjustment: 0.1`; see [Tune global routing](concepts/pnr.md#tune-global-routing) and [Known Issues](known-issues.md#an-antenna-violation-left-after-repair-does-not-fail-rb-pnr).

## Make it your own design

Start from the example and keep its structure:

1. Replace the core in `design/demo_wafer_space_chip/` and keep `chip_top`, which wires the core to the pads. Change the pad counts per edge only within what the slot allows.
2. Keep the ID cells, marker and logo, and their locations in `pnr.yaml`: the precheck with `--cob` looks for them.
3. Update each run's `floorplan.pad-ring` when the pads change: every pad listed exactly once, in order along its edge.
4. Drop the runs for slots and sets you do not build, in `synth.yaml`, `pnr.yaml`, `signoff.yaml` and the test suite.
5. Rewrite the counter test for your core, and keep a gate-level model so the same test runs on the routed netlist.

The template's [`pnr/demo_wafer_space_chip/README.md`](https://github.com/rtl-buddy/rtl-buddy-project-template/blob/main/pnr/demo_wafer_space_chip/README.md) lists every file of the example and its attribution.
