---
description: Render or query a model or testbench hierarchy, and find symbol definitions and references, with `rb hier`, `rb hier-query`, and the external `rtl-buddy-view` renderer, and render a checked set of views in CI with `rb hier-regression`.
---

# Hierarchy Rendering

Use `rb hier` to see a design's hierarchy as text or diagram source. Use `rb hier-query` when a script or agent needs one structural answer.

## Install the renderer

`rb hier` runs the `rtl-buddy-view` executable, which the `rtl-buddy-sch` distribution provides:

```bash
uv tool install rtl-buddy-sch
rb tool-check --explain rtl-buddy-view
```

Use `--tool /absolute/path/to/rtl-buddy-view` to pin a development build. Optional dependencies:

- Graphviz `dot`, to convert DOT to SVG or PNG.
- `pyslang`, for `--frontend slang`.

See [Installation](../install.md#external-tools-by-feature) for tool setup. If an older `rtl-buddy-view` package conflicts with `rtl-buddy-sch`, see [Known Issues](../known-issues.md#the-viewer-distribution-and-executable-have-different-names).

## Render a hierarchy

Run from a directory where rtl_buddy can find the configuration, or pass `-c`:

```bash
rb hier demo_top
rb hier demo_top --format mermaid -o demo_top.mmd
rb hier demo_top --format dot | dot -Tsvg -o demo_top.svg
rb hier demo_top --format json -o demo_top.hier.json
rb hier demo_top -c design/demo_top/models.yaml
```

The positional name selects a model from `models.yaml`. rtl_buddy builds a stripped, deduplicated filelist from it and passes the model name to the renderer as the top.

| Format | Use |
| --- | --- |
| `tree` | Terminal inspection (default). |
| `dot` | Graphviz input for diagrams. |
| `mermaid` | Mermaid source for Markdown. |
| `json` | Structured data for downstream tools. |

Without `-o` the output goes to stdout and can be piped. With `-o` the renderer writes the file.

## Render a testbench hierarchy

`--view tb` shows the hierarchy above and around the DUT:

```bash
rb hier basic_traffic --view tb
```

Here the positional name is a test from `tests.yaml`, not a model. The test supplies the DUT model and testbench top. Tests with the same `(model, testbench)` reuse one generated hierarchy artefact.

## Render a block diagram

For sibling dataflow instead of an instantiation tree, generate block-diagram DOT:

```bash
rb hier demo_top --format dot --block-diagram | dot -Tsvg -o demo_top_block.svg
```

This needs `rtl-buddy-sch >= 0.8.0`; older renderers fail with an upgrade message. It applies only to DOT output.

## Trim a figure for a document

Three options strip detail from a DOT or Mermaid figure:

```bash
rb hier demo_top --format dot --block-diagram --params none --prune-flags | dot -Tsvg -o demo_top.svg
rb hier demo_top --format mermaid --clock-colors clock-colors.json -o demo_top.mmd
```

- `--params none` drops the parameter rows from every instance box, overriding `// rbsch: params=` pragmas. `--params all`, the default, shows every override the pragmas allow.
- `--prune-flags` drops root-port flags that no edge lands on, typically clock and reset ports. It works only with `--format dot --block-diagram`.
- `--clock-colors` pins a colour to named clocks of the clock-domain annotations, so a clock keeps its colour across a set of figures. Other clocks get the remaining swatches. The file is:

```json
{"schema_version": "1.0", "clocks": {"clk_a": "blue", "clk_b": "#dcfce7"}}
```

A colour is a swatch name (`blue`, `green`, `yellow`, `pink`, `purple`, `orange`, `cyan`) or `#rrggbb`. To keep a colour with the RTL instead, put a `// rbsch: clock color=blue` pragma on the clock port; the file wins where both name a clock.

These options need `rtl-buddy-sch >= 0.12.0`; older renderers fail with an upgrade message. rtl_buddy refuses a combination the renderer would ignore: `--params` or `--clock-colors` with `tree` or `json` output, `--prune-flags` without a block diagram, and `--clock-colors` without clock-domain annotations.

## Query hierarchy data

`rb hier-query` answers a focused question without rendering the whole hierarchy:

```bash
rb hier-query demo_top find-module axi_arbiter
rb hier-query demo_top subtree demo_top.u_fabric --format tree
rb hier-query demo_top instances-of axi_arbiter
rb hier-query demo_top port-connections demo_top.u_fabric.u_arb0
rb hier-query demo_top source-snippet demo_top.u_fabric.u_arb0 --context 4
```

- `find-module` and `instances-of` take a module name. `subtree`, `port-connections` and `source-snippet` take a dot-separated instance path starting at the model's root module (`top:` in `models.yaml`, default the model name).
- Results are JSON, except `source-snippet`, which prints source text with line numbers by default.
- A lookup miss or parse failure exits 1 and prints the viewer diagnostic to stderr. An empty `instances-of` result is a valid answer and exits 0.

## Find where a symbol is defined and used

Three `rb hier-query` verbs answer source-level questions the hierarchy cannot: where a signal is driven and read, where a parameter or typedef is used, and who calls a function.

```bash
rb hier-query demo_top find-definition demo_fifo.wr_ptr
rb hier-query demo_top find-references demo_fifo.wr_ptr
rb hier-query demo_top callers-of demo_pkg.next_ptr
```

They need `verible-verilog-kythe-extractor` (it ships in the Verible release; check with `rb tool-check --explain verible-kythe-extractor`) and `rtl-buddy-sch >= 0.16.0`. An older renderer fails with an upgrade message.

- A name is a declaration-scope chain joined with `.`: `demo_pkg.WIDTH`, `demo_fifo.wr_ptr`. These are module and package names, not instance paths. A shorter name matches every symbol whose qualified name ends with it, so `wr_ptr` alone returns each `wr_ptr` in the model.
- The answer is one JSON object. `results` lists each site with `name`, `qualified_name`, `kind`, `scope` and a `location` (`file`, start and end line and column). A reference also carries the `definition` it resolves to, and its `kind` is `ref`, `call` or `import`.
- Read `complete` before trusting an empty or short answer. It is `false` when the indexer skipped a file or reported a problem; `unindexed_files` and `diagnostics` say which.
- A name that matches nothing exits 1. A symbol with no references or callers is a valid empty answer and exits 0.

Names resolve in filelist order, so a package must precede the files that use it. The indexer does not follow an `import` in a module header (`module m import p::*;`), and it produces no references for macro uses or for hierarchical names through a generate block (`g[0].w`).

## Select a parser and annotations

Pass `--frontend slang` for SystemVerilog the default parser cannot elaborate. `--frontend kythe` is the default parser plus the cross-reference index; with `rb hier --format json` it adds an `xref` block to the output. The renderer validates frontend names.

Domain overlays are JSON maps keyed by hierarchical instance path:

```bash
rb hier demo_top --format dot --clock-legend | dot -Tsvg -o clocks.svg
rb hier demo_top --format dot --rdc-annotations resets.json | dot -Tsvg -o resets.svg
```

rtl_buddy resolves annotation paths from the current directory and checks that the files exist before starting the renderer. `--clock-legend` applies only to DOT output.

## Render a set of views in CI

`rb hier-regression` renders every view listed in the project's `hier.yaml` suites and reports one verdict per view, so CI needs one command and one exit code instead of a shell loop over `rb hier`:

```bash
rb hier-regression
rb hier-regression -c ci/hier_regression.yaml -l 2
```

`hier_regression.yaml` lists the `hier.yaml` suites, and each suite lists views: a model plus the render options to apply. See the [YAML reference](../reference/yaml.md#hieryaml) for both files.

- `PASS`: the renderer exits 0 and writes a non-empty file.
- `FAIL`: the renderer exits non-zero, writes nothing, or the view cannot start (a missing annotation file, an invalid option combination, an option the installed renderer lacks). The remaining views still run.
- `SKIP`: the view's `reglvl` is above `--reg-level`.

The command exits 1 when any view fails. Each view writes beside its `hier.yaml`:

```text
<hier.yaml directory>/artefacts/hier-regression/<view>/
├── hier.f
├── hier.log
└── hier.txt | hier.dot | hier.mmd | hier.json
```

With `--machine`, each result row carries `name`, `suite`, `model`, `format`, `result`, and `desc`, plus `output` for a pass and `log` for a failure.

## Find outputs and diagnose failures

Outputs are anchored to the primary config's directory, not the shell's current directory. A model render writes:

```text
<models.yaml directory>/artefacts/hier/<model>/
├── hier.f
└── hier.log
```

A testbench render writes to `artefacts/hier/<model>/tb/<testbench>/` under the `tests.yaml` directory. `hier.f` is the generated filelist and `hier.log` holds the renderer's stderr. Queries also write `query.log`.

`rb hier` exits with the renderer's exit code. For a parse, elaboration, or output failure, read `hier.log`. If the executable is not found, run `rb tool-check --explain rtl-buddy-view`.

For interactive browsing, `rb hub start --serve-viewer --model <name>` serves the same JSON hierarchy. See [Hub](hub.md).
