---
description: Open the schematic, graph, coverage, and area and power views in your browser. Connect Surfer and your editor, switch designs, and diagnose missing views or connections.
---

# Hub (`rb hub`)

Use `rb hub` to browse the design in your browser and keep the schematic, waveform, and source editor in step. For example, select an instance in the design graph to highlight it in the schematic and open its source in a connected editor. The hub keeps track of how the same instance is named in each view. [See the connected views](../gui-features.md#browse-it-live-in-the-hub)

## Quick start

Open the example ALU subsystem in the schematic. Set up the project template with `uv sync --locked --python 3.11`. The template installs the schematic renderer. Put Verible's `verible-verilog-syntax` on `PATH`, then run this from the template root. [Set up the project template](../tour.md#follow-along) · [Install Verible](../install.md#external-tools-by-feature)

```bash
uv run rb hub start --serve-viewer --model demo_tiny_alu_subsys_top \
    --models-file design/demo_tiny_alu_subsys/models.yaml
```

Open the printed `http://127.0.0.1:<http_port>/` URL and choose **Schematic**. Expand `u_compute` in the instance tree to find the ALU. If the hub reports that it cannot render the model, check the renderer and Verible. [Check the renderer setup](hier.md#install-the-renderer) · [GUI Features](../gui-features.md#follow-a-block-in-the-schematic)

The landing page shows which views are ready. If a card is disabled, follow the command on that card to produce its data, then reload.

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

## Start with a model or testbench

Install `rtl-buddy-sch` to render designs in your own project. From the project root, use `rb hub start --serve-viewer` to choose a model in the browser, or pass a model name to open it at startup. Replace the example name and path with the model and file you use. [Installation](../install.md#external-tools-by-feature)

```bash
rb hub start --serve-viewer --model ip_demo_tiny_npu
rb hub start --serve-viewer --model ip_demo_tiny_npu \
  --models-file design/npu/models.yaml
```

Use `--model` with `--serve-viewer`. Without `--models-file`, the hub searches for a unique model across the project. If it finds zero or several matches, it reports the candidates. Pass `--models-file` when names overlap.

Use the browser’s model or test picker to switch designs while the hub runs.

The hub caches views. Restart it after changing RTL. If a build fails, the hub reports the failure and leaves the requested view unavailable.

## Design knowledge graph pane

To follow a requirement through its design and tests, build the graph from the project root and open `/gph` at the URL printed by the hub.

```bash
rb graph build
rb graph results
rb hub start --serve-viewer
```

Select a node to highlight the instance in the schematic, open its source if that node has a file location, and focus coverage on that selection. A module node selects the instance closest to the top of the hierarchy. A model with `graph: false` has no position in the design hierarchy, so its send buttons are disabled and explain why.

Turn on `heat` to color modules by a synthesis or power metric from `/phy`. To open a particular run, use `/gph?dir=<phys dir>`. If `heat` is disabled because there is no `phys-manifest.json`, run `rb synth` or `rb power` and reload. Enabling heat turns off coverage coloring, and enabling coverage turns off heat. [Area and power pane](#synthpower-pane)

Reload after rebuilding the graph or refreshing results. `GET /graph.json` combines the graph, results overlay, and coverage in memory. It returns 404 with a command hint when no graph exists. [Design Knowledge Graph](graph.md)

## Coverage pane

After a run that collects coverage, open `/cov`. Choose a metric, sort files by lowest coverage, or select a file and check which tests hit its source points. Clicking a source location opens the connected editor, and clicking a module focuses the graph. If the landing page still shows the previous run or a disabled card, reload after the run finishes.

Use `figures` to switch the totals, file list, and tests table between per-elaboration counts (the default) and source points, like `rb cov summary --by-source`. The files and order stay the same. Hover over the header to see the other count. Open `/cov?by=source` to start on source points. The address keeps `?by=` as you switch.

From a script, send `rb hub send cov-focus TARGET --by source` or `--by elaboration` to make the same selection, including for a pane that opens later. `--by` applies even if the target is absent from the run. Omit `--by` to keep the current choice.

`GET /cov.json` uses the same totals as `rb cov summary`. `GET /cov/source?path=...` serves only files under the project root that the coverage model names. [Coverage](coverage.md)

## Synth+power pane

After `rb synth` or `rb power`, open `/phy` to see the cells, area, and power reported for your design. Select a module to focus the graph or an instance to select it in the schematic. A selection from another view highlights the matching instance row.

Choose `cells`, `area`, `leakage`, `dynamic`, or `total`. `dynamic` is internal plus switching power. The header shows the flow’s total beside the sum of the rows and flags a disagreement.

If you only have synthesis or power results, you can still browse those figures. The pane names the command that produces the missing results. To pair measurements from both runs, synthesize and run `rb power` on that netlist. Power from a routed database (`netlist-source: pnr`) stays separate.

`GET /phy.json` uses the same data as `rb phys summary` and returns all rows for sorting and filtering in the browser. It returns 404 with a command hint when the project has no `phys-manifest.json`. [Physical Metrics](phys.md)

### Select a run

The run dropdown in the pane header lists the 50 newest runs. `/phy.json` follows the newest run; `/phy.json?dir=<project-relative phys_dir>` selects another.

- A `dir` outside the project root returns 403, and a directory with no `phys-manifest.json` returns 404 and names `rb phys runs`.
- A refused selection keeps the current run on screen and reports the refusal in the status line.

## AXI-perf overlay and notebook spawning

Start with a per-test `axi-perf.json` to add AXI performance data to generated schematics:

```bash
rb hub start --serve-viewer \
  --axi-perf-from <suite>/artefacts/axi/<test>/axi-perf.json
```

Keep `axi-perf.json` at the per-test path shown above. The hub uses that path to identify the suite and test.

To open the marimo notebook too, install the profiler with the `parquet` and `notebook` extras. From the suite directory, run `rb axi-profile run <test> --emit-txns-parquet` to save `axi-txns.parquet` beside `axi-perf.json`. Open the notebook from the schematic and select a bundle to see it in both views. [Open the transaction notebook](axi-profile.md#open-the-transaction-notebook)

## Diagnose view errors

When a schematic fails to load, use the `error.kind` in the JSON from `GET /view.json` to choose a recovery.

| Kind | Meaning | Recovery |
| --- | --- | --- |
| `view_generation_failed` | Filelist, parse or elaboration failed. | Read `log_tail` or `log_path`, fix the model, then request it again. |
| `unknown_model` | No unique matching model exists. | Correct the name or pass `--models-file`. |
| `no_active_model` | No model or prebuilt view is selected. | Request `?model=NAME` or start with `--model`. |
| `no_project_root` | The hub cannot find project configuration. | Start inside the project. |

## Discovery and configuration

The running hub writes `.rtl-buddy/hub.json` with its process ID, TCP address, and HTTP port. Connected apps find it by walking up from their working directory. For an app outside the project tree, set `RTL_BUDDY_HUB=<host>:<port>` to the `tcp` address in `hub.json`.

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

Each browser pane, editor adapter, or command connects to the hub as a client. A client handles its own connection and reconnection.

Use the RTL Buddy build of Surfer for live waveform integration. [Waveform Viewer](wave.md)

| Peer | Origin | Transport |
| --- | --- | --- |
| Schematic | `view` | WebSocket `/ws` |
| Graph pane | `graph` | WebSocket `/ws` |
| Coverage pane | `cov` | WebSocket `/ws` |
| Synth+power pane | `phys` | WebSocket `/ws` |
| `rb wave` bridge | `wave` | Line-delimited JSON over TCP |
| Editor adapter | `src` | Line-delimited JSON over TCP |
| `rb hub send` | `cli` | One-shot TCP client |

The hub allows one client for each origin in the table. A second tab for the same app takes over the connection. To use the first tab again, take the connection back there. `rb hub status` lists origins by protocol name (`view`, `graph`, `phys`), and the browser labels the same apps `sch`, `gph`, and `phy`.

## Drive the hub from the CLI

Send an action to a running hub from a terminal or script. Use `state` to inspect the current selection before you change it.

```bash
rb hub send state
rb hub send select demo_top.u_dma
rb hub send open-source design/dma.sv:84
rb hub send graph-focus module:dma_engine
rb hub send cov-focus file:design/dma.sv --line 84
rb hub send phys-focus module:dma_engine --metric area
rb hub send wave-add tb.dut.req tb.dut.ready
rb hub send capture --out schematic.png --format png
```

All verbs and arguments are in the [CLI reference](../reference/cli.md#hub-send).

The hub remembers the latest selection and the latest graph, coverage, and physical focus. A focus sent before its app opens is delivered when the app connects. If an action exits non-zero, check the hub error for an unknown ID, a disconnected target, or a Surfer rejection.

## Protocol and adapters

To switch or list views from a client, use these endpoints.

- `GET /models` lists models and their view status.
- `GET /view.json?model=NAME` builds or reuses the model's view and activates it.
- `GET /tests` lists runnable testbench views.
- `GET /view.json?test=NAME` builds and activates a view rooted at the test's testbench.

The protocol is UTF-8 line-delimited JSON over TCP or WebSocket. A peer sends `hello`, receives `welcome`, and tracks `peer_joined` and `bye`. State events go to every peer except their origin. Requests go to the origin that owns the target coordinate system; an absent target returns `not_connected`. `GET /healthz` is the liveness endpoint.

The JSON Schema is `src/rtl_buddy/hub/schema/hub-protocol-v1.json`, a vendored copy of [`rtl-buddy-sch/schemas/hub-protocol-v1.json`](https://github.com/rtl-buddy/rtl-buddy-sch/blob/main/schemas/hub-protocol-v1.json). Do not edit the copy; re-copy it from `rtl-buddy-sch`. A new adapter should validate envelopes against the schema and follow `src/rtl_buddy/tools/wave_hub_bridge.py`.

## Auto-start on macOS

```bash
rb hub install-launchagent
rb hub uninstall-launchagent
```

The LaunchAgent runs the hub from the project directory, restarts it, and logs to `.rtl-buddy/hub.log`. Other platforms fail with `LaunchAgentUnsupportedError`.

## Troubleshooting

- **Already running:** run `rb hub status`. Stop the live process, or remove `.rtl-buddy/hub.json` only if the recorded PID is stale.
- **Port in use:** choose a free fixed port in `hub.toml`, override it on the command line, or use `0` for OS assignment.
- **Peer cannot discover the hub:** set `RTL_BUDDY_HUB` to the `tcp` address in `hub.json`.
- **Wave bridge disconnected:** check that the supported Surfer fork is running with WCP enabled. The hub keeps running while the bridge reconnects.
- **Empty hub log:** foreground mode logs to the terminal; `--daemon` and the LaunchAgent write to the log file.
- **Viewer placeholder:** install `rtl-buddy-sch`, or pass `--viewer-bundle PATH` for a development SPA build.
- **`/graph.json` or `/phy.json` returns 404:** run the command the hint names (`rb graph build`, `rb synth`, `rb power`).
