## Render a hierarchy

From the project root, point `rb hier` at the `models.yaml` that defines your model. Replace `demo_top` and the path with your model name and configuration.

```bash
rb hier demo_top -c design/demo_top/models.yaml
```

Look for a tree of instances under the model’s top module in the terminal. The command starts at the model’s `top:` setting, or uses the model name if `top:` is absent. If it cannot render the hierarchy, read `hier.log` in the [model’s artefact directory](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/hier/#find-outputs-and-diagnose-failures).

From the directory containing `models.yaml`, you can omit `-c`. Choose a format to save or process the result.

```bash
rb hier demo_top --format mermaid -o demo_top.mmd
rb hier demo_top --format dot | dot -Tsvg -o demo_top.svg
rb hier demo_top --format json -o demo_top.hier.json
```

RTL Buddy builds the renderer’s filelist from the model, stripping tool options and duplicate entries.

| Format | Use |
| --- | --- |
| `tree` | Terminal inspection (default). |
| `dot` | Graphviz input for diagrams. |
| `mermaid` | Mermaid source for Markdown. |
| `json` | Structured data for downstream tools. |

Without `-o` the output goes to stdout and can be piped. With `-o` the renderer writes the file.
