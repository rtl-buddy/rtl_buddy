## Define power runs

Copy the template's `power/demo_tiny_alu_subsys/power.yaml` for the kind of run you need. Update the entry's design source and use `platform` to select a `cfg-pnr-platforms` entry with your process and cell library. Paths in each entry resolve from `power.yaml`. [Configuration example and field reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#poweryaml)

- A `synth` source requires `synth`, `synth-path` and `constraints`.
- A `pnr` source requires `pnr` and `pnr-path`. It uses the routed SDC unless `constraints` overrides it.
- Use `phys-run` to [pair the model with a synthesis run](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#pair-the-model-with-a-synthesis-run).

A platform with `corners:` analyses every listed corner in one session and one SDC mode. [Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#rb-power-times-every-corner-in-one-sdc-mode)
