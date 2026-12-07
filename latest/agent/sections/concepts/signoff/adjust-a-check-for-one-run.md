## Adjust a check for one run

Set run-level overrides in `signoff.yaml`. For example, set a deck define or add a pattern for cells that Magic should flatten. See the [YAML reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#signoffyaml) for how each override applies.

```yaml
    klayout:
      drc: {defines: {feol: false}}
    magic:
      flatglob: ["sram_*"]
```
