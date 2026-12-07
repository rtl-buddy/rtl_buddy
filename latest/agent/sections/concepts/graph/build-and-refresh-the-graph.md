## Build and refresh the graph

Install the hierarchy renderer and Verible's syntax tool to build the graph's design hierarchy. From the project root, check for the renderer and build the graph. [Install the renderer](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/hier/#install-the-renderer)

```bash
rb tool-check --explain rtl-buddy-view
rb graph build
```

`rb graph build` covers every model under the design directory and writes `artefacts/graph/graph.json`. Rebuild after changing RTL or configuration. [Refresh test results separately](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/graph/#results-overlay)

Open `artefacts/graph/graph-meta.json` to check which tiers built and which failed. A missing or incompatible `rtl-buddy-view` makes the design tier `failed`. Per-model failures make the command exit non-zero only with `--strict`.
