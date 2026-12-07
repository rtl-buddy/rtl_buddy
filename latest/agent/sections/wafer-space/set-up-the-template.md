## Set up the template

Download and unpack the [example project](https://github.com/rtl-buddy/rtl-buddy-project-template/archive/b368c01fa1e91f455d00ee037f5268e1015d8e60.zip), or use a checkout of the template that contains `demo_wafer_space_chip`. The first simulation needs `uv` and Icarus Verilog on `PATH`. The layout and sign-off steps introduce their own tools. [Tool installation](https://rtl-buddy.github.io/rtl_buddy/latest/install/#external-tools-by-feature)

Run these commands from the template root in one shell. The download script installs the pinned process design kit (PDK), which supplies the physical cells, simulation models, and rule files. It reuses an existing copy if `PDK_ROOT` points to a matching installation.

```bash
uv sync --locked
chip=demo_wafer_space_chip
run=${chip}_0p5x0p5_5v
./synth/demo_wafer_space_chip/download_pdk.sh
```
