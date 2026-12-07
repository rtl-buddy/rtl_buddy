## power.yaml

Required keys are `rtl-buddy-filetype: power_config` and `runs`.

```yaml
rtl-buddy-filetype: power_config
runs:
  - name: demo_power
    desc: Post-route dynamic power
    tool: openroad
    mode: dynamic
    netlist-source: pnr
    pnr: demo_pnr
    pnr-path: ../../pnr/demo/pnr.yaml
    platform: nangate45_typ
    activity:
      saif: ../../verif/demo/artefacts/smoke/dump.saif
      scope: tb_top/u_dut
```

| Field | Requirement | Meaning |
|---|---|---|
| `name` | Required | Run identifier and artefact directory |
| `desc` | Required | Human-readable description |
| `tool` | Default `openroad` | Backend |
| `mode` | Default `static` | `static` or `dynamic` |
| `netlist-source` | Default `synth` | `synth` or `pnr` |
| `synth`, `synth-path` | Required for synth source | Upstream synthesis entry and YAML path |
| `pnr`, `pnr-path` | Required for P&R source | Upstream P&R entry and YAML path |
| `phys-run` | Optional, synth source only | Synthesis run in `synth-path` whose artefact directory receives this run's `phys-model.json`. A run name, never a path |
| `constraints` | Required for synth source | SDC path. For P&R source it defaults to the routed SDC, the primary corner's on a multi-corner platform |
| `platform` | Required | `cfg-pnr-platforms` entry |
| `lib-paths` | Optional | Extra macro Liberty files relative to `power.yaml`, appended after what the referenced run declares. An entry can map each platform corner to its Liberty, as in `pnr.yaml`, here or inherited from the P&R run. A map must name every corner of the platform; corners the platform lacks are ignored, and on a single-corner platform the entry is that corner's file. A file listed both as a plain entry and in a map fails setup |
| `threads` | OpenROAD's | OpenROAD worker threads, as in `pnr.yaml`. See [OpenROAD threads](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#openroad-threads) |
| `activity.saif` / `.vcd` | Mutually exclusive | Activity trace path |
| `activity.scope` | Only with a trace | OpenROAD trace scope; invalid without SAIF or VCD |
| `activity.instance-map` | Only with `activity.saif` | File of `<trace name> <database name>` instance pairs, relative to `power.yaml`, applied to the SAIF before OpenROAD reads it. See [Map renamed instances](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#map-renamed-instances) |
| `activity.origin-census` | Default true; read only with a trace | Count the activity origins `report_power` used and check which annotated pins it did not use. `false` keeps only the annotation counts and skips the clock-rate check. See [Check how the trace was used](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#check-how-the-trace-was-used) |
| `activity.clock-rate-check` | Default `fail-above`; read only with `activity.saif` | What a SAIF-annotated clock pin costed at an SDC clock rate that differs from the SAIF's does. `fail-above` fails the run when the SAIF's rate is higher and warns when it is lower; `fail` fails either way; `warn` never fails; `off` skips the comparison. Unset, a VCD run or one with `origin-census: false` is not checked; written `fail-above` or `fail` there fails setup. See [Check the trace's clock rates](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#check-the-traces-clock-rates) |
| `activity.clock-rate-tolerance` | Default 0.1 | Relative transition-density difference above which a clock pin disagrees with the SAIF; 0 or more |
| `activity.default-toggle-rate` | Default 0.1 | Synthetic toggle rate for dynamic mode without a trace |
| `activity.default-static-prob` | Default 0.5 | Synthetic static probability |
| `reglvl` | Optional | Regression level |
| `tool_overrides` | Accepted, unused | Reserved per-tool mapping |
| `xfail` / `xfail_strict` | Default false | [Expected-failure handling](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/expected-failures/#choose-strictness) |
| `xfail_match` | Optional regex | The failure an `xfail`/`xfail_strict` marker expects; a `FAIL` that does not match stays `FAIL`. Requires a marker |

A P&R source reads the routed ODB and uses the extracted SPEF when available, otherwise it estimates parasitics from global routing. A synthesis source reads the generated netlist. Without `phys-run`, the physical model is written into this run's own `artefacts/<name>/`, so it merges with a synthesis run's half only when both write there.

Hard-macro Liberty is inherited from the run this one reads: a `pnr` source takes the P&R entry's `lib-paths`, and a `synth` source takes the synthesis entry's `lib-paths` and `lef-paths`. `lib-paths` here adds to that list. A configured file that is not on disk fails the run before OpenROAD starts. See [Power Analysis](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/), [Pair the model with a synthesis run](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#pair-the-model-with-a-synthesis-run), and [Give hard macros a library](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#give-hard-macros-a-library).
