## Configure `cdc.yaml`

Put one entry in `cdc.yaml` for each design you want to analyze. This entry from the template checks a subsystem whose processor interface and ALU run on separate clocks.

```yaml
rtl-buddy-filetype: cdc_config

analyses:
  - name: demo_tiny_alu_subsys_lint
    desc: CDC lint of the multi-clock ALU accelerator
    model: demo_tiny_alu_subsys_top
    model_path: ../../design/demo_tiny_alu_subsys/models.yaml
    tool: rtl-buddy-cdc
    constraints: demo_tiny_alu_subsys.sdc
    waivers: demo_tiny_alu_subsys.waivers
    frontend: slang
```

Paths resolve from `cdc.yaml`. `tool` names an entry under `cfg-cdc-tools` in `root_config.yaml`, where you set project-wide options such as the synchronizer depth. Use `frontend: slang` when the top module has a SystemVerilog interface port or when you need the synchronizer instance hierarchy kept. See [CDC fields and defaults](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#cdcyaml) for every field.
