## Configure the PDK

Set `signoff-tools:` on a `cfg-pdks` entry in `root_config.yaml`. Design-rule checks (DRC) look for shapes that break manufacturing rules. Layout versus schematic (LVS) compares the connections in the layout with the intended circuit.

| Block | Check names | What you supply |
|---|---|---|
| `klayout.<deck>` | `klayout-<deck>` | One KLayout rule deck and any defines it needs |
| `magic` | `magic-drc` | Magic startup file for the process |
| `lvs` (needs `magic`) | `lvs` | Netgen setup and the cell SPICE netlists |

Use the [PDK configuration example](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#pdk-sign-off-and-simulation-models) for exact keys and paths.
