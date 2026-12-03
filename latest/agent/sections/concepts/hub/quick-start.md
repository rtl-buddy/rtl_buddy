## Quick start

Install `rtl-buddy-sch` for the schematic, then start the hub from your project root. Live waveform integration also needs the RTL Buddy build of Surfer. [Installation](https://rtl-buddy.github.io/rtl_buddy/latest/install/#external-tools-by-feature) · [Waveform Viewer](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/wave/)

```bash
uv run rb hub start --serve-viewer
```

Open the printed `http://127.0.0.1:<http_port>/` URL. The landing page shows which views are ready. If a card is disabled, follow the command on that card to produce its data, then reload.

| Route | App |
| --- | --- |
| `/sch` | Interactive schematic |
| `/gph` | Design knowledge graph |
| `/cov` | Coverage browser |
| `/phy` | Synthesis area and power browser |

From a second shell in the project, check what is connected, follow the log, or stop the hub.

```bash
uv run rb hub status
uv run rb hub log --follow
uv run rb hub stop
```

`rb hub start` stays in the foreground by default. Use `--daemon` to run it in the background and log to `.rtl-buddy/hub.log`. An early failure returns non-zero and prints the tail of the log.
