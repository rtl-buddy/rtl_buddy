## Adjust a check for one run

A run can change what the PDK sets for its own layout:

- `klayout.<deck>.defines` merge over the deck's defines, key by key; `cpus-define` replaces the deck's.
- `magic.flatglob` patterns are added to the PDK's, for cells whose internal geometry Magic should check flat.
- `lvs.extract-unique`, `abstract-cells`, `flatten-cells`, `ignore-cells` and `short-resistor` replace the PDK's values.

```yaml
    klayout:
      drc: {defines: {feol: false}}
    magic:
      flatglob: ["sram_*"]
```
