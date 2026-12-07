## Define synthesis runs

A `synth.yaml` can hold an unmapped and a technology-mapped run:

```yaml
rtl-buddy-filetype: synth_config

syntheses:
  - name: sandbox_rtl
    desc: Technology-independent synthesis
    model: test_module
    model_path: ../../design/sandbox/models.yaml
    tool: yosys
    reglvl: 0

  - name: sandbox_openroad
    desc: SKY130 mapping and timing
    model: test_module
    model_path: ../../design/sandbox/models.yaml
    tool: openroad
    platform: sky130hd_tt
    constraints: constraints.sdc
    params:
      WIDTH: 8
    defines:
      TARGET_SYNTH: 1
    reglvl: 0
```

Paths resolve from `synth.yaml`. The synthesis top is the model's root module. Set it with `top:` in `models.yaml`, or use the model name as the default. Set `platform` to map to the cells described in a Liberty library. Use `lef-paths` and `lib-paths` for block-specific hard macros, and `tool_overrides` for backend-specific options. [YAML reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#synthyaml)
