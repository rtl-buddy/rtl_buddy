## Graph data model

`graph.json` is a directed [NetworkX node-link](https://networkx.org/documentation/stable/reference/readwrite/json_graph.html) multigraph. Every node has `id`, `type`, `label` and `tier`; every edge has `type` and `confidence`. Paths in ids are project-relative. When different testbench files declare the same module name, testbench ids get an `@<suite dir>` qualifier; use the full id when a label is ambiguous.

| Tier | Contents |
| --- | --- |
| `design` | Modules, instances, ports, parameters, interfaces, and modports from `rtl-buddy-view`. |
| `config` | Suites, tests, testbenches, flow runs, models, specs, coverage items, docs, spec links, and golden models. |
| `binding` | Python modules, imports, cocotb-to-DUT and signal bindings, golden-model checks, and DPI implementations. |

Node ids you pass to `path` and `explain`: `module:<name>`, `inst:<top>/<dot.path>`, `port:<module>.<port>`, `test:<suite dir>#<name>`, `tb:<suite dir>#<name>`, `model:<models.yaml>#<name>`, `spec:<block>`, `covitem:<block>#<id>`, `doc:<path>`, `link:<url>`, `py:<path>`. Use `explain` on a node to see its edges.

`drives` and `implemented_by` can be `INFERRED`. An unresolved match has `resolved: false`.

A spec block's documentation is reached through `documented_by`. The target is a `spec_doc` node for a `docs:` file, with `file` and `exists`, or a `spec_link` node for a `links:` URL, with `url`, `kind` and `title`. The graph never fetches a URL; follow it to continue past the graph. Blocks that link one URL share its node, which takes its title and kind from the first block read. See [Spec traceability](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/spec-traceability/#link-specification-pages-on-the-web).

Results, seeds and timestamps live only in the overlay. `graph.json` is plain JSON; NetworkX is optional:

```python
import json
import networkx as nx

with open("artefacts/graph/graph.json") as handle:
    graph = nx.node_link_graph(json.load(handle), edges="links")
```
