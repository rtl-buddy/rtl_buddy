## Configure `fpv.yaml`

Put one entry in `fpv.yaml` for each check you want to run. The example uses bounded model checking (`bmc`) to check the FIFO properties up to a depth of 32.

```yaml
rtl-buddy-filetype: fpv_config

verifications:
  - name: demo_fpv_fifo
    desc: FIFO safety properties
    tool: sby
    model: demo_fifo
    model_path: ../../design/demo_fifo/models.yaml
    top: demo_fifo
    constraints: shared_clock_reset.sv
    properties: [demo_fifo_props.sv]
    mode: bmc
    depth: 32
    engines: [smtbmc yices]
    reglvl: 1000
```

Choose `bmc` to check assertions up to `depth`, `prove` to try to establish that they hold without that bound, `cover` to look for a trace that reaches a condition, or `live` to check that an event eventually occurs.

Paths resolve from `fpv.yaml`. If the assertions live in the RTL under `` `ifdef FORMAL ``, you can omit `properties`. Both frontends define `FORMAL`. See [FPV fields and defaults](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#fpvyaml) for the full run configuration.

Set project-wide tool options, including any exact solver version pins, under [`cfg-fpv-tools`](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#formal-and-other-flow-tools) in `root_config.yaml`. A version mismatch fails the run before the solver starts.
