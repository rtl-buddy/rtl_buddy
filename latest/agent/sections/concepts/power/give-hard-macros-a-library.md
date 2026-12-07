## Give hard macros a library

The `platform` corner characterises standard cells only. A hard macro such as an SRAM, PLL or hardened partition needs its own Liberty. Without one, the macro stays in `power_instances.rpt` but contributes exactly zero:

```text
Macro                  0.00e+00   0.00e+00   0.00e+00   0.00e+00   0.0%
```

The power run inherits the libraries of the run it references, so the usual case needs no configuration:

| `netlist-source` | Inherited from the upstream entry |
| --- | --- |
| `pnr` | `lib-paths` |
| `synth` | `lib-paths` and `lef-paths` |

A hardened block named under [`blocks:`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-hierarchy/#assemble-hardened-blocks) is resolved too. A block with no abstract fails the run before OpenROAD starts and names the block. Do not add the abstract's `.lib` to `lib-paths`: it has timing arcs but no power tables, and loading it makes OpenROAD ignore SAIF, VCD and `set_power_activity` values on the block's outputs. Without it the block reports 0 W and appears in the [unpowered-cell warning](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#read-the-unpowered-cell-warning).

To add a library only the analysis needs, such as a corner the upstream run was not routed against, set `lib-paths` on the `power.yaml` entry:

```yaml
runs:
  - name: demo_power_macro
    netlist-source: pnr
    pnr: demo_pnr
    pnr-path: ../../pnr/demo/pnr.yaml
    platform: sky130hd_tt
    lib-paths: ["../../pdk/sram/sram_TT_1p8V_25C.lib"]
```

Paths resolve from `power.yaml`.

An entry, here or inherited, can map each corner to the macro's Liberty for it, as in [Sign off at several corners](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-timing/#sign-off-at-several-corners). Each file is read into its corner only. A map must name every corner of the platform, or the run fails at setup with `power.lib_paths_corners`. Corners the platform lacks are ignored, so `rb power` accepts a map written for a platform with more corners than its own, unlike `rb pnr`. On a single-corner platform, such as the one [Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#rb-power-times-every-corner-in-one-sdc-mode) recommends for one corner's figures, the entry is that corner's file. A file listed both as a plain entry and in a map fails setup with `power.lib_paths_duplicate`; drop the plain entry.
