## Write a sign-off run

A `signoff.yaml` run names the P&R run to check, by name and `pnr.yaml`:

```yaml
rtl-buddy-filetype: signoff_config
runs:
  - name: chip
    desc: Sign-off of the routed chip
    pnr: chip_pnr
    pnr-path: ../pnr/pnr.yaml
```

```bash
rb signoff chip
```

The layout is `<pnr dir>/artefacts/<run>/<top>.gds`, the netlist `<top>.routed.pwr.v`, and the PDK the one the P&R run's platform uses. To check a layout that `rb pnr` did not write, give `gds` and `pdk` instead, with `netlist` for LVS and `top` when the top cell is not named after the file.
