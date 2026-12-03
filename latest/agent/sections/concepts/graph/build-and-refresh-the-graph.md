## Build and refresh the graph

From the project root, check that the hierarchy renderer is available and build the graph. Install the renderer if the first command reports it missing. [Install the renderer](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/hier/#install-the-renderer)

```bash
rb tool-check --explain rtl-buddy-view
rb graph build
```

`rb graph build` covers every model under the design directory and writes `artefacts/graph/graph.json`. Rebuild after changing RTL or configuration. To add saved test and coverage results to the graph, run `rb graph results` after those runs finish.

- Narrow a build with a repeatable `--model NAME` or with `-c/--regression FILE`. The two are mutually exclusive.
- `--no-design`, `--no-tb`, `--no-flow-tops`, `--no-bind` and `--no-extract` skip individual parts; `--force` ignores the cache. See the [CLI reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/cli/#graph).

A build groups relationships into three tiers. The design tier comes from `rtl-buddy-view`, the configuration tier from RTL Buddy’s YAML files, and the binding tier from source relationships such as cocotb, Python imports, signal accesses, golden models, and DPI. Installing `rtl-buddy-graph-extract` adds an external binding tier. Without it, that tier is `skipped` and the rest of the graph is usable.

Open `artefacts/graph/graph-meta.json` to check which tiers built and which failed. A missing or incompatible `rtl-buddy-view` makes the design tier `failed`. Per-model failures make the command exit non-zero only with `--strict`.
