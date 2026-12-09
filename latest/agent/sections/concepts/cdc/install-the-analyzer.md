## Install the analyzer

Add `rtl-buddy-cdc` to your project. The project template installs it when you sync the environment.

```bash
uv add "rtl-buddy-cdc[slang]"
uv run rb tool-check --explain rtl-buddy-cdc
```

The default frontend reads the design with Yosys, so put the [rtl-buddy Yosys](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/synthesis/#install-the-tools) on `PATH`. The `slang` extra adds the frontend used by `frontend: slang`. An analysis with a `blackbox` list also needs the `yosys-slang` plugin: set `RTL_BUDDY_SLANG_PLUGIN` to the built `slang.so`.
