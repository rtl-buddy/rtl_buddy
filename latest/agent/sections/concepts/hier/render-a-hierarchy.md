## Render a hierarchy

From the project root, point `rb hier` at the `models.yaml` that defines your model. Replace `demo_top` and the path with your model name and configuration.

```bash
rb hier demo_top -c design/demo_top/models.yaml
```

Look for a tree of instances under the model’s top module in the terminal. The command starts at the model’s `top:` setting, or uses the model name if `top:` is absent. If it cannot render the hierarchy, read `hier.log` in the [model’s artefact directory](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/hier/#find-outputs-and-diagnose-failures).

From the directory containing `models.yaml`, you can omit `-c`. Use `--format` to choose `tree` (the default), `dot` for Graphviz, `mermaid` for Markdown, or `json` for scripts. Set `-o` to write a file or leave it out to use stdout. [CLI reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/cli/#hier)
