## Check the GDS and submit it

Put Magic and Netgen on `PATH` alongside KLayout. Check the tools with `uv run rb tool-check --required-for signoff`.

Install wafer.space’s precheck alongside the project. The commands below need Git and `jq`. They read the LibreLane version selected by the precheck and install it in a Python 3.12 environment. If you already have this checkout and environment, set `WS_PRECHECK` to the checkout’s absolute path and set `WS_PRECHECK_VENV` if the environment lives outside `$WS_PRECHECK/.venv`. [Precheck prerequisites](https://github.com/wafer-space/gf180mcu-precheck#prerequisites)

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

This runs on your machine. For this slot, the precheck can take about 30 minutes. On a Slurm cluster, add `--dispatch slurm` to run each check as a separate job. Open `result.json` under `signoff/demo_wafer_space_chip/artefacts/demo_wafer_space_chip_0p5x0p5_5v/` to see the verdict and the individual results. [Sign-off reports](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/signoff/#read-the-results)

| Result | What to look for |
| --- | --- |
| Process rules | KLayout reports zero design-rule, antenna, and density violations. Magic also reports design-rule violations, which are advisory in this flow. If the antenna check fails, look for `VIOLATED` in `drt_antennas.rpt` beside the GDS. [Tune global routing](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-timing/#tune-global-routing) |
| Layout versus schematic (LVS) | Magic extracts a circuit from the GDS and Netgen compares it with the routed netlist. A clean match checks connectivity across the whole chip. This is an additional check supplied by the template. |
| `precheck` and `precheck-cob` | Both run wafer.space’s unmodified checker and should pass. It checks the top cell, die dimensions, and manufacturing rules. Chip-on-board mode also checks the ID and marker locations and the pad openings. |

To submit your chip, put the checked `chip_top.gds` at a URL that wafer.space can download. Enter the URL in your project on the submission platform, then check the acceptance result there. [wafer.space submission platform](https://platform.wafer.space/)
