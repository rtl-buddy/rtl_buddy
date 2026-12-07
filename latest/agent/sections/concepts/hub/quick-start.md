## Quick start

Open the example ALU subsystem in the schematic. Set up the project template with `uv sync --locked --python 3.11`. The template installs the schematic renderer. Put Verible's `verible-verilog-syntax` on `PATH`, then run this from the template root. [Set up the project template](https://rtl-buddy.github.io/rtl_buddy/latest/tour/#follow-along) · [Install Verible](https://rtl-buddy.github.io/rtl_buddy/latest/install/#external-tools-by-feature)

```bash
uv run rb hub start --serve-viewer --model demo_tiny_alu_subsys_top \
    --models-file design/demo_tiny_alu_subsys/models.yaml
```

Open the printed `http://127.0.0.1:<http_port>/` URL and choose **Schematic** (`/sch`). Expand `u_compute` to find the ALU. If it fails to render, check the renderer and Verible. [Renderer setup](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/hier/#install-the-renderer)

If a card is disabled, follow the command on it to produce its data, then reload. From a second shell in the project, use `uv run rb hub status` to see what is connected, `uv run rb hub log --follow` to follow the log file, or `uv run rb hub stop` to stop the hub.

`rb hub start` stays in the foreground by default. Use `--daemon` to run it in the background and log to `.rtl-buddy/hub.log`. An early failure returns non-zero and prints the tail of the log.
