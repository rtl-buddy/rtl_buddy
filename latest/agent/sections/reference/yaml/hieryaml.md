## hier.yaml

Required keys are `rtl-buddy-filetype: hier_config` and `views`. Each view is one `rb hier` render that `rb hier-regression` runs.

```yaml
rtl-buddy-filetype: hier_config
views:
  - name: demo_tree
    desc: Demo hierarchy
    model: demo_top
    model_path: ../../design/demo/models.yaml
  - name: demo_block_diagram
    desc: Demo block diagram with clock domains
    model: demo_top
    model_path: ../../design/demo/models.yaml
    format: dot
    block_diagram: true
    cdc_annotations: demo_top.domains.json
    reglvl: 2
```

| Field | Requirement | Meaning |
|---|---|---|
| `name` | Required | View identifier and artefact directory; one path component |
| `model` | Required | Model whose hierarchy is rendered |
| `model_path` | Required | `models.yaml` relative to `hier.yaml` |
| `desc` | Required | Human-readable description |
| `format` | Default `tree` | `tree`, `dot`, `mermaid`, or `json` |
| `frontend` | Optional | Parser frontend passed to the renderer |
| `block_diagram`, `prune_flags`, `clock_legend` | Default false | The `rb hier` flags of the same name |
| `params` | Optional | `all` or `none`, as `rb hier --params` |
| `cdc_annotations`, `rdc_annotations`, `clock_colors` | Optional | Input JSON files relative to `hier.yaml` |
| `reglvl` | Optional | Regression level |

Option combinations follow `rb hier`; an invalid one fails that view. See [Hierarchy Rendering](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/hier/#render-a-set-of-views-in-ci) for outputs and the pass rule.
