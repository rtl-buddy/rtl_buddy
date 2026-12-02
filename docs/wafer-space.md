---
description: Build wafer.space’s example chip with rtl_buddy, check its layout before submission, and use the same pad ring and tests to start your own GF180MCU design.
---

# Tape Out on wafer.space

With rtl_buddy you can test your chip at its pins, turn the RTL into a physical layout, and check that layout before sending it to wafer.space. This tutorial builds a small counter on the GF180MCU process. You’ll start with a simulation and finish with a GDS file, the drawing of the chip’s layers that you submit for manufacturing.

## Meet the example chip

The rtl_buddy project template includes wafer.space’s example RTL and its pad-level counter test. The `rb` settings give you the same cell libraries, die dimensions, pad order, and fixed locations for the SRAMs and identification cells as wafer.space’s example. They also select the design-rule checks for this process and run wafer.space’s own precheck on your GDS. [rtl_buddy project template](https://github.com/rtl-buddy/rtl-buddy-project-template) · [wafer.space reference design](https://github.com/wafer-space/gf180mcu-project-template)

We’ll use the smallest slot (`0p5x0p5`) and the foundry’s 5 V libraries (`5v`). In `design/demo_wafer_space_chip/`, `chip_top.sv` connects the pads around the die to `chip_core.sv`. The core contains a 38-bit counter and two SRAMs. On a rising clock edge, reset clears the counter. With reset released, the counter advances when all four digital inputs are high. The test observes the result through the bidirectional pads, which the example configures as outputs.

## Set up the template

Download and unpack the [example project](https://github.com/rtl-buddy/rtl-buddy-project-template/archive/0167cef6a0e161c2ba54b8c22b5053c98b21e5af.zip), or use a checkout of the template that contains `demo_wafer_space_chip`. Install `uv` and put Icarus Verilog, Yosys, OpenROAD, KLayout, Magic, and Netgen on your path. The GF180MCU design-rule checks need KLayout built with Ruby 3. [Tool installation](install.md#external-tools-by-feature)

Run these commands from the template root in one shell. The download script installs the pinned process design kit (PDK), which supplies the physical cells, simulation models, and rule files. It reuses an existing copy if `PDK_ROOT` points to a matching installation.

```bash
uv sync --locked
chip=demo_wafer_space_chip
run=${chip}_0p5x0p5_5v
./synth/demo_wafer_space_chip/download_pdk.sh
uv run rb tool-check --required-for signoff
```

## Test the counter at its pads

```bash
uv run rb test counter_0p5x0p5_5v_rtl -c "verif/$chip/tests.yaml"
```

Icarus simulates the RTL with the pad and SRAM models from the PDK. The test in `verif/demo_wafer_space_chip/test_chip_top.py` drives reset, starts counting, and samples the output pads on the 100th enabled clock edge. A passing test reads **99** at that sampling point. You’ll run the same test against the physical implementation below.

## Build the layout

```bash
uv run rb synth "$run" -c "synth/$chip/synth.yaml"
uv run rb pnr "$run" -c "pnr/$chip/pnr.yaml" -l 1000 --gds
```

Synthesis maps the counter logic to standard cells. The pads and SRAMs already have physical layouts. In `pnr.yaml`, the slot determines how much room the core has and which pads go on each edge. Place-and-route builds that pad ring, places the SRAMs and ID cells, connects power, and routes the signals. The final step adds the protective seal ring and the metal fill needed to meet density rules. [Pad placement and GDS output](concepts/pnr.md#place-a-pad-ring)

Look for `chip_top.gds` in `pnr/demo_wafer_space_chip/artefacts/demo_wafer_space_chip_0p5x0p5_5v/`. The same directory holds `chip_top.routed.pwr.v`, the Verilog netlist with power connections. Test that netlist through the same pads and expect the same count.

```bash
uv run rb test counter_0p5x0p5_5v_gl -c "verif/$chip/tests.yaml"
```

## Check the GDS and submit it

Install wafer.space’s precheck alongside the project. The commands below use `jq` to read the LibreLane version selected by the precheck. If you already have this checkout and environment, set `WS_PRECHECK` to the checkout’s absolute path and `WS_PRECHECK_VENV` to the environment if it lives outside `$WS_PRECHECK/.venv`. [Precheck prerequisites](https://github.com/wafer-space/gf180mcu-precheck#prerequisites)

```bash
git clone https://github.com/wafer-space/gf180mcu-precheck ../gf180mcu-precheck
export WS_PRECHECK="$(cd ../gf180mcu-precheck && pwd)"
librelane_rev=$(jq -r '.nodes.librelane.locked.rev' "$WS_PRECHECK/flake.lock")
uv venv --python 3.12 "$WS_PRECHECK/.venv"
uv pip install --python "$WS_PRECHECK/.venv/bin/python" klayout qrcode pillow \
  "librelane @ https://github.com/librelane/librelane/archive/$librelane_rev.tar.gz"
```

Run the template’s checks on the GDS you just built.

```bash
uv run rb signoff "$run" -c "signoff/$chip/signoff.yaml" -l 1000
```

This runs on your machine. On a Slurm cluster, add `--dispatch slurm` to run each check as a separate job. Open `result.json` under `signoff/demo_wafer_space_chip/artefacts/demo_wafer_space_chip_0p5x0p5_5v/` to see the verdict and the individual results. [Sign-off reports](concepts/signoff.md#read-the-results)

| Result | What to look for |
| --- | --- |
| Process rules | KLayout reports zero design-rule, antenna, and density violations. Magic also reports design-rule violations, which are advisory in this flow. If an antenna violation survives routing, inspect `drt_antennas.rpt` beside the GDS. [Tune global routing](concepts/pnr.md#tune-global-routing) |
| Layout versus schematic (LVS) | Magic extracts a circuit from the GDS and Netgen compares it with the routed netlist. A clean match checks connectivity across the whole chip. This is an additional check supplied by the template. |
| `precheck` and `precheck-cob` | Both run wafer.space’s unmodified checker and should pass. It checks the top cell, die dimensions, and manufacturing rules. Chip-on-board mode also checks the ID and marker locations and the pad openings. |

To submit your chip, put the checked `chip_top.gds` at a URL that wafer.space can download. Enter that URL in your project on the submission platform. **wafer.space runs the acceptance check there and reports the result in your project.** This works independently of GitHub Actions in your repository. [wafer.space submission platform](https://platform.wafer.space/)

## Start your own design

1. **Make one visible change.** In your copy of `chip_core.sv`, change the increment from one to two. In `test_chip_top.py`, change the expected sample from 99 to 198. Run the RTL test again. This gives you a first edit you can see at the pads before spending time on layout.
2. **Replace the counter with your logic.** Keep the port interface to `chip_top.sv` so you can reuse its pad wiring. Drive and sample those pads in a test for your own behavior. If you remove or rename an SRAM, update its placement in `pnr.yaml` and its power-grid connections.
3. **Choose the slot and libraries for your chip.** The template has runs for `0p5x0p5`, `0p5x1`, `1x0p5`, and `1x1`. The `5v` set shares I/O and core supplies. The community `3v3` set has separate I/O supplies. Pick the matching run in synthesis, place-and-route, and sign-off. The supplied tests cover the smallest slot in both sets. For another slot, add matching RTL and routed-netlist models in `models.yaml` and select them in `tests.yaml`.
4. **Build and check your chip.** If you change any pads, list each one once on the correct edge in `floorplan.pad-ring` and preserve the slot’s required openings. Keep the QR code, shuttle ID, project ID, and marker at their template locations for chip-on-board packaging. Repeat synthesis, place-and-route, the routed-netlist test, and full sign-off on the layout you intend to submit.
