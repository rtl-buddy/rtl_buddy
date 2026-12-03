---
description: Find which designs use a module and which tests cover a requirement. Build the design knowledge graph, refresh results, and explore it from the CLI, browser, or MCP.
---

# Design Knowledge Graph

Use the design knowledge graph to find which designs use a module or which tests cover a requirement. It connects RTL hierarchy, project configuration, tests, specifications, and source relationships.

## Choose graph or source lookup

Use the graph to trace a relationship across files. For a port list or YAML setting, read the file directly. Use the graph to find the file if you need its path.

## Build and refresh the graph

Install the hierarchy renderer and Verible's syntax tool to build the graph's design hierarchy. From the project root, check for the renderer and build the graph. [Install the renderer](hier.md#install-the-renderer)

```bash
rb tool-check --explain rtl-buddy-view
rb graph build
```

`rb graph build` covers every model under the design directory and writes `artefacts/graph/graph.json`. Rebuild after changing RTL or configuration. [Refresh test results separately](#results-overlay)

Open `artefacts/graph/graph-meta.json` to check which tiers built and which failed. A missing or incompatible `rtl-buddy-view` makes the design tier `failed`. Per-model failures make the command exit non-zero only with `--strict`.

## Query the graph

After building the graph, run these commands from the project root. The examples use the ALU from the [project template](../tour.md#follow-along).

```bash
rb graph query "which tests cover SAND-FUNC-FLAG-C-ADD"
rb graph path cocotb_random module:demo_tiny_alu
rb graph explain test:verif/demo_tiny_alu#flags
```

In the template, the first query connects `SAND-FUNC-FLAG-C-ADD` to tests such as `flags` and `cocotb_flags`. Use the IDs returned by the query to inspect one of those test nodes.

- Use `query` to find matching terms and nearby nodes. Narrow the search with `--type`, `--tier`, `--depth`, or `--limit`.
- Use `path` to see the shortest connections between two nodes. It follows links in either direction by default so you can trace a relationship from either end. Pass `--directed` to follow the stored direction.
- Use `explain` to read one node’s attributes, connections, test result, and coverage entry. An instance node also gives you a command to cite its source.

A bare name works only when it identifies one node; otherwise the command fails with the candidate ids. `query` exits 1 when nothing matches, and an invalid or ambiguous node reference exits 2. The verbs can run during a regression. Pass `--no-results` for a structural-only answer.

With `--machine`, each verb emits the standard JSON result. Check the truncation fields for nearby nodes left out at the current limits. Raise the limit or use `explain` on the node that interests you. [Machine mode](../agents.md#machine-mode)

## Results Overlay

Run `rb graph results` to see the latest test verdicts alongside an existing graph. It writes them to `artefacts/graph/results-overlay.json`, separate from `graph.json`. Add `--strict` to fail on the mismatches listed below.

Each entry is keyed by `test:<suite dir>#<test name>` and holds the latest status (from the test's `result.json`), seed, timestamp, compile duration and existing artefact paths. A test directory with artefacts but no result is `UNKNOWN`. Random-test iterations are listed under `runs`, and the newest gives the top-level status.

The refresh reports three mismatches against `graph.json`:

- `missing`: graph test nodes with no result.
- `unmatched`: results with no declared test node, such as generated sweep names.
- `problems`: unreadable result data.

To convert one regression's results, pass the tag it ran with:

- `--run-tag <name>` reads `<suite>/artefacts/.runs/<tag>/` and writes `artefacts/.runs/<tag>/graph/results-overlay.json`, so concurrent regressions do not collide.
- The hub, the MCP server and `rb graph query` read the untagged overlay. Publish a tagged run there with `rb graph results --run-tag <name> -o artefacts/graph`.

## Coverage on the Graph

Use `rb graph results` to see whether a declared `covers:` item was exercised. The command reads coverage saved by earlier simulations. [Coverage](coverage.md)

The default `--coverage auto` uses the newest coverage manifest and model, then falls back to per-test `coverage.dat` files. Use `--coverage model` to require a model or `--no-coverage` to omit coverage. [Choose a coverage source](../reference/cli.md#graph-results)

Each coverage item gets one state:

| State | Meaning |
| --- | --- |
| `exercised` | A declared item matched an observed cover point with hits. |
| `declared-only` | The item was declared but no matched point fired. |
| `observed-but-undeclared` | An observed cover point has no `covers:` declaration. |

Names match exactly first, then case-insensitively, then after normalisation, then with a `cov`/`cvr`/`c` affix removed. Align names if the overlay reports an `affix` match. LCOV coverage is matched by file. Per-test databases still supply test badges and coverage-item verdicts when available. [Coverage attribution](../known-issues.md#graph-coverage-source-changes-attribution)

## Looking at the Graph

Open `/gph` in the hub. To focus a node from a script, send its ID.

```bash
rb hub send graph-focus module:dma_engine
```

See [Open and use the graph pane](hub.md#design-knowledge-graph-pane).

## Physical Heat on the Graph

Open `/gph` and turn on `heat` to color modules by cells, area, leakage, dynamic power, or total power. If no physical results are available, run `rb synth` or `rb power` and reload. Choose the run from the menu or pass `/gph?dir=<phys dir>`. A refused selection keeps the current run and displays its reason. Enabling `heat` turns off coverage coloring.

Read the chosen metric on the node or hover for all metrics. Cells and area count each module definition once. Power sums all its instances, so an incomplete hierarchy can skew the attribution. [Graph heat limitations](../known-issues.md#graph-pane-heat-attributes-a-leaf-to-the-nearest-instance-the-graph-knows)

A `phys-focus` from a script turns heat on, loads the model if needed, and highlights the node:

```bash
rb hub send phys-focus module:dma_engine --metric area
```

## The MCP Server

After setting up the MCP server, run `rb mcp --list-tools` to find the graph tools. They return the same payloads as `rb --machine` and pick up new artefacts on the next call. A running hub adds tools for selections, source navigation, and view focus. [MCP setup](../agents.md#use-the-mcp-server)

## Build a smaller graph

Narrow a build with one or more `--model NAME` options, or with `-c/--regression FILE`. Choose one selection method. [Options for skipping parts of the graph](../reference/cli.md#graph-build)

Install `rtl-buddy-graph-extract` to add external bindings. Without it, the external binding tier is `skipped` and the rest of the graph is usable.

## Cached builds

A build reuses the previous result when the inputs, tool versions, and selected tiers match. That includes failed builds. Pass `--force` to retry with the same inputs.

## Models with no elaborable root

The design tier starts at the model’s `top:` module, which defaults to the model name. If your library or vendored filelist uses a different name, set `top:` to its root module. If the entry has no root module, such as a standalone SystemVerilog `interface`, set `graph: false` in [`models.yaml`](../reference/yaml.md#modelsyaml).

- A `graph: false` model is listed under the design tier's `skipped` entries, not `failures`, and does not change the exit code even with `--strict`. If every model in scope opts out, the whole tier is `skipped`.
- Its cocotb testbenches and synth, CDC and FPGA runs that would elaborate the same root are skipped with it, and a hierarchy exported earlier is deleted.
- The model keeps its config-tier node, so `spec:` and test references resolve, but it has no edge into the design tier. A model outside the `--model` or `-c` selection is treated the same way.
- `rb hier`, `rb hier-query` and `rb axi-profile` ignore `graph: false`.

## Model names and tops must be distinct

Every selected model needs a distinct `name`, and every exported model needs a distinct top module. `graph build` refuses a violation and names both models and both `models.yaml` files. Rename one of two models with the same name; `graph: false` does not help. For two models with the same top, give one a different `top:` or set `graph: false` on it.

## Graph data model

`graph.json` is a directed [NetworkX node-link](https://networkx.org/documentation/stable/reference/readwrite/json_graph.html) multigraph. Every node has `id`, `type`, `label` and `tier`; every edge has `type` and `confidence`. Paths in ids are project-relative. When different testbench files declare the same module name, testbench ids get an `@<suite dir>` qualifier; use the full id when a label is ambiguous.

| Tier | Contents |
| --- | --- |
| `design` | Modules, instances, ports, parameters, interfaces, and modports from `rtl-buddy-view`. |
| `config` | Suites, tests, testbenches, flow runs, models, specs, coverage items, docs, spec links, and golden models. |
| `binding` | Python modules, imports, cocotb-to-DUT and signal bindings, golden-model checks, and DPI implementations. |

Node ids you pass to `path` and `explain`: `module:<name>`, `inst:<top>/<dot.path>`, `port:<module>.<port>`, `test:<suite dir>#<name>`, `tb:<suite dir>#<name>`, `model:<models.yaml>#<name>`, `spec:<block>`, `covitem:<block>#<id>`, `doc:<path>`, `link:<url>`, `py:<path>`. Use `explain` on a node to see its edges.

`drives` and `implemented_by` can be `INFERRED`. An unresolved match has `resolved: false`.

A spec block's documentation is reached through `documented_by`. The target is a `spec_doc` node for a `docs:` file, with `file` and `exists`, or a `spec_link` node for a `links:` URL, with `url`, `kind` and `title`. The graph never fetches a URL; follow it to continue past the graph. Blocks that link one URL share its node, which takes its title and kind from the first block read. See [Spec traceability](spec-traceability.md#link-specification-pages-on-the-web).

Results, seeds and timestamps live only in the overlay. `graph.json` is plain JSON; NetworkX is optional:

```python
import json
import networkx as nx

with open("artefacts/graph/graph.json") as handle:
    graph = nx.node_link_graph(json.load(handle), edges="links")
```

## Troubleshooting

Build errors:

- `N models are named 'X'` or `two or more models would be exported with the same top module`: [Resolve duplicate names](#model-names-and-tops-must-be-distinct).
- `declares graph: false, but its previous design-tier export could not be removed`: fix the permissions on the named directory or delete it, then rerun.
- `refusing to retract the export of model 'X'`: `artefacts/graph/design/<model>` resolves outside the design directory. Fix the model name or remove the symlink.

Build warnings (the build continues):

- `graph_build.design_export_failed`, `tb_export_failed`, `run_export_failed`: `rtl-buddy-view graph` failed. The event names its log; fix the elaboration error and rebuild.
- `graph_config.regression_load_failed`, `suite_load_failed`: a regression or `tests.yaml` file did not load, so its tests are missing. Fix the file.
- `graph_build.extract_failed`, `extract_merge_mismatch`: the external binding tier failed or disagrees with the built-in bindings; the built-in result is written. `graph-meta.json` lists examples.
- `graph_build.tb_id_collision`: testbench ids from different suites collided and were qualified with `@<suite dir>`. Rename the duplicated module.
- `graph_config.node_id_conflict`, `graph_merge.node_type_conflict`: one node id was claimed with two types and the first is kept. Rename one node so the id is unique.
- `graph_bind.cocotb_module_not_found`: the test still binds to the DUT, but nothing was scanned for `dut.<signal>` accesses or golden-model imports. Create or fix the named cocotb module file.
- `graph_bind.dpi_symbol_not_found`: the function node stays in the graph with no `implemented_by` edge. Put the C, C++ or Python DPI source under `verif/` or `spec/`.

Query and overlay:

- `no graph at <path>; run rb graph build first`: build the graph.
- `is not valid JSON` or `is not node-link JSON`: run `rb graph build --force`.
- `'X' matches N nodes; use a full node id`, `no node matches 'X'`: pick from the listed candidate ids.
- `graph_results.overlay_rejected`: the overlay has the wrong type or schema version and is ignored. Rerun `rb graph results`.
- `graph_coverage.unavailable`: the coverage source was missing or unreadable, so the join is skipped. When you named a source (`--cov-dir`, `--cov-manifest`, an `.info` file or `--coverage model`), the reason is listed under `problems`.
