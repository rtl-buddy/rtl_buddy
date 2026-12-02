## signoff.yaml

Required keys are `rtl-buddy-filetype: signoff_config` and `runs`.

```yaml
rtl-buddy-filetype: signoff_config
runs:
  - name: chip
    desc: Sign-off of the routed chip
    pnr: chip_pnr
    pnr-path: ../pnr/pnr.yaml
    advisory: [magic-drc]
    klayout:
      drc: {defines: {feol: false}}
    external:
      precheck:
        command: [precheck, --input, "{gds}", --top, "{top}"]
        cwd: /opt/precheck
    resources:
      cpus: 2
      time: "01:00:00"
      checks:
        klayout-drc: {cpus: 16, mem: 32G, time: "06:00:00"}
```

| Field | Requirement | Meaning |
|---|---|---|
| `name` | Required | Run identifier and artefact directory: letters, digits, `_`, `.` and `-` |
| `desc` | Optional | Human-readable description |
| `pnr`, `pnr-path` | Together, or `gds` and `pdk` | The P&R run and its `pnr.yaml`. The run checks `artefacts/<pnr>/<top>.gds` and `<top>.routed.pwr.v` there, with the PDK of the run's platform |
| `gds`, `pdk` | Together, or `pnr` and `pnr-path` | A layout to check, relative to `signoff.yaml`, and the `cfg-pdks` entry it uses |
| `netlist` | Only with `gds` | Powered netlist for `lvs`, relative to `signoff.yaml` |
| `top` | Only with `gds` | Top cell. Default the GDS file name without its extension |
| `checks` | Optional | Checks to run, in order. Unset runs every check the PDK's `signoff-tools:` block configures (`klayout-<deck>`, `magic-drc`, `lvs`) and every `external` check |
| `advisory` | Optional | Checks whose violations do not fail the run |
| `klayout.<deck>.defines` | Optional | Merged over the PDK deck's `defines`, key by key. `<deck>` must be a deck the PDK configures |
| `klayout.<deck>.cpus-define` | Optional | Replaces the PDK deck's `cpus-define` |
| `magic.flatglob` | Optional | Added to the PDK's `gds flatglob` patterns |
| `lvs.extract-unique`, `.abstract-cells`, `.flatten-cells`, `.ignore-cells`, `.short-resistor` | Optional | Replace the PDK's values |
| `external.<name>.command` | Required per external check | Argument list, or one string run by `/bin/sh -c`. Exit 0 passes. `<name>` cannot be `lvs`, `magic-drc` or `dispatch`, or start with `klayout-` or `result.json` |
| `external.<name>.cwd` | Optional | Working directory, relative to `signoff.yaml` after placeholders are filled. Default the check's artefact directory |
| `external.<name>.env` | Optional | Environment variables added to the PDK's `signoff-tools.env` |
| `resources` | Optional | `cpus`, `mem` and `time` for every check's job under `--dispatch slurm`, over `cfg-dispatch.resources` |
| `resources.checks.<check>` | Optional | `cpus`, `mem` and `time` for one check's job, over `resources`. `<check>` must be a check the PDK or the run configures |
| `reglvl` | Optional | Regression level for `--reg-level` |
| `xfail` / `xfail_strict` / `xfail_match` | Optional | Expected-failure handling, as in `pnr.yaml`. Never excuses a check that could not run |

`command`, `cwd` and `env` values may use the placeholders `{gds}`, `{netlist}`, `{top}`, `{check_dir}` and `{cpus}`; an unknown placeholder is a configuration error. In a string `command` each value is shell-quoted, so write the placeholder unquoted. An unknown key anywhere in a run is a configuration error that names it. See [Sign-off](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/signoff/).
