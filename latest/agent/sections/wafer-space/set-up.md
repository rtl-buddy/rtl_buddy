## Set up

You need Yosys, OpenROAD, KLayout, Magic, Netgen and Icarus Verilog on `PATH`. The gf180mcu DRC decks need a KLayout built with Ruby 3. Check them with `rb tool-check`; [Installation](https://rtl-buddy.github.io/rtl_buddy/latest/install/#external-tools-by-feature) maps each tool to the commands that need it.

```bash
git clone https://github.com/rtl-buddy/rtl-buddy-project-template
cd rtl-buddy-project-template
uv sync --locked
./synth/demo_wafer_space_chip/download_pdk.sh    # gf180mcuD into pdk/gf180mcu
uv run rb tool-check --required-for signoff
```

`download_pdk.sh` links `pdk/gf180mcu` to `$PDK_ROOT` when that already holds the pinned PDK version, and otherwise fetches it with `ciel`.

The precheck needs a checkout of [wafer-space/gf180mcu-precheck](https://github.com/wafer-space/gf180mcu-precheck) and a Python environment with its dependencies (LibreLane, `klayout`, `qrcode`, `pillow`). Set `WS_PRECHECK` to the checkout, and `WS_PRECHECK_VENV` to the environment when it is not `$WS_PRECHECK/.venv`.
