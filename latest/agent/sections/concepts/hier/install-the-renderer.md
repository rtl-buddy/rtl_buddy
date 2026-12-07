## Install the renderer

Install `rtl-buddy-sch` to get the `rtl-buddy-view` executable. For the default frontend, put Verible's `verible-verilog-syntax` executable on `PATH`. Use `tool-check` to confirm both tools are available. [Install Verible](https://rtl-buddy.github.io/rtl_buddy/latest/install/#external-tools-by-feature)

```bash
uv tool install rtl-buddy-sch
rb tool-check --explain rtl-buddy-view
rb tool-check --explain verible
```

Use `--tool /absolute/path/to/rtl-buddy-view` to select a specific executable. Install these tools when you need the corresponding options.

- Graphviz `dot`, to convert DOT to SVG or PNG.
- `pyslang`, for `--frontend slang`.

If an older `rtl-buddy-view` package conflicts with `rtl-buddy-sch`, see [Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#the-viewer-distribution-and-executable-have-different-names).
