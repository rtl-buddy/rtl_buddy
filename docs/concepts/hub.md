---
description: Open the schematic, graph, coverage, and area and power views in your browser. Connect Surfer and your editor, switch designs, and diagnose missing views or connections.
---

# Hub (`rb hub`)

Use `rb hub` to browse the design and share selections between the browser, waveform, and source editor. [See the connected views](../gui-features.md#browse-it-live-in-the-hub)

## Quick start

Open the example ALU subsystem in the schematic. Set up the project template with `uv sync --locked --python 3.11`. The template installs the schematic renderer. Put Verible's `verible-verilog-syntax` on `PATH`, then run this from the template root. [Set up the project template](../tour.md#follow-along) · [Install Verible](../install.md#external-tools-by-feature)

```bash
uv run rb hub start --serve-viewer --model demo_tiny_alu_subsys_top \
    --models-file design/demo_tiny_alu_subsys/models.yaml
```

Open the printed `http://127.0.0.1:<http_port>/` URL and choose **Schematic** (`/sch`). Expand `u_compute` to find the ALU. If it fails to render, check the renderer and Verible. [Renderer setup](hier.md#install-the-renderer)

If a card is disabled, follow the command on it to produce its data, then reload. From a second shell in the project, use `uv run rb hub status` to see what is connected, `uv run rb hub log --follow` to follow the log file, or `uv run rb hub stop` to stop the hub.

`rb hub start` stays in the foreground by default. Use `--daemon` to run it in the background and log to `.rtl-buddy/hub.log`. An early failure returns non-zero and prints the tail of the log.

## Start with a model or testbench

Install `rtl-buddy-sch` for your own project. From the project root, run `rb hub start --serve-viewer` and use the browser's model or test picker. Add `--model NAME` to open a model at startup. With no unique match, the hub reports the candidates. Pass `--models-file PATH` to choose the file when names overlap. [Installation](../install.md#external-tools-by-feature)

The hub caches views. Restart it after changing RTL. If a build fails, the hub reports the failure and leaves the requested view unavailable.

## Design knowledge graph pane

To follow a requirement through its design and tests, build the graph from the project root and open `/gph` at the URL printed by the hub.

```bash
rb graph build
rb graph results
rb hub start --serve-viewer
```

Select a node to highlight the instance in the schematic, open its source if that node has a file location, and focus coverage on that selection. A module node selects the instance closest to the top of the hierarchy. A model with `graph: false` has no position in the design hierarchy, so its send buttons are disabled and explain why.

Reload after rebuilding the graph or refreshing results. To color modules by area or power, turn on `heat`. [Physical heat on the graph](graph.md#physical-heat-on-the-graph)

## Coverage pane

After collecting coverage, open `/cov` to find missed source points or see which tests exercised a covered point. Select a source location to open the connected editor, or a module to focus the graph. Reload after a new run. [Coverage](coverage.md)

Use `figures` to switch the totals, file list, and tests table between per-elaboration counts (the default) and source points, like `rb cov summary --by-source`. The files and order stay the same. Hover over the header to see the other count. Open `/cov?by=source` to start on source points. The address keeps `?by=` as you switch.

From a script, send `rb hub send cov-focus TARGET --by source` or `--by elaboration` to make the same selection, including for a pane that opens later. `--by` applies even if the target is absent from the run. Omit `--by` to keep the current choice.

## Synth+power pane

After `rb synth` or `rb power`, open `/phy` to see the cells, area, and power reported for your design. Select a module to focus the graph or an instance to select it in the schematic. A selection from another view highlights the matching instance row.

If you only have synthesis or power results, the pane names the command that produces the rest. [Pair synthesis and power results](phys.md#read-a-model-with-only-one-half)

### Select a run

The run dropdown lists the 50 newest runs. A refused selection keeps the current run on screen and reports the reason.

## AXI-perf overlay and notebook spawning

Start with a per-test `axi-perf.json` to add AXI performance data to generated schematics:

```bash
rb hub start --serve-viewer \
  --axi-perf-from <suite>/artefacts/axi/<test>/axi-perf.json
```

Keep `axi-perf.json` at the per-test path shown above. The hub uses that path to identify the suite and test.

After setting up the notebook and saving the per-test Parquet file, open it from the schematic. Select a bundle to see it in both views. [Notebook setup](axi-profile.md#open-the-transaction-notebook)

## Diagnose view errors

When a schematic fails to load, use the `error.kind` in the JSON from `GET /view.json` to choose a recovery.

| Kind | Meaning | Recovery |
| --- | --- | --- |
| `view_generation_failed` | Filelist, parse or elaboration failed. | Read `log_tail` or `log_path`, fix the model, then request it again. |
| `unknown_model` | No unique matching model exists. | Correct the name or pass `--models-file`. |
| `no_active_model` | No model or prebuilt view is selected. | Request `?model=NAME` or start with `--model`. |
| `no_project_root` | The hub cannot find project configuration. | Start inside the project. |

## Discovery and configuration

Apps find `.rtl-buddy/hub.json` by walking up from their working directory. For an app outside the project tree, set `RTL_BUDDY_HUB=<host>:<port>` to the file’s `tcp` address. The file also records the hub’s process ID and HTTP port.

To choose ports, a log file, or signal-name mappings, create `.rtl-buddy/hub.toml` in the project.

```toml
[hub]
listen_port = 0
http_port = 0
log_path = ".rtl-buddy/hub.log"

[mapping]
tb_prefix = "tb.dut."
view_json = ".rtl-buddy/view.json"

[[mapping.signal_aliases]]
wave = "tb.legacy_dut.clk"
view = "tb.dut.clk"
```

Port `0` lets the OS choose a free port. Relative paths resolve from the project root. Signal aliases apply before `tb_prefix` is removed. Use `[hub]` and `[mapping]` as the top-level sections. Unknown sections cause an error, and unknown keys within those sections are ignored. Check edits with `rb hub config validate`.

## Connect peers

The hub allows one connection per client origin. A second browser tab for the same app disconnects the first. To use the first tab again, take the connection back there. `rb hub status` uses the [protocol origin names](#protocol-and-adapters). For live waveform integration, use the RTL Buddy build of Surfer. [Waveform Viewer](wave.md)

## Drive the hub from the CLI

Send an action to a running hub from a terminal or script. Use `state` to inspect the current selection before you change it.

```bash
rb hub send state
rb hub send capture --out schematic.png --format png
```

All verbs and arguments are in the [CLI reference](../reference/cli.md#hub-send).

The hub remembers the latest selection and the latest graph, coverage, and physical focus. A focus sent before its app opens is delivered when the app connects. If an action exits non-zero, check the hub error for an unknown ID, a disconnected target, or a Surfer rejection.

## Protocol and adapters

| HTTP endpoint | Response |
| --- | --- |
| `GET /models`, `GET /tests` | Models with view status, or runnable testbench views. |
| `GET /view.json?model=NAME`, `GET /view.json?test=NAME` | Build or load a view and make it active. |
| `GET /graph.json` | Graph with saved test results and coverage. Without a graph, returns 404 with a command hint. |
| `GET /cov.json`, `GET /cov/source?path=...` | Same totals as `rb cov summary`, or source named by the model and under the project root. |
| `GET /phy.json`, `GET /phy.json?dir=<project-relative phys_dir>` | Full `rb phys summary` payload for the newest or selected run, plus the run list. An outside path returns 403. A missing manifest returns 404 with a command hint. |
| `GET /healthz` | Liveness. |

Validate adapter messages against the [hub protocol schema](https://github.com/rtl-buddy/rtl-buddy-sch/blob/main/schemas/hub-protocol-v1.json). The schematic, graph, coverage, and area and power panes use origins `view`, `graph`, `cov`, and `phys` over WebSocket `/ws`. The waveform bridge and editor use `wave` and `src` over TCP. The `rb hub send` command uses `cli` over a short-lived TCP connection.

The protocol uses UTF-8 line-delimited JSON over TCP or WebSocket. Send `hello` and read `welcome`, then track `peer_joined` and `bye`. State events go to every peer except their origin. Requests go to the origin that owns the target coordinate system. An absent target returns `not_connected`.

## Auto-start on macOS

```bash
rb hub install-launchagent
rb hub uninstall-launchagent
```

The LaunchAgent runs the hub from the project directory, restarts it, and logs to `.rtl-buddy/hub.log`. Other platforms fail with `LaunchAgentUnsupportedError`.

## Troubleshooting

- **Already running:** run `rb hub status`. Stop the live process, or remove `.rtl-buddy/hub.json` only if the recorded PID is stale.
- **Port in use:** choose a free fixed port in `hub.toml`, override it on the command line, or use `0` for OS assignment.
- **Wave bridge disconnected:** check that the supported Surfer fork is running with WCP enabled. The hub keeps running while the bridge reconnects.
- **Empty hub log:** foreground mode logs to the terminal; `--daemon` and the LaunchAgent write to the log file.
- **Viewer placeholder:** install `rtl-buddy-sch`, or pass `--viewer-bundle PATH` for a development SPA build.
- **`/graph.json` or `/phy.json` returns 404:** run the command the hint names (`rb graph build`, `rb synth`, `rb power`).
